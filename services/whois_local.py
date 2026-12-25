"""WHOIS from this computer: RDAP over HTTPS for the TLDs that have it (IANA's list
names the server for each), the WHOIS protocol (port 43) for the rest.

With WHOIS_PROXY=true the lookups go through the proxy pool (services/proxy_pool.py),
a direct connection when no proxy answers; ``via`` in the answer says which it was.
The answer has the same fields as the remote server's (services/whois_service.py),
with the RDAP answer itself in ``domain_raw_text`` (the NS page reads it).
"""
import asyncio
import base64
import ipaddress
import json
import logging
import re
import struct
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Optional, TypeVar
from urllib.parse import unquote, urlparse

import httpx

from services.ns_attribution import _vcard, parse_rdap
from utils.config import get_setting

logger = logging.getLogger(__name__)
T = TypeVar("T")

BOOTSTRAP_URL = "https://data.iana.org/rdap/dns.json"
BOOTSTRAP_FILE = Path("assets") / "rdap-dns.json"
BOOTSTRAP_MAX_AGE = 24 * 3600
TIMEOUT = 15.0
PROXY_ATTEMPT = 12.0           # seconds a proxy gets before the next one, then direct
WHOIS_MAX_BYTES = 512 * 1024
IANA_WHOIS = "whois.iana.org"
# WHOIS servers that want more than the bare domain
QUERY_FORMATS = {"whois.denic.de": "-T dn,ace {}", "whois.jprs.jp": "{}/e", "whois.verisign-grs.com": "domain {}"}

_bootstrap: dict[str, Any] = {"at": 0.0, "services": {}}
_bootstrap_lock: Optional[asyncio.Lock] = None
_whois_servers: dict[str, Optional[str]] = {}   # tld -> its port-43 server (None: IANA knows none)


class WhoisLookupError(Exception):
    def __init__(self, message: str, not_found: bool = False):
        super().__init__(message)
        self.not_found = not_found


def use_proxy() -> bool:
    return (get_setting("WHOIS_PROXY") or "").strip().lower() == "true"


async def through_proxy(send: Callable[[Optional[str]], Awaitable[T]]) -> tuple[T, str]:
    """``send(proxy_url)``, through the pool when WHOIS_PROXY is on; also "proxy" or
    "direct" for how it went."""
    if not use_proxy():
        return await send(None), "direct"
    from utils.proxy_transport import send_rotating
    how = {"via": "direct"}

    async def attempt(proxy: Optional[str]):
        try:
            answer = await send(proxy)
        except WhoisLookupError as e:
            if not e.not_found:
                raise          # the next proxy, or direct, is tried
            answer = e         # an answer all the same: no other proxy is asked
        how["via"] = "proxy" if proxy else "direct"
        return answer

    answer = await send_rotating(attempt, replayable=True, connect_error=lambda e: True,
                                 attempt_timeout=PROXY_ATTEMPT)
    if isinstance(answer, WhoisLookupError):
        raise answer
    return answer, how["via"]


# ---------------------------------------------------------------------------
# RDAP
# ---------------------------------------------------------------------------

async def _bootstrap_services() -> dict[str, str]:
    """TLD -> its RDAP server, from IANA's list (kept in assets/ for a day)."""
    global _bootstrap_lock
    if _bootstrap["services"] and time.time() - _bootstrap["at"] < BOOTSTRAP_MAX_AGE:
        return _bootstrap["services"]
    _bootstrap_lock = _bootstrap_lock or asyncio.Lock()
    async with _bootstrap_lock:
        if _bootstrap["services"] and time.time() - _bootstrap["at"] < BOOTSTRAP_MAX_AGE:
            return _bootstrap["services"]
        data, at = None, time.time()
        try:
            if time.time() - BOOTSTRAP_FILE.stat().st_mtime < BOOTSTRAP_MAX_AGE:
                data, at = json.loads(BOOTSTRAP_FILE.read_text(encoding="utf-8")), BOOTSTRAP_FILE.stat().st_mtime
        except (OSError, ValueError):
            pass
        if data is None:
            try:
                # IANA's public list: nothing about the lookup in it, so never through a proxy
                async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
                    response = await client.get(BOOTSTRAP_URL)
                    response.raise_for_status()
                    data = response.json()
                BOOTSTRAP_FILE.parent.mkdir(exist_ok=True)
                tmp = BOOTSTRAP_FILE.with_suffix(".json.part")
                tmp.write_text(json.dumps(data), encoding="utf-8")
                tmp.replace(BOOTSTRAP_FILE)
            except (httpx.HTTPError, ValueError, OSError) as e:
                logger.warning("Could not fetch IANA's RDAP list: %s", e)
                try:   # an old copy is better than none
                    data = json.loads(BOOTSTRAP_FILE.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = {}
        services = {}
        for tlds, urls in (data or {}).get("services") or []:
            url = next((u for u in urls if u.startswith("https://")), urls[0] if urls else None)
            if not url:
                continue
            for tld in tlds:
                services[tld.lower()] = url if url.endswith("/") else url + "/"
        _bootstrap.update(at=at, services=services)
        return services


async def _rdap_get(url: str, proxy: Optional[str]) -> dict[str, Any]:
    async with httpx.AsyncClient(proxy=proxy, timeout=TIMEOUT, follow_redirects=True,
                                 headers={"Accept": "application/rdap+json, application/json"}) as client:
        response = await client.get(url)
    if response.status_code == 404:
        raise WhoisLookupError("not registered (the registry's RDAP server has no such domain)", not_found=True)
    if response.status_code >= 400:
        raise WhoisLookupError(f"the RDAP server answered HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError as e:
        raise WhoisLookupError("the RDAP server's answer could not be read") from e
    if not isinstance(data, dict):
        raise WhoisLookupError("the RDAP server's answer could not be read")
    return data


def _registrar_link(data: dict[str, Any]) -> Optional[str]:
    """The registrar's own RDAP record (it has the contacts, the registry often not)."""
    for link in data.get("links") or []:
        if isinstance(link, dict) and link.get("rel") == "related" and "rdap" in str(link.get("type") or "") \
                and str(link.get("href") or "").startswith("https://"):
            return link["href"]
    return None


async def _rdap(domain: str, base: str) -> tuple[dict[str, Any], str]:
    async def fetch(proxy: Optional[str]) -> dict[str, Any]:
        data = await _rdap_get(f"{base}domain/{domain}", proxy)
        link = _registrar_link(data)
        if link:
            try:
                registrar = await _rdap_get(link, proxy)
            except (WhoisLookupError, httpx.HTTPError):
                registrar = None
            # the registrar's contacts next to the registry's entities
            if registrar:
                extra = [e for e in registrar.get("entities") or [] if isinstance(e, dict)
                         and not {"registrar"} & set(e.get("roles") or [])]
                data = {**data, "entities": (data.get("entities") or []) + extra}
        return data

    try:
        return await through_proxy(fetch)
    except httpx.HTTPError as e:
        raise WhoisLookupError(f"the RDAP server for .{domain.rsplit('.', 1)[-1]} did not answer") from e


def _abuse_email(entities: Any) -> Optional[str]:
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        if "abuse" in (entity.get("roles") or []):
            email = _vcard(entity).get("email")
            if email:
                return email
        found = _abuse_email(entity.get("entities"))
        if found:
            return found
    return None


def from_rdap(data: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_rdap(data) or {}
    events = {e.get("eventAction"): e.get("eventDate") for e in data.get("events") or [] if isinstance(e, dict)}
    registrant = next((c for c in parsed.get("contacts") or [] if "registrant" in (c.get("roles") or [])), {})
    return {
        "registrant": registrant.get("org") or registrant.get("name"),
        "email": registrant.get("email"),
        "abuse_email": _abuse_email(data.get("entities")),
        "creation_date": events.get("registration"),
        "expiration_date": events.get("expiration"),
        "updated_date": events.get("last changed"),
        "registrar": parsed.get("registrar"),
        "nameservers": sorted({str(ns.get("ldhName")).lower().rstrip(".") for ns in data.get("nameservers") or []
                               if isinstance(ns, dict) and ns.get("ldhName")}),
        "statuses": [str(s) for s in data.get("status") or []],
        "registrant_country": registrant.get("country") or None,
        "domain_raw_text": json.dumps(data, ensure_ascii=False),
        "source": "rdap",
    }


# ---------------------------------------------------------------------------
# WHOIS (port 43), for TLDs without RDAP
# ---------------------------------------------------------------------------

async def _read_exactly(reader: asyncio.StreamReader, n: int) -> bytes:
    try:
        return await reader.readexactly(n)
    except asyncio.IncompleteReadError as e:
        raise ConnectionError("the proxy closed the connection") from e


async def open_tunnel(host: str, port: int, proxy: Optional[str]) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A TCP connection to host:port, directly or through an http (CONNECT), socks4 or
    socks5 proxy given as a URL."""
    if not proxy:
        return await asyncio.open_connection(host, port)
    parsed = urlparse(proxy)
    scheme = parsed.scheme.lower()
    user, password = unquote(parsed.username or ""), unquote(parsed.password or "")
    reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
    try:
        if scheme in ("http", "https"):
            auth = f"Proxy-Authorization: Basic {base64.b64encode(f'{user}:{password}'.encode()).decode()}\r\n" \
                if user else ""
            writer.write(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{auth}\r\n".encode())
            await writer.drain()
            status = await reader.readline()
            if not re.match(rb"HTTP/1\.[01] 200", status):
                raise ConnectionError(f"the proxy refused: {status[:60]!r}")
            while (await reader.readline()).strip():
                pass
        elif scheme in ("socks5", "socks5h"):
            writer.write(b"\x05\x02\x00\x02" if user else b"\x05\x01\x00")
            await writer.drain()
            version, method = await _read_exactly(reader, 2)
            if version != 5 or method == 0xFF:
                raise ConnectionError("the SOCKS proxy refused")
            if method == 2:
                writer.write(bytes([1, len(user)]) + user.encode() + bytes([len(password)]) + password.encode())
                await writer.drain()
                if (await _read_exactly(reader, 2))[1] != 0:
                    raise ConnectionError("the SOCKS proxy refused the login")
            name = host.encode("idna")
            writer.write(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + struct.pack(">H", port))
            await writer.drain()
            reply = await _read_exactly(reader, 4)
            if reply[1] != 0:
                raise ConnectionError(f"the SOCKS proxy could not connect (code {reply[1]})")
            skip = {1: 4, 4: 16}.get(reply[3])
            if skip is None:
                skip = (await _read_exactly(reader, 1))[0]
            await _read_exactly(reader, skip + 2)
        elif scheme == "socks4":
            # SOCKS4a: the proxy resolves the name
            writer.write(b"\x04\x01" + struct.pack(">H", port) + b"\x00\x00\x00\x01" + user.encode() + b"\x00"
                         + host.encode("idna") + b"\x00")
            await writer.drain()
            if (await _read_exactly(reader, 8))[1] != 0x5A:
                raise ConnectionError("the SOCKS4 proxy could not connect")
        else:
            raise ConnectionError(f"{scheme} proxies can't carry WHOIS")
    except BaseException:
        writer.close()
        raise
    return reader, writer


async def _whois_query(server: str, query: str, proxy: Optional[str]) -> str:
    async def ask() -> str:
        reader, writer = await open_tunnel(server, 43, proxy)
        try:
            writer.write(f"{query}\r\n".encode())
            await writer.drain()
            data = b""
            while len(data) < WHOIS_MAX_BYTES:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                data += chunk
        finally:
            writer.close()
        return data.decode("utf-8", errors="replace")

    try:
        return await asyncio.wait_for(ask(), TIMEOUT)
    except (OSError, ConnectionError, asyncio.TimeoutError) as e:
        hint = "" if proxy else " (some WHOIS servers block whole networks: WHOIS through proxies, in Settings, may get through)"
        raise WhoisLookupError(f"{server} did not answer{hint}") from e


async def _whois_server(tld: str, proxy: Optional[str]) -> Optional[str]:
    if tld not in _whois_servers:
        text = await _whois_query(IANA_WHOIS, tld, proxy)
        match = re.search(r"^[ \t]*(?:refer|whois):[ \t]*(\S+)", text, re.M | re.I)
        _whois_servers[tld] = match.group(1).lower() if match else None
    return _whois_servers[tld]


NOT_FOUND_TEXT = re.compile(r"no match|not found|no entries found|no data found|no object found|"
                            r"status:\s*(?:free|available)|is available for registration|domain not found", re.I)


async def _port43(domain: str) -> tuple[str, str]:
    """(the WHOIS text, how it went), following one referral to a registrar's server."""
    tld = domain.rsplit(".", 1)[-1]

    async def ask(proxy: Optional[str]) -> str:
        server = await _whois_server(tld, proxy)
        if not server:
            raise WhoisLookupError(f"no WHOIS or RDAP server is known for .{tld}")
        text = await _whois_query(server, QUERY_FORMATS.get(server, "{}").format(domain), proxy)
        referral = re.search(r"^[ \t]*Registrar WHOIS Server:[ \t]*(\S+)", text, re.M | re.I)
        if referral and referral.group(1).lower() not in (server, ""):
            try:
                text += "\n" + await _whois_query(re.sub(r"^\w+://", "", referral.group(1)).strip("/"), domain, proxy)
            except WhoisLookupError:
                pass
        return text

    return await through_proxy(ask)


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _when(value: Any) -> Optional[str]:
    value = _first(value)
    if value is None or value == "":
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def from_whois_text(domain: str, text: str) -> dict[str, Any]:
    from whois.parser import WhoisEntry
    try:
        entry = WhoisEntry.load(domain, text)
    except Exception:   # noqa: BLE001 - the parser fails in many ways on odd servers
        entry = {}
    get = entry.get if hasattr(entry, "get") else (lambda _key, default=None: default)
    emails = get("emails") or []
    emails = [emails] if isinstance(emails, str) else list(emails)
    abuse = next((e for e in emails if "abuse" in str(e).lower()), None)
    owner = next((e for e in emails if "abuse" not in str(e).lower()), None)
    nameservers = get("name_servers") or []
    nameservers = [nameservers] if isinstance(nameservers, str) else nameservers
    statuses = get("status") or []
    statuses = [statuses] if isinstance(statuses, str) else statuses
    return {
        "registrant": _first(get("org")) or _first(get("name")),
        "email": owner,
        "abuse_email": abuse,
        "creation_date": _when(get("creation_date")),
        "expiration_date": _when(get("expiration_date")),
        "updated_date": _when(get("updated_date")),
        "registrar": _first(get("registrar")),
        "nameservers": sorted({str(n).lower().rstrip(".") for n in nameservers if n}),
        "statuses": [str(s) for s in statuses],
        "registrant_country": _first(get("country")),
        "domain_raw_text": text,
        "source": "whois",
    }


# ---------------------------------------------------------------------------

DOMAIN_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")


def clean_domain(domain: str) -> str:
    host = re.sub(r"^\w+://", "", (domain or "").strip().lower()).split("/")[0].split(":")[0].rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as e:
        raise WhoisLookupError("not a domain name") from e
    try:
        ipaddress.ip_address(host)
        raise WhoisLookupError("an IP address, not a domain name")
    except ValueError:
        pass
    if not DOMAIN_RE.match(host):
        raise WhoisLookupError("not a domain name")
    return host


async def lookup(domain: str) -> dict[str, Any]:
    """WHOIS of a domain from this computer. Raises WhoisLookupError."""
    domain = clean_domain(domain)
    tld = domain.rsplit(".", 1)[-1]
    base = (await _bootstrap_services()).get(tld)
    if base:
        data, via = await _rdap(domain, base)
        return {**from_rdap(data), "via": via}
    text, via = await _port43(domain)
    if NOT_FOUND_TEXT.search(text[:2000]) and not re.search(r"creat|regist", text[:4000], re.I):
        raise WhoisLookupError("not registered (the WHOIS server has no such domain)", not_found=True)
    return {**from_whois_text(domain, text), "via": via}
