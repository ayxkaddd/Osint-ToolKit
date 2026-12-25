"""Whether a WHOIS contact says anything about who registered a domain.

Two different things hide an owner. A privacy service puts its own name, phone and
address in the record, so nothing in that contact is theirs. Redaction blanks some
fields and may leave others: what is left is real.

static/js/services/ns_attribution.js has the same two patterns: keep them in step."""
import re
from typing import Any

# A company that stands in for the registrant (its name in a name or organisation).
# "Redacted for Privacy" is redaction, not a service, and "Acme Private Limited" is neither.
SERVICE = (
    r"privacy (service|protect|guard|hero|inc\b|llc\b|ltd\b|limited|corp)|(whois|domains?|contact|registration) ?privacy|"
    r"withheld for privacy (ehf|llc)|whois ?guard|domains? ?by ?proxy|privacyguardian|private (registration|by design|whois)|"
    r"(domain|identity) protect(ion)? (service|ltd|llc|inc)|protected domain services|proxy (service|protection|registration)|"
    r"whois ?(proxy|protect|agent)|super privacy|digital privacy corporation|perfect privacy|privacydotlink|njalla|1337 services"
)
# A value that says nothing: redaction notices, and whole values that only fill the field
HIDDEN = (
    SERVICE + r"|redacted|\bprivacy\b|withheld|not disclosed|non-public|gdpr|masked|masking|anonymi[sz]|data protected|"
    r"contact the registrar|\brdds\b|contact domain holder|statutory|on behalf of|"
    r"^(private( person| registrant)?|protected|not available|n/?a|none|null|-+|anonymous|domain admin(istrator)?)$"
)
# Email domains of privacy services: the address only forwards
SERVICE_DOMAIN = (
    r"@[^@]*(privacy|whoisguard|whois-?(proxy|protect|agent)|domainsbyproxy|protecteddomainservices|anonymi[sz]|"
    r"1and1-private|identity-?protect|privatewhois|proxy\.dreamhost|njal\.la)"
)

# A registrar's or registry's complaints desk, which some answers give as the owner's email
DESK_EMAIL = r"^[^@]*abuse[^@]*@"

SERVICE_RE = re.compile(SERVICE, re.I)
HIDDEN_RE = re.compile(HIDDEN, re.I)
SERVICE_DOMAIN_RE = re.compile(SERVICE_DOMAIN, re.I)
DESK_EMAIL_RE = re.compile(DESK_EMAIL, re.I)
EMAIL_RE = re.compile(r"^[^\s@/]+@[^\s@/]+\.[a-z]{2,}$", re.I)

# Who hands out IP addresses: their records describe a network, not a domain
REGISTRIES = re.compile(r"^(ARIN|RIPE( ?NCC)?|APNIC|LACNIC|AFRINIC)$", re.I)
NETWORK_TEXT = re.compile(r"^(NetRange|inetnum|inet6num):", re.I | re.M)

WHO = ("name", "organization", "org", "registrant")
ADDRESS = ("street", "city", "state", "postalCode", "country")


def hidden(value: Any) -> bool:
    return bool(HIDDEN_RE.search(str(value or "").strip()))


def real_email(value: Any) -> bool:
    """The registrant's own address: not a notice, a contact form's URL, a forwarder or an
    abuse desk."""
    text = str(value or "").strip()
    return bool(EMAIL_RE.match(text)) and not hidden(text) and not SERVICE_DOMAIN_RE.search(text) \
        and not DESK_EMAIL_RE.search(text)


def is_private(contact: dict[str, Any]) -> bool:
    """A privacy service's contact, or one with no name, organisation or email of its own.
    A phone or an address alone is the service's or the registrar's."""
    if any(SERVICE_RE.search(str(contact.get(k) or "")) for k in WHO):
        return True
    named = any(contact.get(k) and not hidden(contact[k]) for k in WHO)
    return not (named or real_email(contact.get("email")))


def without_redactions(contact: dict[str, Any]) -> dict[str, Any]:
    """A real contact without the fields that were redacted."""
    out = dict(contact)
    for key in (*WHO, *ADDRESS):
        if out.get(key) and hidden(out[key]):
            out[key] = None
    if out.get("email") and not real_email(out["email"]):
        out["email"] = None
    if out.get("telephone") and hidden(out["telephone"]):
        out["telephone"] = None
    return out


def is_network_record(record: dict[str, Any]) -> bool:
    """An IP range's record that an archive filed under a domain it hosts: whoever is in it
    (Cloudflare, say) runs the network and didn't register the domain."""
    return bool(REGISTRIES.match(str(record.get("registrarName") or "").strip())
                or NETWORK_TEXT.search(str(record.get("cleanText") or record.get("rawText") or "")))


def without_private_contacts(result: dict[str, Any]) -> dict[str, Any]:
    """A WHOIS history result for reading identifiers: contacts of privacy services and of
    IP networks taken out and redacted fields blanked. Lists keep their places, so JSON paths still hold."""
    def clean(contact: Any) -> Any:
        if not isinstance(contact, dict):
            return contact
        return {} if is_private(contact) else without_redactions(contact)

    out = dict(result)
    records = result.get("records")
    if isinstance(records, list):
        out["records"] = [{k: ({} if is_network_record(r) else clean(v)) if k.endswith("Contact") else v
                           for k, v in r.items()}
                          if isinstance(r, dict) else r for r in records]
    analysis = result.get("analysis")
    if isinstance(analysis, dict):
        out["analysis"] = {**analysis, "contacts": [clean(c) for c in analysis.get("contacts") or []]}
    return out
