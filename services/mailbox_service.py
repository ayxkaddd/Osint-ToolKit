"""Is a username also a mailbox? someuser -> someuser@gmail.com, @outlook.com, @proton.me ...

Each provider is asked the way its own signup or sign-in page asks ("is this name
taken?", "does this account exist?"), or, for Yandex, its public Music user lookup.
No password reset or recovery flows: nothing reaches the owner of the address.

A check that can't tell says so (status "error" and why); an error is never turned
into "not registered".

Most methods are adapted from mailcat (https://github.com/sharsil/mailcat, Apache
License 2.0, copyright the mailcat authors). Gmail asks Google's People API the way
GHunt does (https://github.com/mxrch/GHunt), with the GHunt session saved on this
machine, and only once the operator has allowed it (GMAIL_CHECK_USE_GOOGLE_SESSION).

Run from the command line: python -m services.mailbox_service check NAME [NAME...]
                           python -m services.mailbox_service selftest [KNOWN-NAME...]
"""
import asyncio
import base64
import hashlib
import json
import logging
import random
import re
import string
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx

from utils.browser_client import BrowserClient, BrowserResponse, RequestError, RequestTimeout
from utils.config import get_setting

logger = logging.getLogger(__name__)

FOUND, NOT_FOUND, ERROR, SKIPPED = "found", "not_found", "error", "skipped"
PROVIDER_TIMEOUT = 25.0  # Proton slows its availability answer down on purpose (~10s)
REQUEST_TIMEOUT = 15.0
MAX_PARALLEL = 24  # every provider at once
# Seconds between the per-domain requests of providers that throttle bursts (Mail.ru, Rambler)
BURST_GAP = 0.35

GMAIL_PERMISSION_KEY = "GMAIL_CHECK_USE_GOOGLE_SESSION"
GHUNT_CREDS_KEY = "GHUNT_CREDS_PATH"
# Google Photos' own web API key and origin: the People API answers lookups from that site
GOOGLE_WEB_KEY = "AIzaSyAa2odBewW-sPJu3jMORr0aNedh3YlkiQc"
GOOGLE_WEB_ORIGIN = "https://photos.google.com"
GOOGLE_LOOKUP_URL = "https://people-pa.clients6.google.com/v2/people/lookup"


class CheckError(Exception):
    """The provider's answer doesn't say either way; the message says why."""


@dataclass
class MailboxResult:
    provider: str
    email: str
    status: str
    reason: Optional[str] = None
    aliases: list[str] = field(default_factory=list)  # other addresses of the same account
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], {})}


@dataclass
class Provider:
    id: str
    name: str
    domains: list[str]
    check: Callable[[str, BrowserClient], Awaitable[list[MailboxResult]]]
    # The names the provider allows (lowercase); others are "not a valid address there"
    local_re: re.Pattern = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
    note: str = ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _rand(n: int = 12) -> str:
    return "".join(random.choices(string.ascii_lowercase, k=n))


def _unexpected(resp: BrowserResponse, provider: str = "") -> CheckError:
    """Why an answer can't be read: rate limit, a bot check, or something new."""
    code = resp.status_code
    if code == 429:
        return CheckError("Rate limited (HTTP 429) - try again later")
    head = resp.text[:20000].lower()
    if any(m in head for m in ("cf-chl", "challenge-platform", "just a moment", "captcha", "ddos-guard")):
        return CheckError(f"Blocked by a bot check (HTTP {code})")
    if code in (401, 403):
        return CheckError(f"Access denied (HTTP {code}) - the site blocks automated checks")
    if code >= 500:
        return CheckError(f"The site had an error (HTTP {code})")
    return CheckError(f"Unexpected answer (HTTP {code}){' from ' + provider if provider else ''}")


def _json(resp: BrowserResponse, provider: str = "") -> Any:
    try:
        return json.loads(resp.content or b"null")
    except ValueError:
        raise _unexpected(resp, provider) from None


def _found(provider: str, email: str, **kwargs) -> MailboxResult:
    return MailboxResult(provider, email, FOUND, **kwargs)


def _missing(provider: str, email: str) -> MailboxResult:
    return MailboxResult(provider, email, NOT_FOUND)


async def _each_domain(provider: str, local: str, domains: list[str],
                       one: Callable[[str], Awaitable[bool]], gap: float = 0.0) -> list[MailboxResult]:
    """One answer per domain (separate accounts): an error on one domain stays on that one.
    ``gap`` spaces the requests out for providers that rate-limit bursts."""
    async def run(i: int, domain: str) -> MailboxResult:
        email = f"{local}@{domain}"
        if gap:
            await asyncio.sleep(i * gap)
        try:
            return _found(provider, email) if await one(email) else _missing(provider, email)
        except Exception as e:  # noqa: BLE001
            return MailboxResult(provider, email, ERROR, _reason(e))
    return list(await asyncio.gather(*(run(i, d) for i, d in enumerate(domains))))


def _reason(error: BaseException) -> str:
    if isinstance(error, (asyncio.TimeoutError, RequestTimeout)):
        return "Timeout"
    if isinstance(error, CheckError):
        return str(error)
    if isinstance(error, RequestError):
        return f"Couldn't connect: {error}"
    logger.warning("mailbox check failed: %r", error)
    return "Unexpected error"


def _multipart(fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = f"----mb{uuid.uuid4().hex}"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()]
    return ("".join(parts) + f"--{boundary}--\r\n").encode(), f"multipart/form-data; boundary={boundary}"


# ---------------------------------------------------------------------------
# Gmail: Google's People API, with the operator's GHunt session (opt-in)
# ---------------------------------------------------------------------------

def gmail_permission() -> bool:
    return (get_setting(GMAIL_PERMISSION_KEY) or "").strip().lower() in ("1", "true", "yes", "on")


def ghunt_creds_path() -> Path:
    return Path(get_setting(GHUNT_CREDS_KEY) or Path.home() / ".malfrats" / "ghunt" / "creds.m").expanduser()


def _google_cookies() -> Optional[dict[str, str]]:
    """Cookies of the GHunt session (base64 JSON). The tokens in it are not read."""
    path = ghunt_creds_path()
    if not path.is_file():
        return None
    try:
        cookies = json.loads(base64.b64decode(path.read_text(encoding="utf-8")).decode())["cookies"]
    except Exception:  # noqa: BLE001
        raise CheckError("The GHunt session file can't be read - run: ghunt login") from None
    return {str(k): str(v) for k, v in cookies.items()} if isinstance(cookies, dict) else None


def _sapisidhash(sapisid: str, origin: str, now: Optional[int] = None) -> str:
    ts = str(now if now is not None else int(time.time()))
    return f"{ts}_{hashlib.sha1(f'{ts} {sapisid} {origin}'.encode()).hexdigest()}"


async def google_account(email: str) -> MailboxResult:
    """Whether ``email`` is a Google account. Direct, never through a proxy: the session's
    cookies must not cross a public proxy, and a foreign address on the operator's
    session can set off a Google security alert."""
    name = "Gmail"
    if not gmail_permission():
        return MailboxResult(name, email, SKIPPED, "Needs your permission (uses your Google session)",
                             details={"needs_permission": True})
    cookies = _google_cookies()
    if not cookies:
        return MailboxResult(name, email, SKIPPED, "No GHunt session on this machine - run: ghunt login")
    sapisid = cookies.get("SAPISID")
    if not sapisid:
        return MailboxResult(name, email, SKIPPED, "The GHunt session has no SAPISID cookie - run: ghunt login")
    headers = {"X-Goog-Api-Key": GOOGLE_WEB_KEY, "Origin": GOOGLE_WEB_ORIGIN, "Referer": GOOGLE_WEB_ORIGIN + "/",
               "Authorization": f"SAPISIDHASH {_sapisidhash(sapisid, GOOGLE_WEB_ORIGIN)}"}
    params = {"id": email, "type": "EMAIL", "matchType": "EXACT",
              "requestMask.includeField.paths": "person.metadata"}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, trust_env=False, cookies=cookies) as client:
        r = await client.get(GOOGLE_LOOKUP_URL, params=params, headers=headers)
    if r.status_code in (401, 403):
        raise CheckError("Google refused the session (expired?) - run: ghunt login")
    if r.status_code == 429:
        raise CheckError("Rate limited by Google - try again later")
    if r.status_code != 200:
        raise CheckError(f"Unexpected answer from Google (HTTP {r.status_code})")
    try:
        data = r.json() if r.content.strip() else {}
    except ValueError:
        raise CheckError("Unexpected answer from Google") from None
    person = next(iter((data.get("people") or {}).values()), None) if isinstance(data, dict) else None
    if not person:
        return _missing(name, email)
    for source in person.get("metadata", {}).get("identityInfo", {}).get("sourceIds", []):
        if source.get("container") == "PROFILE":
            return _found(name, email, details={"gaia_id": source.get("id") or person.get("personId")})
    # Known only from the operator's own contacts: not a Google account
    return _missing(name, email)


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

# Each is a separate account; the regional ones are common in their countries
MS_DOMAINS = ["outlook.com", "hotmail.com", "live.com", "msn.com",
              "hotmail.fr", "hotmail.co.uk", "hotmail.de", "hotmail.it", "hotmail.es",
              "live.fr", "live.co.uk", "live.ru", "outlook.fr", "outlook.de"]


async def microsoft_account(email: str, http: BrowserClient) -> bool:
    """Is any address (not only Microsoft's own) a Microsoft account? The sign-in page's
    question (also services/email_checks.py)."""
    # IfExistsResult: 0/5/6 a Microsoft account, 1 none; ThrottleStatus: answers can't be trusted
    r = await http.request("POST", "https://login.microsoftonline.com/common/GetCredentialType",
                           json={"Username": email, "isOtherIdpSupported": "true"},
                           headers={"Origin": "https://login.microsoftonline.com",
                                    "Referer": "https://login.microsoftonline.com/"})
    d = _json(r, "Microsoft")
    if not isinstance(d, dict) or r.status_code != 200:
        raise _unexpected(r, "Microsoft")
    if d.get("ThrottleStatus") not in (0, None):
        raise CheckError("Rate limited by Microsoft - try again later")
    if d.get("IfExistsResult") in (0, 5, 6):
        return True
    if d.get("IfExistsResult") == 1:
        return False
    raise CheckError(f"Unexpected answer from Microsoft (IfExistsResult {d.get('IfExistsResult')})")


async def check_microsoft(local: str, http: BrowserClient) -> list[MailboxResult]:
    return await _each_domain("Microsoft", local, MS_DOMAINS, lambda email: microsoft_account(email, http))


async def check_gmail(local: str, http: BrowserClient) -> list[MailboxResult]:
    return [await google_account(f"{local}@gmail.com")]


PROTON_ALIASES = ["protonmail.com", "pm.me", "protonmail.ch"]
# The signup check answers anonymous visitors of this (older) web app version; the current
# one needs a session. "This web page is out of date" (code 5003) means it was retired.
PROTON_APP_VERSION = "web-mail@5.0.70.0"
PROTON_TRIES = 3


async def check_proton(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The signup page's "is this username free?". Proton blurs it: about a third of free
    # names come back "already used", picked anew on each request, but only a name that is
    # really taken comes with suggestions (john -> john5986...). A decoy is asked again.
    # The key server is no help: it makes up a key for any name.
    email = f"{local}@proton.me"
    for _ in range(PROTON_TRIES):
        r = await http.request("GET", "https://account.proton.me/api/core/v4/users/available"
                               f"?Name={quote(email)}&ParseDomain=1",
                               headers={"x-pm-appversion": PROTON_APP_VERSION,
                                        "Accept": "application/vnd.protonmail.v1+json"})
        d = _json(r, "Proton")
        code = d.get("Code") if isinstance(d, dict) else None
        if r.status_code == 200 and code == 1000:
            return [_missing("Proton", email)]
        if r.status_code == 409 and code == 12106:
            if (d.get("Details") or {}).get("Suggestions"):
                return [_found("Proton", email, aliases=[f"{local}@{a}" for a in PROTON_ALIASES])]
            continue
        if code == 5003:
            raise CheckError("Proton retired the app version this check uses - the check needs updating")
        raise _unexpected(r, "Proton")
    raise CheckError("Proton hid the answer (asked three times)")


MAILRU_DOMAINS = ["mail.ru", "bk.ru", "inbox.ru", "list.ru", "internet.ru"]


async def check_mailru(local: str, http: BrowserClient) -> list[MailboxResult]:
    async def one(email: str) -> bool:
        r = await http.request("POST", "https://account.mail.ru/api/v1/user/exists", data={"email": email})
        d = _json(r, "Mail.ru")
        body = d.get("body") if isinstance(d, dict) else None
        if r.status_code != 200 or not isinstance(body, dict) or "exists" not in body:
            raise _unexpected(r, "Mail.ru")
        return bool(body["exists"])
    return await _each_domain("Mail.ru", local, MAILRU_DOMAINS, one, gap=BURST_GAP)


YANDEX_ALIASES = ["yandex.com", "ya.ru", "yandex.by", "yandex.kz", "yandex.ua"]


async def check_yandex(local: str, http: BrowserClient) -> list[MailboxResult]:
    # Yandex Music's public user lookup resolves any Yandex login: an account that never
    # used Music is "owner must have music sid", a login nobody has can't be resolved at all
    email = f"{local}@yandex.ru"
    r = await http.request("GET", f"https://api.music.yandex.net/users/{quote(local)}")
    d = _json(r, "Yandex")
    if not isinstance(d, dict):
        raise _unexpected(r, "Yandex")
    message = str((d.get("error") or {}).get("message") or "")
    if (r.status_code == 200 and isinstance(d.get("result"), dict)) or (r.status_code == 403 and "music sid" in message):
        return [_found("Yandex", email, aliases=[f"{local}@{a}" for a in YANDEX_ALIASES])]
    if r.status_code == 401 and "ownerUid" in message:
        return [_missing("Yandex", email)]
    raise _unexpected(r, "Yandex")


async def check_mailde(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The signup page's check: GET /de/availability/<base64 address>. "Not available" is also
    # the answer for names mail.de doesn't allow, so a made-up name that contains the username
    # must be free before a "not available" counts as an account. An IP that asked too often
    # gets "Die Verfügbarkeitsprüfung ist für Ihre IP vorübergehend gesperrt", also "not available"
    email = f"{local}@mail.de"

    async def available(address: str) -> bool:
        r = await http.request("GET", "https://signup.mail.de/de/availability/"
                               + base64.b64encode(address.encode()).decode(),
                               headers={"X-Requested-With": "XMLHttpRequest",
                                        "Referer": "https://signup.mail.de/de/?Product=FreeMailZero"})
        d = _json(r, "mail.de")
        if r.status_code != 200 or not isinstance(d, dict) or "available" not in d:
            raise _unexpected(r, "mail.de")
        if str(d["available"]).lower() == "true":
            return True
        display = re.sub(r"<[^<>]+>|\s+", " ", str(d.get("display") or "")).strip()
        if "gesperrt" in display.lower():
            raise CheckError("mail.de blocks the check from this IP for now - try again later")
        if not re.search(r"vergeben|bereits|nicht (mehr )?verfügbar", display, re.I):
            raise CheckError(f"mail.de: {display[:80] or 'unexpected answer'}")
        return False

    if not await available(f"zzqx{local}xqzz@mail.de"):
        return [MailboxResult("mail.de", email, SKIPPED, "mail.de doesn't allow this name")]
    return [_missing("mail.de", email) if await available(email) else _found("mail.de", email)]


RAMBLER_RETRY_PAUSE = 2.0
RAMBLER_DOMAINS = ["rambler.ru", "lenta.ru", "autorambler.ru", "myrambler.ru", "ro.ru", "rambler.ua"]


async def check_rambler(local: str, http: BrowserClient) -> list[MailboxResult]:
    async def one(email: str) -> bool:
        realm = email.split("@", 1)[1]
        for attempt in range(2):
            r = await http.request("POST", "https://id.rambler.ru/jsonrpc",
                                   json={"method": "Rambler::Id::login_available",
                                         "params": [{"username": local, "realm": realm}], "rpc": "2.0"},
                                   headers={"Origin": "https://id.rambler.ru", "X-Client-Request-Id": _rand(20)})
            d = _json(r, "Rambler")
            result = d.get("result") if isinstance(d, dict) else None
            if r.status_code != 200 or not isinstance(result, dict):
                raise _unexpected(r, "Rambler")
            if (result.get("profile") or {}).get("status") == "exist":
                return True
            # A free name comes back as an error: {"errno": -2000, "strerror": "user not exist"}
            error = result.get("error") or {}
            text = str(error.get("strerror") or "")
            if error.get("errno") == -2000 or "not exist" in text.lower():
                return False
            # "Rate limit exceed, at least `LoginAvailCheck` is overflowed": once more after a pause
            if "overflowed" not in text:
                raise CheckError(f"Unexpected answer from Rambler ({str(text or result)[:80]})")
            if not attempt:
                await asyncio.sleep(RAMBLER_RETRY_PAUSE)
        raise CheckError("Rate limited by Rambler - try again later")
    # Rambler throttles bursts ("LoginAvailCheck is overflowed"): space the six realms out
    return await _each_domain("Rambler", local, RAMBLER_DOMAINS, one, gap=BURST_GAP)


_INPUT_TAG = re.compile(r"<input\b[^>]*>")
_INPUT_ATTR = re.compile(r'\b(name|value)="([^"]*)"')


def _signup_tokens(html: str) -> dict[str, str]:
    tokens = {}
    for tag in _INPUT_TAG.finditer(html):
        attrs = dict(_INPUT_ATTR.findall(tag.group(0)))
        if attrs.get("name") in ("crumb", "acrumb", "sessionIndex") and "value" in attrs:
            tokens[attrs["name"]] = attrs["value"]
    return tokens


async def _oath_signup(local: str, provider: str, host: str, domain: str) -> list[MailboxResult]:
    """Yahoo and AOL share one signup: fresh tokens from the signup page, then "is this ID free?"."""
    email = f"{local}@{domain}"
    signup = f"https://{host}/account/create"
    async with BrowserClient(timeout=REQUEST_TIMEOUT, sticky=True) as sticky:
        page = await sticky.request("GET", signup)
        tokens = _signup_tokens(page.text)
        if page.status_code != 200 or len(tokens) < 3:
            raise _unexpected(page, provider)
        r = await sticky.request(
            "POST", f"https://{host}/account/create/validate?validateField=userId",
            data={**tokens, "specId": "yidregsimplified", "context": "REGISTRATION", "attrSetIndex": "0",
                  "tos0": "oath_freereg|us|en-US", "lastName": "r", "yidDomain": domain, "userId": local},
            headers={"Origin": f"https://{host}", "Referer": signup, "X-Requested-With": "XMLHttpRequest"})
    d = _json(r, provider)
    fields = d.get("fields") if isinstance(d, dict) else None
    if r.status_code != 200 or not isinstance(fields, dict):
        raise _unexpected(r, provider)
    error = ((fields.get("userId") or {}).get("error") or {}).get("id")
    if error in ("IDENTIFIER_EXISTS", "IDENTIFIER_NOT_AVAILABLE"):
        return [_found(provider, email)]
    if not error:
        return [_missing(provider, email)]
    # RESERVED_WORD_PRESENT, LENGTH_TOO_SHORT...: the name can't exist there, for other reasons
    return [MailboxResult(provider, email, SKIPPED, f"Not a valid {provider} ID ({error.replace('_', ' ').lower()})")]


async def check_yahoo(local: str, http: BrowserClient) -> list[MailboxResult]:
    return await _oath_signup(local, "Yahoo", "login.yahoo.com", "yahoo.com")


async def check_aol(local: str, http: BrowserClient) -> list[MailboxResult]:
    return await _oath_signup(local, "AOL", "login.aol.com", "aol.com")


async def check_zoho(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@zohomail.com"
    r = await http.request("POST", "https://accounts.zoho.com/accounts/validate/register.ac",
                           data={"username": local, "servicename": "VirtualOffice", "serviceurl": "/"},
                           headers={"Origin": "https://www.zoho.com", "Referer": "https://www.zoho.com/"})
    d = _json(r, "Zoho")
    if r.status_code != 200 or not isinstance(d, dict):
        raise _unexpected(r, "Zoho")
    error = str((d.get("error") or {}).get("username", "")) if isinstance(d.get("error"), dict) else ""
    if "taken" in error.lower() or "already registered" in error.lower():
        return [_found("Zoho", email)]
    if not error:
        return [_missing("Zoho", email)]
    return [MailboxResult("Zoho", email, SKIPPED, f"Zoho: {error[:80]}")]


async def check_ukrnet(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@ukr.net"
    # Often unreachable from outside Ukraine: give up sooner than the other checks
    async with BrowserClient(timeout=8, connect_timeout=5, sticky=True) as sticky:
        try:
            page = await sticky.request("GET", "https://accounts.ukr.net/registration")
        except RequestTimeout:
            raise CheckError("accounts.ukr.net doesn't answer from this network "
                             "(it blocks many VPN and foreign addresses)") from None
        if page.status_code != 200:
            raise _unexpected(page, "Ukr.net")
        r = await sticky.request("POST", "https://accounts.ukr.net/api/v1/registration/reserve_login",
                                 json={"login": local})
    d = _json(r, "Ukr.net")
    if r.status_code != 200 or not isinstance(d, dict) or "available" not in d:
        raise _unexpected(r, "Ukr.net")
    return [_missing("Ukr.net", email) if d["available"] else _found("Ukr.net", email)]


async def check_posteo(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@posteo.net"
    r = await http.request("GET", f"https://posteo.de/users/new/check_username?user%5Busername%5D={quote(local)}",
                           headers={"Referer": "https://posteo.de/en/signup", "X-Requested-With": "XMLHttpRequest"})
    answer = r.text.strip().lower()
    if r.status_code == 200 and answer == "false":
        return [_found("Posteo", email, details={"note": "also reachable at ~50 Posteo alias domains"})]
    if r.status_code == 200 and answer == "true":
        return [_missing("Posteo", email)]
    raise _unexpected(r, "Posteo")


async def check_runbox(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The signup page's own "is this username available?" (one username for every Runbox domain)
    email = f"{local}@runbox.com"
    r = await http.request("GET", "https://runbox.com/rest/v1/signup/username_available"
                           f"?username={quote(local)}&domainType=runbox&runboxDomain=runbox.com&userDomain=",
                           headers={"Referer": "https://runbox.com/app/signup?runbox7=1"})
    d = _json(r, "Runbox")
    result = d.get("result") if isinstance(d, dict) else None
    if r.status_code != 200 or not isinstance(result, dict) or "available" not in result:
        raise _unexpected(r, "Runbox")
    if result["available"]:
        return [_missing("Runbox", email)]
    if result.get("reason") in (None, "username_taken"):
        return [_found("Runbox", email, details={"note": "also reachable at the other Runbox domains"})]
    return [MailboxResult("Runbox", email, SKIPPED, f"Runbox: {str(result['reason']).replace('_', ' ')}")]


async def check_startmail(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@startmail.com"
    r = await http.request("GET", f"https://mail.startmail.com/api/AvailableAddresses/{quote(local)}%40startmail.com",
                           headers={"X-Requested-With": "1.94.0"})
    # Taken: 404 with an XML error; free: 200 with an empty JSON answer. Anything else (a bot
    # check page, a new site) can't be read
    kind = r.headers.get("content-type", "")
    if r.status_code == 404 and "xml" in kind and "<error>" in r.text:
        return [_found("StartMail", email)]
    if r.status_code == 200 and "json" in kind and r.text.strip() in ("", "{}", "[]", "null"):
        return [_missing("StartMail", email)]
    raise _unexpected(r, "StartMail")


async def _check_address_availability(local: str, http: BrowserClient, provider: str, site: str,
                                      referer: str, domains: list[str]) -> list[MailboxResult]:
    """Eclipso and Firemail (same software): <available>0</available> means taken - but also
    "contains a word we don't allow" (admin, mail, test...). A made-up name that contains
    the username tells them apart: if it is "taken" too, no answer can be trusted."""
    async def available(address: str) -> bool:
        r = await http.request("GET", f"https://{site}/index.php?action=checkAddressAvailability&address={quote(address)}",
                               headers={"Referer": referer, "X-Requested-With": "XMLHttpRequest"})
        if r.status_code == 200 and ">0<" in r.text:
            return False
        if r.status_code == 200 and ">1<" in r.text:
            return True
        raise _unexpected(r, provider)
    if not await available(f"zzqx{local}xqzz@{domains[0]}"):
        return [MailboxResult(provider, f"{local}@{d}", SKIPPED, f"{provider} doesn't allow this name")
                for d in domains]

    async def taken(email: str) -> bool:
        return not await available(email)
    return await _each_domain(provider, local, domains, taken)


async def check_eclipso(local: str, http: BrowserClient) -> list[MailboxResult]:
    return await _check_address_availability(local, http, "Eclipso", "www.eclipso.eu",
                                             "https://www.eclipso.eu/signup/tariff-5",
                                             ["eclipso.eu", "eclipso.de", "eclipso.email"])


async def check_firemail(local: str, http: BrowserClient) -> list[MailboxResult]:
    return await _check_address_availability(local, http, "Firemail", "firemail.de",
                                             "https://firemail.de/E-Mail-Adresse-anmelden",
                                             ["firemail.de", "firemail.at", "firemail.eu"])


async def check_emailn(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The same software as Eclipso and Firemail, under /webmail
    return await _check_address_availability(local, http, "emailn", "www.emailn.de/webmail",
                                             "https://www.emailn.de/", ["emailn.de"])


IUA_DOMAINS = ["i.ua", "ua.fm", "email.ua"]
_IUA_ANSWER = re.compile(r"'free':\s*(true|false),\s*'error':\s*(true|false)")


async def check_iua(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The signup page's own check: { 'login': 'someuser@i.ua','free': false,'error': false }
    async def one(email: str) -> bool:
        r = await http.request("POST", "https://passport.i.ua/js/free.js?15908746259240-xml",
                               content=f"login={email}".encode(), headers={"Content-Type": "application/octet-stream",
                                                                          "Referer": "https://passport.i.ua/registration/"})
        match = _IUA_ANSWER.search(r.text) if r.status_code == 200 else None
        if not match:
            raise _unexpected(r, "I.UA")
        if match.group(2) == "true":  # 'free': false,'error': true for every name after a few checks
            raise CheckError("I.UA refused the check (too many from this address) - try again later")
        return match.group(1) == "false"
    return await _each_domain("I.UA", local, IUA_DOMAINS, one, gap=BURST_GAP)


HUSHMAIL_DOMAINS = ["hushmail.com", "hush.com", "therapyemail.com", "counselingmail.com"]


async def check_hushmail(local: str, http: BrowserClient) -> list[MailboxResult]:
    # The signup form's validation, sent with a throwaway password: a taken name gets
    # "'someuser' is not available" under hush_username, a free one no message there
    password = _rand(10) + "A7!"

    async def one(email: str) -> bool:
        name, domain = email.split("@", 1)
        r = await http.request("POST", "https://secure.hushmail.com/signup/create?format=json",
                               data={"hush_username": name, "hush_domain": domain, "hush_pass1": password,
                                     "hush_pass2": password, "isValidAjax": "newaccountform"},
                               headers={"X-Requested-With": "XMLHttpRequest",
                                        "X-Hush-Ajax-Start-Time": str(int(time.time())),
                                        "Referer": "https://secure.hushmail.com/signup/"})
        d = _json(r, "Hushmail")
        form = d.get("formValidation") if isinstance(d, dict) else None
        if r.status_code != 200 or not isinstance(form, dict):
            raise _unexpected(r, "Hushmail")
        message = re.sub(r"<[^<>]+>|\s+", " ", str(form.get("hush_username") or "")).strip()
        if not message:
            return False
        if "is not available" in message:
            return True
        raise CheckError(f"Hushmail: {message[:80]}")
    return await _each_domain("Hushmail", local, HUSHMAIL_DOMAINS, one, gap=BURST_GAP)


async def check_xmail(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@xmail.net"
    r = await http.request("POST", "https://xmail.net/app/signup/checkusername",
                           data={"username": local, "firstname": "", "lastname": ""},
                           headers={"Referer": "https://xmail.net/app/signup", "X-Requested-With": "XMLHttpRequest"})
    d = _json(r, "Xmail")
    if r.status_code != 200 or not isinstance(d, dict) or not isinstance(d.get("available"), bool):
        raise _unexpected(r, "Xmail")
    return [_missing("Xmail", email) if d["available"] else _found("Xmail", email)]


async def check_vivaldi(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@vivaldi.net"
    r = await http.request("POST", "https://login.vivaldi.net/profile/validateField",
                           data={"field": "username", "value": local},
                           headers={"Origin": "https://login.vivaldi.net",
                                    "Referer": "https://login.vivaldi.net/profile/id/signup"})
    d = _json(r, "Vivaldi")
    if not isinstance(d, dict):
        raise _unexpected(r, "Vivaldi")
    error = str(d.get("error") or "")
    if "user exists" in error.lower():
        return [_found("Vivaldi", email)]
    if not error and r.status_code == 200:
        return [_missing("Vivaldi", email)]
    if error:
        return [MailboxResult("Vivaldi", email, SKIPPED, f"Vivaldi: {error[:80]}")]
    raise _unexpected(r, "Vivaldi")


async def check_mailum(local: str, http: BrowserClient) -> list[MailboxResult]:
    async def one(email: str) -> bool:
        name, domain = email.split("@", 1)
        r = await http.request("POST", "https://mailum.com/api/checkEmailExist4RegistrationV3",
                               content=f"email={quote(name)}&domain=%40{domain}",
                               headers={"Referer": "https://mailum.com/mailbox/",
                                        "Content-Type": "application/x-www-form-urlencoded"})
        answer = r.text.strip().lower()
        if r.status_code == 200 and answer in ("true", "false"):
            return answer == "false"  # "false": the address can't be registered - it exists
        raise _unexpected(r, "Mailum")
    return await _each_domain("Mailum", local, ["mailum.com", "cyberfear.com"], one)


async def check_duck(local: str, http: BrowserClient) -> list[MailboxResult]:
    email = f"{local}@duck.com"
    body, content_type = _multipart({"code": "01337", "user": local, "email": "mail@example.com"})
    r = await http.request("POST", "https://quack.duckduckgo.com/api/auth/signup", content=body,
                           headers={"Content-Type": content_type, "Origin": "https://duckduckgo.com",
                                    "Referer": "https://duckduckgo.com/"})
    if "unavailable_username" in r.text:
        return [_found("DuckDuckGo", email)]
    d = _json(r, "DuckDuckGo")
    # Any other refusal (the made-up invite code, the address) means the name itself was fine
    if isinstance(d, dict) and d.get("error") and d.get("error") != "unavailable_username":
        return [_missing("DuckDuckGo", email)]
    raise _unexpected(r, "DuckDuckGo")


ICLOUD_DOMAINS = ["icloud.com", "me.com", "mac.com"]


async def check_icloud(local: str, http: BrowserClient) -> list[MailboxResult]:
    # Apple has no check that doesn't involve its recovery flow: only Gravatar can tell (below),
    # also for the older me.com and mac.com addresses
    return [MailboxResult("iCloud", f"{local}@{domain}", SKIPPED, "Apple has no silent check",
                          details={"gravatar_only": True}) for domain in ICLOUD_DOMAINS]


_GENERIC = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
PROVIDERS: list[Provider] = [
    Provider("gmail", "Gmail", ["gmail.com"], check_gmail,
             re.compile(r"[a-z0-9][a-z0-9.]{4,28}[a-z0-9]"),
             note="Google People API with your GHunt session, once you allow it"),
    Provider("microsoft", "Microsoft", MS_DOMAINS, check_microsoft, re.compile(r"[a-z][a-z0-9._-]{0,63}")),
    Provider("yahoo", "Yahoo", ["yahoo.com"], check_yahoo, re.compile(r"[a-z][a-z0-9._]{3,31}")),
    Provider("aol", "AOL", ["aol.com"], check_aol, re.compile(r"[a-z][a-z0-9._]{3,31}")),
    Provider("proton", "Proton", ["proton.me", *PROTON_ALIASES], check_proton, re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")),
    Provider("zoho", "Zoho", ["zohomail.com"], check_zoho, _GENERIC),
    Provider("icloud", "iCloud", ICLOUD_DOMAINS, check_icloud, _GENERIC),
    Provider("mailru", "Mail.ru", MAILRU_DOMAINS, check_mailru, _GENERIC),
    Provider("yandex", "Yandex", ["yandex.ru", *YANDEX_ALIASES], check_yandex,
             re.compile(r"[a-z][a-z0-9.-]{0,29}"), note="Yandex Music's public user lookup"),
    Provider("rambler", "Rambler", RAMBLER_DOMAINS, check_rambler, _GENERIC),
    Provider("ukrnet", "Ukr.net", ["ukr.net"], check_ukrnet, _GENERIC),
    Provider("iua", "I.UA", IUA_DOMAINS, check_iua, _GENERIC),
    Provider("posteo", "Posteo", ["posteo.net"], check_posteo, _GENERIC),
    Provider("runbox", "Runbox", ["runbox.com"], check_runbox, _GENERIC),
    Provider("startmail", "StartMail", ["startmail.com"], check_startmail, _GENERIC),
    Provider("firemail", "Firemail", ["firemail.de", "firemail.at", "firemail.eu"], check_firemail, _GENERIC),
    Provider("eclipso", "Eclipso", ["eclipso.eu", "eclipso.de", "eclipso.email"], check_eclipso, _GENERIC),
    Provider("emailn", "emailn", ["emailn.de"], check_emailn, _GENERIC),
    Provider("mailde", "mail.de", ["mail.de"], check_mailde, re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")),
    # One- and two-letter names all come back "not available", taken or not
    Provider("hushmail", "Hushmail", HUSHMAIL_DOMAINS, check_hushmail, re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")),
    Provider("xmail", "Xmail", ["xmail.net"], check_xmail, _GENERIC),
    Provider("vivaldi", "Vivaldi", ["vivaldi.net"], check_vivaldi, _GENERIC),
    Provider("mailum", "Mailum", ["mailum.com", "cyberfear.com"], check_mailum, _GENERIC),
    Provider("duck", "DuckDuckGo", ["duck.com"], check_duck, _GENERIC),
]
PROVIDERS_BY_ID = {p.id: p for p in PROVIDERS}


# ---------------------------------------------------------------------------
# Gravatar: a profile proves the address exists, and adds a name and a picture
# ---------------------------------------------------------------------------

async def gravatar(email: str, http: BrowserClient) -> Optional[dict[str, Any]]:
    """A Gravatar for the address: only its owner can make one. Without an API key the
    profile API answers a few lookups and then HTTP 429 for a while, so the image server
    (which always answers) is asked first, and the API only for an address with a picture."""
    digest = hashlib.md5(email.strip().lower().encode()).hexdigest()
    key = get_setting("GRAVATAR_API_KEY")
    picture = f"https://gravatar.com/avatar/{digest}"
    if not key:
        try:
            r = await http.request("GET", f"{picture}?d=404&s=8")
        except RequestError:
            return None
        if r.status_code != 200:
            return None
    try:
        r = await http.request("GET", f"https://api.gravatar.com/v3/profiles/{digest}",
                               headers={"Authorization": f"Bearer {key}"} if key else None)
        p = json.loads(r.content) if r.status_code == 200 else None
    except (RequestError, ValueError):
        p = None
    if not isinstance(p, dict):
        return None if key else {"picture": picture}
    info = {"name": p.get("display_name"), "picture": p.get("avatar_url"), "gravatar": p.get("profile_url"),
            "location": p.get("location")}
    return {k: v for k, v in info.items() if v}


# ---------------------------------------------------------------------------
# Running the checks
# ---------------------------------------------------------------------------

async def _run_provider(provider: Provider, local: str, http: BrowserClient) -> list[MailboxResult]:
    if not provider.local_re.fullmatch(local):
        return [MailboxResult(provider.name, f"{local}@{provider.domains[0]}", SKIPPED,
                              f"Not a valid {provider.name} address")]
    try:
        results = await asyncio.wait_for(provider.check(local, http), PROVIDER_TIMEOUT)
    except Exception as e:  # noqa: BLE001 - one provider failing never stops the others
        return [MailboxResult(provider.name, f"{local}@{provider.domains[0]}", ERROR, _reason(e))]
    for result in results:
        lookup = result.status == FOUND or result.details.get("gravatar_only")
        profile = await gravatar(result.email, http) if lookup else None
        if profile:
            result.details.update(profile)
            if result.status == SKIPPED:  # iCloud: Gravatar is the only proof there is
                result.status, result.reason = FOUND, "Has a Gravatar profile"
        result.details.pop("gravatar_only", None)
    return results


def find_providers(names: list[str]) -> list[Provider]:
    """The providers named by id ("mailru") or by name as results show it ("Mail.ru")."""
    wanted = {str(n).strip().casefold() for n in names}
    return [p for p in PROVIDERS if p.id.casefold() in wanted or p.name.casefold() in wanted]


async def check_mailboxes(username: str, provider_ids: Optional[list[str]] = None) -> AsyncIterator[MailboxResult]:
    """Results as each provider answers (all providers at once). ``provider_ids``: only
    these (ids or names, e.g. the ones that couldn't be checked); None for all."""
    local = username.strip().lstrip("@").lower()
    providers = PROVIDERS if provider_ids is None else find_providers(provider_ids)
    limit = asyncio.Semaphore(MAX_PARALLEL)
    queue: asyncio.Queue = asyncio.Queue()
    async with BrowserClient(timeout=REQUEST_TIMEOUT, max_clients=MAX_PARALLEL * 2) as http:
        async def run(provider: Provider) -> None:
            async with limit:
                for result in await _run_provider(provider, local, http):
                    await queue.put(result)

        tasks = [asyncio.create_task(run(p)) for p in providers]
        done = asyncio.gather(*tasks)
        try:
            while not (done.done() and queue.empty()):
                try:
                    yield await asyncio.wait_for(queue.get(), 0.25)
                except asyncio.TimeoutError:
                    continue
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


# ---------------------------------------------------------------------------
# Command line: check names, and the self-test that spots broken providers
# ---------------------------------------------------------------------------

async def _print_checks(names: list[str]) -> dict[str, list[MailboxResult]]:
    out: dict[str, list[MailboxResult]] = {}
    for name in names:
        start = time.monotonic()
        out[name] = [r async for r in check_mailboxes(name)]
        print(f"\n{name} ({time.monotonic() - start:.1f}s)")
        for r in sorted(out[name], key=lambda r: (r.provider, r.email)):
            print(f"  {r.status:10} {r.email:34} {r.reason or ''} {r.details or ''}")
    return out


async def _selftest(known: list[str]) -> int:
    """A made-up name must be "not registered" everywhere it can be checked; the known
    names (taken almost everywhere, e.g. "john") must come back registered."""
    made_up = _rand(12)
    results = await _print_checks([made_up, *known])
    broken = sorted({r.provider for r in results[made_up] if r.status == FOUND})
    print("\nmade-up name reported as registered (broken check):", ", ".join(broken) or "none")
    for name in known:
        missing = sorted({r.provider for r in results[name] if r.status == NOT_FOUND})
        print(f'"{name}" reported as not registered (check those):', ", ".join(missing) or "none")
    return 1 if broken else 0


if __name__ == "__main__":
    import sys
    from utils.config import load_env
    load_env()
    command, *args = sys.argv[1:] or ["selftest"]
    if command == "check" and args:
        asyncio.run(_print_checks(args))
    elif command == "selftest":
        raise SystemExit(asyncio.run(_selftest(args)))
    else:
        print(__doc__)
