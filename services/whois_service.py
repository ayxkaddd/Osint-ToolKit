import json
import re
from typing import Any, Optional
import httpx
from fastapi import HTTPException
from services import whois_local
from utils.config import get_setting
from utils.proxy_transport import make_async_client
from utils.whois_privacy import is_network_record, is_private, without_redactions

# A WHOIS server run by the toolkit's author: faster than looking domains up here,
# but every domain is sent to it, over plain HTTP. Off unless chosen in Settings.
REMOTE_WHOIS = "78.46.239.70:8000"


def whois_source() -> str:
    """WHOIS_SOURCE: "local" (RDAP / WHOIS from this computer, the default) or "remote"."""
    return "remote" if (get_setting("WHOIS_SOURCE") or "").strip().lower() == "remote" else "local"


class WhoisService:
    def __init__(self):
        self.domain = REMOTE_WHOIS
        self.uri = "/api/whois/"
        self.whois_history_domain = "whois-history.whoisxmlapi.com"

    @property
    def wx_api_key(self):
        return get_setting("WHOIS_XML_API_KEY")

    async def _history_request(self, domain: str, mode: str) -> dict[str, Any]:
        if not self.wx_api_key:
            raise HTTPException(status_code=400, detail="WHOIS_XML_API_KEY is not configured - add it in Settings")
        params = {'apiKey': self.wx_api_key, 'domainName': domain, 'mode': mode, 'outputFormat': 'JSON'}
        async with make_async_client(timeout=60) as client:
            resp = await client.get(f'https://{self.whois_history_domain}/api/v1', params=params)
        if resp.status_code in (401, 403):
            raise HTTPException(status_code=502, detail="WhoisXML rejected the API key - check it in Settings")
        try:
            data = resp.json()
        except ValueError:
            raise HTTPException(status_code=502, detail=f"WhoisXML answered HTTP {resp.status_code}") from None
        if resp.status_code != 200 or (isinstance(data, dict) and data.get('messages')):
            message = data.get('messages') if isinstance(data, dict) else None
            raise HTTPException(status_code=resp.status_code if resp.status_code != 200 else 502,
                                detail=f"WhoisXML: {message or 'HTTP ' + str(resp.status_code)}")
        return data

    async def preview_whois_history(self, domain: str) -> dict[str, Any]:
        """How many historical records exist (free - no credits used)."""
        data = await self._history_request(domain, 'preview')
        return {'domain': domain, 'records_count': data.get('recordsCount', 0)}

    async def lookup_whois_history(self, domain: str):
        """Every archived WHOIS snapshot (uses WhoisXML credits) plus who/what changed."""
        data = await self._history_request(domain, 'purchase')
        records = data.get('records') or []
        for record in records:
            record.pop('rawText', None)  # same content as cleanText, often several KB
        data['domain'] = domain
        data['analysis'] = analyze_whois_history(records)
        return data

    async def lookup_whois(self, domain: str):
        """WHOIS of a domain, from where Settings say (WHOIS_SOURCE), through the proxy
        pool when WHOIS_PROXY is on."""
        if whois_source() == "local":
            try:
                return await whois_local.lookup(domain)
            except whois_local.WhoisLookupError as e:
                raise HTTPException(status_code=404 if e.not_found else 502, detail=str(e)) from e
        try:
            domain = whois_local.clean_domain(domain)
        except whois_local.WhoisLookupError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        async def ask(proxy):
            async with httpx.AsyncClient(timeout=60, proxy=proxy) as client:
                return await client.post(f'http://{self.domain}{self.uri}', json={"address": domain})

        resp, via = await whois_local.through_proxy(ask)
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"The remote WHOIS server answered HTTP {resp.status_code}")

        data = resp.json()
        domain_records = (data.get('records') or {}).get('domain') or {}
        domain_raw_text = domain_records.get('rawText', '{}')
        domain_parsed = self.parse_domain_json(domain_raw_text)

        # Get top-level registrar information
        top_registrar = (data.get('registrar') or {}).get('provider')

        combined_data = self.combine_whois_data(
            domain_parsed,
            domain_records,
            top_registrar
        )

        combined_data['domain_raw_text'] = domain_raw_text
        combined_data.update(source='remote', via=via)
        return combined_data

    def parse_domain_json(self, raw_json_text: str) -> dict:
        """Parse the domain JSON data from rawText."""
        try:
            data = json.loads(raw_json_text)
            result = {}

            # Extract registrant info from entities
            for entity in data.get('entities', []):
                roles = entity.get('roles', [])
                if 'registrant' in roles:
                    vcard = entity.get('vcardArray', [])[1] if len(entity.get('vcardArray', [])) > 1 else []
                    for item in vcard:
                        if item[0] == 'org' and item[2] == 'text':
                            result['registrant'] = item[3]
                        elif item[0] == 'email' and item[2] == 'text':
                            result['email'] = item[3]

            # Extract dates
            for event in data.get('events', []):
                if event.get('eventAction') == 'registration':
                    result['creation_date'] = event.get('eventDate')
                elif event.get('eventAction') == 'expiration':
                    result['expiration_date'] = event.get('eventDate')

            # Extract registrar from entities
            for entity in data.get('entities', []):
                if 'registrar' in entity.get('roles', []):
                    vcard = entity.get('vcardArray', [])[1] if len(entity.get('vcardArray', [])) > 1 else []
                    for item in vcard:
                        if item[0] == 'org' and item[2] == 'text':
                            result['registrar'] = item[3]

            return result
        except json.JSONDecodeError:
            return {}

    def combine_whois_data(self, domain_data: dict, structured_data: dict, top_registrar: str) -> dict:
        """Combine data from all sources, preferring structured data when available."""
        result = {
            'registrant': None,
            'email': None,
            'creation_date': None,
            'expiration_date': None,
            'registrar': None,
            'nameservers': [],
            'statuses': []
        }

        # Registrant
        result['registrant'] = (
            structured_data.get('registrant', {}).get('organization') or
            domain_data.get('registrant')
        )

        # The owner's email; the registrar's abuse desk is kept apart (it is the
        # same for every domain at that registrar, so it must not group domains)
        result['email'] = (
            structured_data.get('registrant', {}).get('email') or
            domain_data.get('email')
        )
        result['abuse_email'] = structured_data.get('abuse', {}).get('email')

        # Dates
        result['creation_date'] = (
            structured_data.get('registeredAt') or
            domain_data.get('creation_date')
        )
        result['expiration_date'] = (
            structured_data.get('expiresAt') or
            domain_data.get('expiration_date')
        )

        # Registrar (prioritize top-level registrar from API response)
        result['registrar'] = (
            top_registrar or
            structured_data.get('registrar') or
            domain_data.get('registrar')
        )

        # Additional fields
        result['nameservers'] = structured_data.get('nameServers', [])
        result['statuses'] = structured_data.get('statuses', [])

        # Fallback to raw text parsing for missing fields
        if not result['registrar']:
            result['registrar'] = self.parse_rawtext_for_registrar(
                structured_data.get('rawText', '')
            )

        return result

    def parse_rawtext_for_registrar(self, raw_text: str) -> str:
        """Fallback parser for registrar from raw text"""
        patterns = [
            r'Registrar:\s*([^\n]+)',
            r'registrar\":\s*{\s*\"provider\":\s*\"([^\"]+)',
            r'RegistrarName:\s*([^\n]+)'
        ]
        for pattern in patterns:
            match = re.search(pattern, raw_text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None


# ---------------------------------------------------------------------------
# History analysis
# ---------------------------------------------------------------------------

CONTACT_ROLES = {
    'registrantContact': 'registrant', 'administrativeContact': 'admin',
    'technicalContact': 'tech', 'billingContact': 'billing', 'zoneContact': 'zone',
}
CONTACT_FIELDS = ('name', 'organization', 'email', 'telephone', 'street', 'city', 'state', 'postalCode', 'country')


def _record_date(record: dict[str, Any]) -> str:
    """When the snapshot was taken (falls back to the record's own dates)."""
    audit = record.get('audit') or {}
    for value in (audit.get('updatedDate'), record.get('updatedDateISO8601'),
                  audit.get('createdDate'), record.get('createdDateISO8601')):
        if value:
            return str(value)[:10]
    return ''


def _change_text(value) -> str:
    return ', '.join(value) if isinstance(value, list) else (value or '(none)')


def _clean(value: Any) -> Optional[str]:
    text = str(value or '').strip()
    return text or None


def _contact(raw: dict[str, Any]) -> Optional[dict[str, Any]]:
    contact = {k: _clean(raw.get(k)) for k in CONTACT_FIELDS}
    if not any(contact.values()):
        return None
    private = is_private(contact)
    if not private:
        contact = without_redactions(contact)
    contact['privacy'] = private
    return contact


def _summary(contact: Optional[dict[str, Any]]) -> str:
    if not contact:
        return ''
    return ' / '.join(v for v in (contact.get('name'), contact.get('organization'), contact.get('email')) if v)


def reanalyzed(result: dict[str, Any]) -> dict[str, Any]:
    """A saved WHOIS history analysed again from its records, so it follows today's rules
    whatever was saved with it."""
    records = result.get('records')
    if not isinstance(records, list) or not records:
        return result
    return {**result, 'analysis': analyze_whois_history([r for r in records if isinstance(r, dict)])}


def analyze_whois_history(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Everyone ever listed, registrar/name server periods and a change log."""
    records = [r for r in records if not is_network_record(r)]
    snapshots = sorted(records, key=_record_date)
    contacts: dict[tuple, dict[str, Any]] = {}
    registrars: dict[str, dict[str, str]] = {}
    nameservers: dict[str, dict[str, str]] = {}
    timeline: list[dict[str, Any]] = []
    previous: Optional[dict[str, Any]] = None

    def seen(table: dict[str, dict[str, str]], key: str, date: str):
        entry = table.setdefault(key, {'first_seen': date, 'last_seen': date})
        if date:
            entry['first_seen'] = min(filter(None, [entry['first_seen'], date]))
            entry['last_seen'] = max(entry['last_seen'] or '', date)

    for record in snapshots:
        date = _record_date(record)
        registrar = _clean(record.get('registrarName'))
        ns = sorted({str(n).lower().rstrip('.') for n in (record.get('nameServers') or []) if n})
        state = {'registrar': registrar, 'nameservers': ns,
                 'status': sorted(set(record.get('status') or [])) if isinstance(record.get('status'), list)
                 else _clean(record.get('status'))}
        for field, role in CONTACT_ROLES.items():
            contact = _contact(record.get(field) or {})
            state[role] = _summary(contact)
            if not contact:
                continue
            key = tuple((contact.get(k) or '').lower() for k in ('name', 'organization', 'email', 'telephone'))
            entry = contacts.setdefault(key, {**contact, 'roles': [], 'first_seen': date, 'last_seen': date})
            if role not in entry['roles']:
                entry['roles'].append(role)
            if date:
                entry['first_seen'] = min(filter(None, [entry['first_seen'], date]))
                entry['last_seen'] = max(entry['last_seen'] or '', date)
        if registrar:
            seen(registrars, registrar, date)
        for n in ns:
            seen(nameservers, n, date)

        changes = []
        if previous is not None:
            for key in ('registrar', 'nameservers', 'registrant', 'admin', 'tech', 'status'):
                before, after = previous.get(key), state.get(key)
                if before != after and (before or after):
                    changes.append({'field': key, 'from': _change_text(before), 'to': _change_text(after)})
        if changes or previous is None:
            timeline.append({
                'date': date,
                'first': previous is None,
                'registrar': registrar,
                'registrant': state.get('registrant'),
                'created': _clean(record.get('createdDateISO8601')),
                'expires': _clean(record.get('expiresDateISO8601')),
                'changes': changes,
            })
        previous = state

    created = sorted(filter(None, (_clean(r.get('createdDateISO8601')) for r in records)))

    def ordered(table):
        return [{'name': k, **v} for k, v in sorted(table.items(), key=lambda kv: kv[1]['first_seen'] or '')]

    people = sorted(contacts.values(), key=lambda c: (c['privacy'], c['first_seen'] or ''))
    return {
        'snapshots': len(snapshots),
        'first_snapshot': _record_date(snapshots[0]) if snapshots else None,
        'last_snapshot': _record_date(snapshots[-1]) if snapshots else None,
        'first_registered': created[0][:10] if created else None,
        'contacts': people,
        'real_contacts': sum(1 for c in people if not c['privacy']),
        'registrars': ordered(registrars),
        'nameservers': ordered(nameservers),
        'timeline': list(reversed(timeline)),
    }
