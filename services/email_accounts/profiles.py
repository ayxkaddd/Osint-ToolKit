"""Profiles asked for once a site said the address is registered (a check's ``enrich:``)."""
import asyncio
import base64
import hashlib
import html
import json
import random
import re
import string
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, unquote

from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient, RequestError
from utils.config import get_setting
from utils.errors import describe

from .base import (Answer, NOT_REGISTERED, REGISTERED, SELF_TESTING, STOCK_PICTURE, _as_date, _bearer,
    _contact_sync_lock, logger)

# Flickr's own API, with the key its pages use (it changes: read again when Flickr refuses it).
# findByEmail only finds accounts whose owner lets people find them by address, so it adds the
# profile to the Cognito check's answer and never decides it.
FLICKR_API = "https://api.flickr.com/services/rest?format=json&nojsoncallback=1"
FLICKR_KEY_PAGE = "https://www.flickr.com/photos/flickr/"
FLICKR_KEY_AGE = 3600
_flickr_key: dict[str, Any] = {"key": None, "at": 0.0}
FLICKR_LINKS = (("Website", "website"), ("Facebook", "facebook"), ("X (Twitter)", "twitter"),
                ("Instagram", "instagram"), ("Pinterest", "pinterest"), ("Tumblr", "tumblr"))


async def _flickr(http: BrowserClient, method: str, **params: str) -> dict:
    for attempt in range(2):
        key = _flickr_key["key"] if time.monotonic() - _flickr_key["at"] < FLICKR_KEY_AGE else None
        if not key:
            page = await http.get(FLICKR_KEY_PAGE)
            match = re.search(r"site_key[\"']?\s*[:=]\s*[\"']([0-9a-f]{32})", page.text)
            if not match:
                raise CheckError("Flickr's page has no API key")
            key = match.group(1)
            _flickr_key.update(key=key, at=time.monotonic())
        query = "".join(f"&{k}={quote(v, safe='@')}" for k, v in {"method": method, "api_key": key, **params}.items())
        response = await http.get(FLICKR_API + query)
        try:
            data = json.loads(response.content)
        except ValueError:
            raise _unexpected(response, "Flickr") from None
        if data.get("code") == 100 and not attempt:      # "Invalid API Key": a new one from the page
            _flickr_key["key"] = None
            continue
        return data
    raise CheckError("Flickr refused its own key")


def _flickr_text(value: Any) -> str:
    text = value.get("_content") if isinstance(value, dict) else value
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()


async def flickr_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    """The Flickr account found by its address: username, name, places, links and photos."""
    found = await _flickr(http, "flickr.people.findByEmail", find_email=email.strip())
    nsid = str((found.get("user") or {}).get("nsid") or "")
    if not nsid:
        return {}, None
    info, profile = await asyncio.gather(_flickr(http, "flickr.people.getInfo", user_id=nsid),
                                         _flickr(http, "flickr.profile.getProfile", user_id=nsid))
    person, p = info.get("person") or {}, profile.get("profile") or {}
    photos = person.get("photos") or {}
    server = str(person.get("iconserver") or "0")
    place = ", ".join(x for x in (_flickr_text(p.get("city")), _flickr_text(p.get("country"))) if x)
    details: dict[str, Any] = {
        "Username": _flickr_text(person.get("username")) or _flickr_text((found.get("user") or {}).get("username")),
        "Name": _flickr_text(person.get("realname")) or " ".join(
            x for x in (_flickr_text(p.get("first_name")), _flickr_text(p.get("last_name"))) if x),
        "Picture": f"https://farm{person.get('iconfarm')}.staticflickr.com/{server}/buddyicons/{nsid}.jpg"
                   if server != "0" else None,
        "Flickr ID": nsid, "Location": _flickr_text(person.get("location")) or place,
        "Hometown": _flickr_text(p.get("hometown")), "Occupation": _flickr_text(p.get("occupation")),
        "About": (_flickr_text(p.get("profile_description") or person.get("description")))[:300],
        "Joined": _as_date(int(p["join_date"])) if str(p.get("join_date") or "").isdigit() else None,
        "Photos": _flickr_text(photos.get("count")),
        "First upload": _as_date(int(_flickr_text(photos.get("firstdate")) or 0)),
        "Pro": "yes" if person.get("ispro") else None,
        **{label: _flickr_text(p.get(key)) for label, key in FLICKR_LINKS},
    }
    if details["Photos"] == "0":
        details["Photos"] = None
    url = _flickr_text(person.get("profileurl")) or f"https://www.flickr.com/people/{nsid}/"
    return details, url


# With the operator's Dropbox session (DROPBOX_COOKIES), the name behind a registered address.
# Dropbox names no address before something is shared with it: its share box only names the
# session's own contacts, and a contact added by hand isn't linked to its account. So the address
# is added quietly (``quiet``: no email) to an empty folder of the session's, the member list says
# whose account it is, and it is removed again at once. Tried on 2026-12-12 with an account of the
# operator's: no email, no notification, nothing in its Shared page. The account's id is kept
# (DROPBOX_CACHE), so an address is shared with once; users/get_account reads it after that.
DROPBOX_API = "https://www.dropbox.com/2/"
DROPBOX_FOLDER = "/Shared files"
DROPBOX_CACHE = Path("assets/dropbox-accounts.json")        # address hash -> account id
# Dropbox ends a session that is used from another browser or system than the one it was made in
# (a Mac or Chrome User-Agent on a Linux Firefox session: signed out at the first request), so every
# request carries the operator's own User-Agent (DROPBOX_USER_AGENT) and that browser's fingerprint
DROPBOX_BUDGET = 12.0               # seconds; the check's "registered" must not time out waiting for it
_dropbox_folder: dict[str, Any] = {}                        # uid -> (folder id, shared folder id)
_dropbox_removals: set[asyncio.Task] = set()


def dropbox_session() -> Optional[dict[str, Any]]:
    """DROPBOX_COOKIES as request headers: a browser extension's cookie export (JSON) or a Cookie
    header as copied. The account's id (X-Dropbox-Uid) is in its ``jar`` cookie."""
    raw = (get_setting("DROPBOX_COOKIES") or "").strip()
    try:
        items = json.loads(raw) if raw.startswith("[") else None
    except ValueError:
        items = None
    if isinstance(items, list):
        cookies = {str(c["name"]): str(c["value"]) for c in items
                   if isinstance(c, dict) and c.get("name") and c.get("value")}
    else:
        pairs = (part.strip().partition("=") for part in re.sub(r"^cookie:\s*", "", raw, flags=re.I).split(";"))
        cookies = {name: value for name, _, value in pairs if name and value}
    uid = None
    for name in ("jar", "bjar"):
        try:
            value = unquote(cookies.get(name, ""))
            uid = json.loads(base64.b64decode(value + "=" * (-len(value) % 4)))[0]["uid"]
            break
        except (ValueError, IndexError, KeyError, TypeError):
            continue
    csrf = cookies.get("t") or cookies.get("__Host-js_csrf")
    if not (uid and csrf):
        return None
    agent = re.sub(r"^user-agent:\s*", "", (get_setting("DROPBOX_USER_AGENT") or "").strip(), flags=re.I).strip("\"'")
    if not agent.startswith("Mozilla/"):
        raise CheckError("Add your browser's user agent to DROPBOX_USER_AGENT in Settings: without it "
                         "Dropbox signs the session out")
    return {"uid": str(uid), "browser": "chrome" if "Chrome/" in agent and "Firefox/" not in agent else "firefox147",
            "headers": {
                "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()), "X-CSRF-Token": csrf,
                "X-Dropbox-Uid": str(uid), "User-Agent": agent, "Origin": "https://www.dropbox.com",
                "Referer": "https://www.dropbox.com/home"}}


def _dropbox_client(session: dict[str, Any]) -> BrowserClient:
    return BrowserClient(timeout=10, direct=True, impersonate=session["browser"])


async def _dbx(http: BrowserClient, session: dict[str, Any], route: str, body: Any) -> tuple[int, Any]:
    """One call to Dropbox's API as its website makes it: (status, answer). 409 is the route's own
    error (``error``/``error_summary``), left to the caller."""
    response = await http.request("POST", DROPBOX_API + route, json=body, headers=session["headers"])
    if response.status_code == 401:
        raise CheckError("Your Dropbox session has expired: sign in at dropbox.com again and copy its "
                         "cookies into DROPBOX_COOKIES in Settings")
    if response.status_code not in (200, 409):
        raise _unexpected(response, "Dropbox")
    try:
        return response.status_code, json.loads(response.content or b"null")
    except ValueError:
        raise _unexpected(response, "Dropbox") from None


async def _dropbox_wait(http: BrowserClient, session: dict[str, Any], route: str, data: Any) -> Any:
    """An answer that may be a job (``async_job_id``), followed until it's done."""
    job = data.get("async_job_id") if isinstance(data, dict) else None
    for _ in range(12):
        if not job or not (isinstance(data, dict) and data.get(".tag") in ("async_job_id", "in_progress")):
            return data
        await asyncio.sleep(0.5)
        _, data = await _dbx(http, session, route, {"async_job_id": job})
    return data


async def _dropbox_remove(session: dict[str, Any], shared_id: str, member: dict[str, Any]) -> None:
    """Take an address (or account) out of the lookup folder again; never raises."""
    try:
        async with _dropbox_client(session) as http:
            status, data = await _dbx(http, session, "sharing/remove_folder_member",
                                      {"shared_folder_id": shared_id, "member": member, "leave_a_copy": False})
            if status == 200:
                await _dropbox_wait(http, session, "sharing/check_remove_member_job_status", data)
    except Exception as e:  # noqa: BLE001 - logged: someone left in the folder is removed at the next start
        logger.warning("Dropbox: couldn't remove a lookup from the folder (%s)", describe(e))


async def _dropbox_setup(http: BrowserClient, session: dict[str, Any]) -> tuple[str, str]:
    """The empty shared folder lookups use, made once. Anyone a lookup left in it (the app stopped
    before it removed them) is removed first."""
    if session["uid"] in _dropbox_folder:
        return _dropbox_folder[session["uid"]]
    await _dbx(http, session, "files/create_folder_v2", {"path": DROPBOX_FOLDER, "autorename": False})
    _, listed = await _dbx(http, session, "files/list_folder", {"path": DROPBOX_FOLDER, "limit": 1})
    if not isinstance(listed, dict) or listed.get("entries"):
        raise CheckError(f"The folder \"{DROPBOX_FOLDER.strip('/')}\" in your Dropbox has files in it: lookups share "
                         "it for a moment, so it must stay empty")
    status, shared = await _dbx(http, session, "sharing/share_folder", {"path": DROPBOX_FOLDER})
    if status == 409:                                  # shared already: the error carries its metadata
        shared = ((shared or {}).get("error") or {}).get("bad_path") or {}
    else:
        shared = await _dropbox_wait(http, session, "sharing/check_share_job_status", shared)
    folder_id, shared_id = shared.get("folder_id"), shared.get("shared_folder_id")
    if not (folder_id and shared_id):
        raise CheckError("Dropbox didn't share the lookup folder")
    _, members = await _dbx(http, session, "sharing/list_folder_members", {"shared_folder_id": shared_id})
    for user in (members or {}).get("users") or []:
        account = (user.get("user") or {}).get("account_id")
        if account and (user.get("access_type") or {}).get(".tag") != "owner":
            await _dropbox_remove(session, shared_id, {".tag": "dropbox_id", "dropbox_id": account})
    for invitee in (members or {}).get("invitees") or []:
        if (invitee.get("invitee") or {}).get("email"):
            await _dropbox_remove(session, shared_id, {".tag": "email", "email": invitee["invitee"]["email"]})
    _dropbox_folder[session["uid"]] = (folder_id, shared_id)
    return folder_id, shared_id


async def _dropbox_find(http: BrowserClient, session: dict[str, Any], email: str) -> Optional[str]:
    """The account id behind an address: added to the lookup folder without an email, read from
    its members, removed again (also when this is cut off)."""
    folder_id, shared_id = await _dropbox_setup(http, session)
    # an account's own address only: one that is only someone's recovery address would be invited by email
    _, checked = await _dbx(http, session, "sharing/targets/validate", {
        "content_type": "folder", "content_id": folder_id, "access_level": "viewer",
        "members": [{".tag": "email", "email": email}]})
    result = (((checked or {}).get("results") or [{}])[0] or {}).get("result") or {}
    if result.get(".tag") != "allowed" or (result.get("allowed") or {}).get(".tag") == "not_dropbox_user":
        return None
    member = {".tag": "email", "email": email}
    try:
        status, _ = await _dbx(http, session, "sharing/add_folder_member", {
            "shared_folder_id": shared_id, "quiet": True,
            "members": [{"member": member, "access_level": {".tag": "viewer"}}]})
        if status != 200:
            return None
        _, members = await _dbx(http, session, "sharing/list_folder_members", {"shared_folder_id": shared_id})
    finally:
        removal = asyncio.ensure_future(_dropbox_remove(session, shared_id, member))
        _dropbox_removals.add(removal)
        removal.add_done_callback(_dropbox_removals.discard)
        await asyncio.shield(removal)
    for entry in [*((members or {}).get("users") or []), *((members or {}).get("invitees") or [])]:
        user = entry.get("user") or {}
        if str(user.get("email") or "").lower() == email.lower() or \
                str((entry.get("invitee") or {}).get("email") or "").lower() == email.lower():
            return user.get("account_id")
    return None


def _dropbox_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _dropbox_cache(key: str, account: Optional[str] = None, drop: bool = False) -> Optional[str]:
    try:
        data = json.loads(DROPBOX_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if account is None and not drop:
        return data.get(key)
    if drop:
        data.pop(key, None)
    else:
        data[key] = account
    try:
        DROPBOX_CACHE.parent.mkdir(parents=True, exist_ok=True)
        DROPBOX_CACHE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return account


async def _dropbox_lookup(email: str) -> tuple[dict[str, Any], Optional[str]]:
    session = dropbox_session()
    if not session:
        return {}, None
    email = email.strip()
    async with _dropbox_client(session) as http:
        key = _dropbox_key(email)
        account = _dropbox_cache(key)
        if not account:
            account = await _dropbox_find(http, session, email)
            if not account:
                return {}, None
            _dropbox_cache(key, account)
        status, data = await _dbx(http, session, "users/get_account", {"account_id": account})
        if status != 200 or not isinstance(data, dict):
            _dropbox_cache(key, drop=True)      # the account is gone: look the address up again next time
            return {}, None
    name = data.get("name") or {}
    other = str(data.get("email") or "")
    return {"Name": name.get("display_name"), "Picture": data.get("profile_photo_url"),
            "Dropbox ID": account, "Address verified": "yes" if data.get("email_verified") else "no",
            "Account's address": other if other.lower() != email.lower() else None,
            "Disabled": "yes" if data.get("disabled") else None}, None


async def dropbox_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    """The name on the Dropbox account behind an address, with the operator's session (never
    through the proxy pool, never in a self-test). Its trouble is said in the answer."""
    if SELF_TESTING.get():
        return {}, None
    try:
        return await asyncio.wait_for(_dropbox_lookup(email), DROPBOX_BUDGET)
    except asyncio.TimeoutError:
        return {"Name not read": "Dropbox took too long"}, None
    except (CheckError, RequestError) as e:
        return {"Name not read": str(e)}, None


# FitOn's "find friends from your contacts": upload the address (md5, as the app hashes it) and an
# account that allows being found by contacts comes back as a direct match with its public profile.
# With the operator's FitOn session (FITON_TOKEN), never through the proxy pool, never in a self-test;
# it uploads the address as a contact of that account, so FitOn may suggest it to the owner - keep the
# session a throwaway. The endpoint validates no signature, only the bearer token.
FITON_CONTACTS = "https://api.fitonapp.com/api/v2/user/contact/web"
FITON_GENDERS = {1: "male", 2: "female"}


async def fiton_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    if SELF_TESTING.get():
        return {}, None
    if not _bearer(get_setting("FITON_TOKEN")):
        return {}, None
    try:
        async with BrowserClient(timeout=15, direct=True) as own:
            return await fiton_contact_profile(email, own), None
    except CheckError as e:
        return {"Profile not read": str(e)}, None


async def fiton_contact_profile(identifier: str, http: BrowserClient, *, phone: bool = False) -> dict[str, Any]:
    """The same contact lookup for email and phone; FitOn hashes international phone digits without +."""
    async with _contact_sync_lock("fiton"):
        return await _fiton_contact_profile(identifier, http, phone=phone)


async def _fiton_contact_profile(identifier: str, http: BrowserClient, *, phone: bool) -> dict[str, Any]:
    if SELF_TESTING.get():
        return {}
    token = _bearer(get_setting("FITON_TOKEN"))
    if not token:
        return {}
    value = identifier.strip().lstrip("+") if phone else identifier.strip()
    digest = hashlib.md5(value.encode()).hexdigest()      # noqa: S324 - FitOn hashes contacts with md5
    body = {"addressbook": [{"id": "1", "hashes": [digest]}]}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "platform": "web", "app_version": "7.5.2"}
    response = await http.request("POST", FITON_CONTACTS, json=body, headers=headers)
    if response.status_code in (401, 403):
        raise CheckError("Your FitOn session has expired: sign in at app.fitonapp.com "
                         "again and update FITON_TOKEN in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "FitOn")
    try:
        rows = json.loads(response.content)["data"]["addressbook"]
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "FitOn") from None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _unexpected(response, "FitOn")
    match = next((row for row in rows if str(row.get("id")) == "1"), None)
    if match is None:
        if rows:
            raise _unexpected(response, "FitOn")
        return {}
    fiton = match.get("fiton")
    if fiton is None:
        return {}
    if not isinstance(fiton, dict) or not fiton.get("id"):
        raise _unexpected(response, "FitOn")
    details = {"Username": fiton.get("userName"), "Picture": fiton.get("avatar"),
               "City": fiton.get("city"), "Birthday": _as_date(fiton.get("birthday")),
               "Gender": FITON_GENDERS.get(fiton.get("gender")), "FitOn ID": fiton.get("id")}
    if isinstance(details["Picture"], str) and STOCK_PICTURE.search(details["Picture"]):
        details["Picture"] = None
    return details


# Argus (Azumio's fitness apps). The /v1/utils emailExists check (in the YAML) is a clean
# anonymous yes/no; the name lives behind the signed-in friend search, so this enricher runs
# that with a throwaway session the toolkit makes once and reuses (as the Duolingo one does).
ARGUS_BASE = "https://api.argusfitness.com"
ARGUS_UA = "Argus/5.36 (Android)"
ARGUS_CLIENT = "com.azumio.android.argus"
ARGUS_AUTO = Path("assets/argus-auto.json")                 # a session the toolkit made for itself
ARGUS_GENDERS = {"male": "Male", "female": "Female"}


def _argus_headers(token: Optional[str] = None) -> dict[str, str]:
    headers = {"User-Agent": ARGUS_UA, "X-Client-ID": ARGUS_CLIENT}
    if token:
        headers["Authorization"] = f"OAuth {token}"
    return headers


async def _argus_provision(http: BrowserClient) -> str:
    """Create a throwaway Azumio account the toolkit owns and return its token. The sign-up answers
    with a usable token at once (no email to verify), so the address is a reserved example.com one
    that reaches nobody. Automating account creation is against Azumio's terms; this exists only
    because the operator asked for the name on their own single-user tool (as the Duolingo one does)."""
    name = "u" + "".join(random.choices(string.ascii_lowercase + string.digits, k=11))
    created = await http.request("POST", f"{ARGUS_BASE}/v2/token", headers=_argus_headers(),
                                 data={"grant_type": "password", "email": f"{name}@example.com",
                                       "password": "Ar" + "".join(random.choices(string.ascii_letters + string.digits, k=14)),
                                       "createAccount": "true"})
    try:
        token = json.loads(created.content).get("access_token")
    except ValueError:
        token = None
    if created.status_code >= 400 or not token:
        raise CheckError("Couldn't create an Azumio session (sign-up refused)")
    try:
        ARGUS_AUTO.parent.mkdir(parents=True, exist_ok=True)
        ARGUS_AUTO.write_text(json.dumps(str(token)), encoding="utf-8")
    except OSError:
        pass
    return str(token)


def _argus_saved() -> Optional[str]:
    try:
        token = json.loads(ARGUS_AUTO.read_text(encoding="utf-8"))
        return token if isinstance(token, str) and token else None
    except (OSError, ValueError):
        return None


async def argus_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    if SELF_TESTING.get():
        return {}, None
    token = _argus_saved()
    search_url = f"{ARGUS_BASE}/v2/users?s=" + quote(email, safe="@")
    matches: list[Any] = []
    for _ in range(2):
        if not token:
            token = await _argus_provision(http)
        found = await http.request("GET", search_url, headers=_argus_headers(token))
        if found.status_code == 401:       # the saved session expired: make a new one and retry
            token = None
            continue
        try:
            matches = (json.loads(found.content) or {}).get("data") or []
        except ValueError:
            matches = []
        break
    if not matches or not isinstance(matches[0], dict) or not matches[0].get("id"):
        return {}, None
    full = await http.request("GET", f"{ARGUS_BASE}/v2/users/{matches[0]['id']}",
                              headers=_argus_headers(token))
    try:
        user = json.loads(full.content) if full.status_code == 200 else {}
    except ValueError:
        user = {}
    name = (user.get("name") or user.get("first_name") or "").strip()
    details = {"Name": name or None, "Gender": ARGUS_GENDERS.get(str(user.get("gender") or "")),
               "Joined": _as_date(user.get("created")), "Picture": user.get("picture"),
               "Argus ID": user.get("id") or matches[0].get("id")}
    if isinstance(details["Picture"], str) and STOCK_PICTURE.search(details["Picture"]):
        details["Picture"] = None
    return details, None


# Computrabajo's candidate sign-in (secure.computrabajo.com) answers with the account's name and
# photo before the password page, with no session. But each country's site is a separate account
# database, so the check sweeps the country portals (most-used first, in batches, stopping at the
# first that knows the address); the page's returnUrl is bound to its portal, so each country needs
# its own page load, on its own client (cookies mustn't mix between portals).
COMPUTRABAJO_COUNTRIES = ("mx", "co", "pe", "cl", "ar", "ve", "ec", "gt", "bo",
                          "do", "cr", "pa", "uy", "py", "hn", "ni", "sv", "pr")


async def _computrabajo_country(email: str, cc: str) -> tuple[str, dict[str, Any]]:
    """('registered', profile) / ('not_registered', {}) / ('error', {}) for one country portal."""
    async with BrowserClient(timeout=15) as http:
        page = await http.request("GET", f"https://candidato.{cc}.computrabajo.com/acceso/")
        match = re.search(r'name="ReturnUrl" value="([^"]+)"', page.text)
        if not match:
            return "error", {}
        return_url = html.unescape(match.group(1))
        url = ("https://secure.computrabajo.com/Account/GetUserRegistered?email="
               + quote(email, safe="@") + "&returnUrl=" + quote(return_url, safe=""))
        answer = await http.request("GET", url, headers={"X-Requested-With": "XMLHttpRequest"})
    try:
        data = json.loads(answer.content)
        if isinstance(data, str):      # the body is a JSON-encoded string on some portals
            data = json.loads(data)
    except ValueError:
        return "error", {}
    if not isinstance(data, dict):
        return "error", {}
    name = data.get("Name")
    if isinstance(name, str) and name.strip():
        return "registered", data
    if "/Account/step1" in str(data.get("Url") or "") or "Name" in data:
        return "not_registered", {}       # the portal answered, address not known there
    return "error", {}


async def computrabajo(email: str, http: BrowserClient) -> Answer:
    saw_answer = False
    for start in range(0, len(COMPUTRABAJO_COUNTRIES), 6):
        batch = COMPUTRABAJO_COUNTRIES[start:start + 6]
        results = await asyncio.gather(*(_computrabajo_country(email, cc) for cc in batch),
                                       return_exceptions=True)
        for cc, result in zip(batch, results, strict=True):
            if isinstance(result, BaseException):
                continue
            status, data = result
            if status == "registered":
                picture = data.get("Photo") or None
                if isinstance(picture, str) and STOCK_PICTURE.search(picture):
                    picture = None
                details = {"Name": data.get("Name"), "Picture": picture,
                           "Country": cc.upper()}
                return Answer(REGISTERED, details={k: v for k, v in details.items() if v})
            if status == "not_registered":
                saw_answer = True
    if saw_answer:
        return Answer(NOT_REGISTERED)
    raise CheckError("Computrabajo didn't answer (all country sign-in pages failed)")


# Launchpad (Ubuntu's). The YAML check's getByEmail already says registered and names the account;
# this reads the public collections a Launchpad profile exposes (all open, no key, nothing sent).
LP_API = "https://api.launchpad.net/devel"


def _emails_in(text: str) -> list[str]:
    """Addresses in an SSH/GPG comment, found by splitting on spaces (no regex backtracking)."""
    out = []
    for word in text.replace(",", " ").split():
        local, _, domain = word.strip("<>").partition("@")
        if local and "." in domain and " " not in domain:
            out.append(word.strip("<>").lower())
    return out


async def _lp_entries(http: BrowserClient, url: str) -> list[dict[str, Any]]:
    try:
        answer = await http.request("GET", url, headers={"Accept": "application/json"})
    except Exception:          # noqa: BLE001 - any fetch failure means "no extra detail"
        return []
    if answer.status_code != 200:
        return []
    try:
        data = json.loads(answer.content)
    except ValueError:
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


async def launchpad_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    person_url = f"{LP_API}/people?ws.op=getByEmail&email=" + quote(email, safe="@")
    try:
        got = await http.request("GET", person_url, headers={"Accept": "application/json"})
        person = json.loads(got.content) if got.status_code == 200 else None
    except Exception:     # noqa: BLE001 - any fetch/parse failure leaves the base answer
        person = None
    if not isinstance(person, dict) or not person.get("name"):
        return {}, None
    name = person["name"]
    base = f"{LP_API}/~{quote(name, safe='')}"
    ssh, gpg, wiki, irc, langs, teams, repos = await asyncio.gather(
        _lp_entries(http, f"{base}/sshkeys"),
        _lp_entries(http, f"{base}/gpg_keys"),
        _lp_entries(http, f"{base}/wiki_names"),
        _lp_entries(http, f"{base}/irc_nicknames"),
        _lp_entries(http, f"{base}/languages"),
        _lp_entries(http, f"{base}/memberships_details"),
        _lp_entries(http, f"{LP_API}/+git?ws.op=getRepositories&target=" + quote(f"/~{name}", safe="")),
    )
    details: dict[str, Any] = {}
    if isinstance(person.get("description"), str) and person["description"].strip():
        details["Bio"] = person["description"].strip()
    langs_named = [e["english_name"] for e in langs if isinstance(e.get("english_name"), str)]
    if langs_named:
        details["Languages"] = langs_named
    comments = [e["comment"].strip() for e in ssh if isinstance(e.get("comment"), str) and e["comment"].strip()]
    ssh_lines = []
    for e in ssh:
        text = (e.get("keytext") or "").strip()
        label = e.get("keytype") or "SSH"
        if isinstance(e.get("comment"), str) and e["comment"].strip():
            label += " " + e["comment"].strip()
        if text:
            label += " \u2026" + text[-16:]
        ssh_lines.append(label)
    if ssh_lines:
        details["SSH keys"] = ssh_lines
    exposed = sorted({addr for c in comments for addr in _emails_in(c)})
    if exposed:
        details["Exposed emails"] = exposed
    gpg_fp = [e["fingerprint"] for e in gpg if isinstance(e.get("fingerprint"), str)]
    if gpg_fp:
        details["GPG fingerprints"] = gpg_fp
    wikis = [e["url"] for e in wiki if isinstance(e.get("url"), str)]
    if wikis:
        details["Wiki pages"] = wikis
    ircs = [f'{e["nickname"]} on {e.get("network") or "IRC"}'
            for e in irc if isinstance(e.get("nickname"), str)]
    if ircs:
        details["IRC nicknames"] = ircs
    team_names = []
    for e in teams:
        link = e.get("team_link") or ""
        if "/~" in link:
            team_names.append(link.rstrip("/").rsplit("/~", 1)[-1])
    if team_names:
        details["Teams"] = team_names[:25]
    repo_names = [e["unique_name"] for e in repos if isinstance(e.get("unique_name"), str)]
    if repo_names:
        details["Code repos"] = repo_names[:25]
    return details, None


ENRICHERS: dict[str, Callable[[str, BrowserClient], Awaitable[tuple[dict[str, Any], Optional[str]]]]] = {
    "flickr": flickr_profile,
    "dropbox": dropbox_profile,
    "fiton_profile": fiton_profile,
    "argus": argus_profile,
    "launchpad": launchpad_profile,
}
# what each adds, and what it needs (docs/email_modules.md)
ENRICH_DOCS = {
    "flickr": ("the profile, when its owner lets people find them by address: username, name, picture, "
               "Flickr ID, place, hometown, occupation, about, join date, photo count, first upload, Pro, "
               "links (website, Facebook, X, Instagram, Pinterest, Tumblr)", ""),
    "dropbox": ("name, picture and Dropbox ID", "`DROPBOX_COOKIES` + `DROPBOX_USER_AGENT` for the name"),
    "fiton_profile": ("username, picture, city, birthday, gender and FitOn ID", "`FITON_TOKEN` for the profile"),
    "argus": ("name, gender, join date, picture and Azumio ID (via a throwaway session the toolkit makes)", ""),
    "launchpad": ("bio, languages, SSH keys (with comments), GPG fingerprints, wiki pages, IRC nicknames, "
                  "teams and Git repositories the profile exposes publicly", ""),
}
