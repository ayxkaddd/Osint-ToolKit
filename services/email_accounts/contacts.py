"""Duolingo by email or phone, through contact matching with the operator's session."""
import asyncio
import base64
import hashlib
import json
import random
import re
import string
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient, BrowserResponse, RequestError, RequestTimeout
from utils.config import get_setting

from .base import Answer, REGISTERED, SKIPPED, STOCK_PICTURE, _as_date, _bearer, _contact_sync_lock

# Duolingo removed the find-by-email lookup (it answers empty for everyone now). What still works is
# contact sync, the app's "find friends from your contacts": upload the address (hashed as the app
# does), and an account that allows being found by its contacts shows up as a direct match on
# /contacts/associations (fast and clean - the recommendations endpoint answers the same but lags a
# minute and mixes in IP-based suggestions, so it isn't used). The match's id gives the full profile.
DUOLINGO_CONTACTS = "https://android-api-cf.duolingo.com/contacts"
DUOLINGO_ASSOC = "https://android-api-cf.duolingo.com/contacts/associations"
DUOLINGO_USER = ("https://www.duolingo.com/2017-06-30/users/{id}?fields=username,name,picture,"
                 "totalXp,streak,creationDate,courses,hasPlus,location,bio")
DUOLINGO_SIGNUP = "https://www.duolingo.com/2017-06-30/users?fields=id"
DUOLINGO_UPDATE = "https://www.duolingo.com/2017-06-30/users/{id}"
DUOLINGO_UA = "Duodroid/5.141.7 Dalvik/2.1.0 (Linux; U; Android 13; Pixel 7 Build/TQ3A.230805.001)"
DUOLINGO_CACHE = Path("assets/duolingo-matches.json")       # email hash / phone:<hash> -> profile (or {"notfound"})
DUOLINGO_FROZEN = Path("assets/duolingo-frozen.json")       # ids of sessions whose matching went stale
DUOLINGO_AUTO = Path("assets/duolingo-auto.json")           # sessions the toolkit created for itself
DUOLINGO_USED = Path("assets/duolingo-used.json")           # ids of sessions it has synced through
DUOLINGO_POLLS = 3                                          # reads of the associations, ~1 s apart
DUOLINGO_POLL_WAIT = 1.0                                    # a real match lands in ~0-1 s, so this is plenty


def _duo_uid(token: str) -> Optional[int]:
    """The account's own id, from the jwt's ``sub``."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        sub = json.loads(base64.urlsafe_b64decode(payload)).get("sub")
        return int(sub) if sub is not None else None
    except (ValueError, IndexError, TypeError):
        return None


def _duo_hash(identifier: str) -> str:
    """The app's contact encoding for an email or E.164 phone (last 16 hex of SHA-256)."""
    return hashlib.sha256(identifier.strip().lower().encode()).hexdigest()[-16:]


def _duo_expired(response: BrowserResponse) -> None:
    if response.status_code in (401, 403):
        raise CheckError("Your Duolingo session has expired: sign in at duolingo.com again and copy "
                         "the jwt_token cookie into DUOLINGO_JWT in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "Duolingo")


def _duo_picture(url: Any) -> Optional[str]:
    """A loadable avatar URL. Duolingo's built-avatar render URLs (…/static/render/…) 400 unless a
    size is appended, and its photo avatars can be protocol-relative; both are fixed here."""
    url = str(url or "").strip()
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    if "/static/render/" in url and not re.search(r"/(small|medium|large|xlarge)$", url):
        url = url.rstrip("/") + "/xlarge"
    return url


def _duo_profile(prof: dict) -> Answer:
    """A merged profile (the contact match plus the account's public fields) as a registered answer."""
    picture = _duo_picture(prof.get("picture")) or ""
    name = prof.get("name")
    if isinstance(name, str) and (not name.strip() or set(name.strip()) <= {"?"}):
        name = None                                        # Duolingo shows "???" for a nameless account
    courses = [f"{c.get('title')} ({c.get('xp')} XP)" if c.get("xp") else str(c.get("title"))
               for c in prof.get("courses") or [] if isinstance(c, dict) and c.get("title")]
    details = {"Username": prof.get("username"), "Name": name, "Location": prof.get("location"),
               "Bio": prof.get("bio"),
               "Picture": picture if picture and not STOCK_PICTURE.search(picture) else None,
               "Joined": _as_date(prof.get("creationDate")), "Streak": prof.get("streak"),
               "Total XP": prof.get("totalXp"), "Courses": courses[:8] or None,
               "Super": True if prof.get("hasPlus") else None, "User ID": prof.get("id")}
    username = prof.get("username")
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], 0)},
                  url=f"https://www.duolingo.com/profile/{quote(str(username))}" if username else None)


def _duo_cache_get(key: str) -> Optional[dict]:
    try:
        return json.loads(DUOLINGO_CACHE.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


def _duo_cache_put(key: str, prof: dict) -> None:
    try:
        data = json.loads(DUOLINGO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = prof
    try:
        DUOLINGO_CACHE.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_CACHE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _duo_tokens() -> list[str]:
    """The Duolingo sessions in DUOLINGO_JWT - the pool, one or more jwt_tokens separated by
    whitespace, commas or newlines. Dead-shaped ones (no ``sub``) are dropped, order kept."""
    raw = get_setting("DUOLINGO_JWT") or ""
    out, seen = [], set()
    for part in re.split(r"[\s,]+", raw):
        token = _bearer(part)
        if token and token not in seen and _duo_uid(token) is not None:
            seen.add(token)
            out.append(token)
    return out


def _tok_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _duo_frozen() -> set[str]:
    """The ids of sessions found stale (contact matching stopped) or expired, so they're skipped."""
    try:
        return set(json.loads(DUOLINGO_FROZEN.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _duo_freeze(token: str) -> None:
    frozen = _duo_frozen()
    frozen.add(_tok_id(token))
    try:
        DUOLINGO_FROZEN.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_FROZEN.write_text(json.dumps(sorted(frozen)), encoding="utf-8")
    except OSError:
        pass


def _duo_used() -> set[str]:
    """The ids of sessions the toolkit has synced a contact through. Only a session's first sync tells
    "not findable" for sure: a used one with no matches may simply have stopped matching. Before this
    was kept, the accounts it had made were all used, so they start out in it."""
    try:
        return set(json.loads(DUOLINGO_USED.read_text(encoding="utf-8")))
    except ValueError:
        return set()
    except OSError:
        used = {_tok_id(t) for t in _duo_auto_tokens()}
        _duo_mark_used(used)
        return used


def _duo_mark_used(ids: set[str]) -> None:
    try:
        DUOLINGO_USED.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_USED.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    except OSError:
        pass


def _duo_auto_tokens() -> list[str]:
    """Sessions the toolkit created for itself (most recent last)."""
    try:
        data = json.loads(DUOLINGO_AUTO.read_text(encoding="utf-8"))
        return [t for t in data if isinstance(t, str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _duo_auto_add(token: str) -> None:
    tokens = [t for t in _duo_auto_tokens() if t != token]
    tokens.append(token)
    try:
        DUOLINGO_AUTO.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_AUTO.write_text(json.dumps(tokens[-20:]), encoding="utf-8")   # keep the last few
    except OSError:
        pass


async def _duo_provision(http: BrowserClient) -> str:
    """Create a throwaway Duolingo account the toolkit owns and return its session. A bare new account
    can't contact-match until it has an email set (no verification needed), so one is set to a reserved
    example.com address that reaches nobody. Automating account creation is against Duolingo's terms;
    this exists only because the operator asked for hands-off rotation on their own single-user tool."""
    name = "u" + "".join(random.choices(string.ascii_lowercase + string.digits, k=11))
    headers = {"User-Agent": DUOLINGO_UA, "Accept": "application/json", "Content-Type": "application/json"}
    created = await http.request("POST", DUOLINGO_SIGNUP, headers=headers,
                                 json={"distinctId": uuid.uuid4().hex, "fromLanguage": "en",
                                       "learningLanguage": "es", "timezone": "America/New_York",
                                       "username": name, "age": 25})
    token = created.headers.get("jwt") or created.headers.get("jwt_token") or ""
    if created.status_code != 200 or not token:
        raise CheckError("Couldn't create a Duolingo session (sign-up refused)")
    try:
        uid = json.loads(created.content).get("id")
    except ValueError:
        raise CheckError("Couldn't create a Duolingo session (unexpected sign-up answer)") from None
    auth = {**headers, "Authorization": f"Bearer {token}"}
    # a set email (to a domain that can't deliver) is what lets the account be matched by contacts
    updated = await http.request("PATCH", DUOLINGO_UPDATE.format(id=uid), headers=auth,
                                 json={"email": f"{name}@example.com",
                                       "password": "Dl" + "".join(random.choices(string.ascii_letters + string.digits, k=14))})
    if updated.status_code >= 400:
        raise CheckError("Couldn't set up a Duolingo session (email update refused)")
    _duo_auto_add(token)
    return token


async def _duo_resolve_with(token: str, identifier: str, http: BrowserClient, *,
                            phone: bool = False) -> tuple[Optional[dict], bool]:
    """Upload one email or phone on this session and return (profile or None, the account was clean).
    "clean" means it had synced nothing yet (its first sync, no matches), so a miss is a real "not
    findable", not a session that stopped matching.
    Raises CheckError("expired") when the session is dead, so the caller drops it."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    used = _duo_used()
    first = _tok_id(token) not in used
    try:
        before = set(await _duo_associations(http, headers))
    except CheckError as e:
        raise CheckError("expired") from e
    body = {"config": {"hash_algo": "sha256", "hash_bits": 64}, "via": "add_friends",
            "contacts": [{"email_address": None if phone else identifier.strip(),
                          "phone_number": identifier.strip() if phone else None,
                          "hashed_identifiers": [_duo_hash(identifier)]}]}
    upload = await http.request("POST", DUOLINGO_CONTACTS, json=body,
                                headers={**headers, "Content-Type": "application/json"})
    if upload.status_code in (401, 403):
        raise CheckError("expired")
    if upload.status_code >= 400:
        raise _unexpected(upload, "Duolingo")
    _duo_mark_used(used | {_tok_id(token)})
    for attempt in range(DUOLINGO_POLLS):
        new = [a for rid, a in (await _duo_associations(http, headers)).items() if rid not in before]
        if len(new) > 1:
            raise CheckError("Duolingo returned multiple new contact matches; use a fresh throwaway session")
        if new:
            return await _duo_full_profile(http, new[0], headers), first and not before
        if attempt < DUOLINGO_POLLS - 1:
            await asyncio.sleep(DUOLINGO_POLL_WAIT)
    return None, first and not before


async def _duo_associations(http: BrowserClient, headers: dict) -> dict[int, dict]:
    """The accounts matched to a synced contact (``/contacts/associations``, direct matches only),
    by id -> the association entry. This updates right after an upload, unlike recommendations."""
    response = await http.get(DUOLINGO_ASSOC, headers=headers)
    _duo_expired(response)
    try:
        items = json.loads(response.text)["associations"]
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "Duolingo") from None
    if not isinstance(items, list):
        raise _unexpected(response, "Duolingo")
    out = {}
    for a in items:
        if isinstance(a, dict) and a.get("is_direct_match") and a.get("user_id") is not None:
            out[int(a["user_id"])] = a
    return out


async def _duo_full_profile(http: BrowserClient, assoc: dict, headers: dict) -> dict:
    """The matched account's public profile (XP, streak, courses, join date), merged over the names
    and picture the association already gives. The association alone is enough if the fetch fails."""
    prof = {"id": assoc.get("user_id"), "username": assoc.get("user_name"),
            "name": assoc.get("display_name"), "picture": assoc.get("picture")}
    try:
        response = await http.get(DUOLINGO_USER.format(id=quote(str(assoc.get("user_id")))), headers=headers)
        if response.status_code == 200:
            full = json.loads(response.text)
            if isinstance(full, dict):
                prof.update({k: v for k, v in full.items() if v not in (None, "", [])})
    except (ValueError, RequestError, RequestTimeout):
        pass
    return prof


async def duolingo(identifier: str, http: BrowserClient, *, phone: bool = False) -> Answer:
    """Email and phone lookups share matching, caches, sessions and automatic provisioning."""
    async with _contact_sync_lock("duolingo"):
        return await _duolingo_contact(identifier, http, phone=phone)


async def _duolingo_contact(identifier: str, http: BrowserClient, *, phone: bool) -> Answer:
    """The Duolingo account an email or phone belongs to: the identifier is uploaded as a
    contact (hashed as the app does) and an account that allows being found by its contacts shows up
    as a direct match on /contacts/associations, whose public profile (username, name, picture, XP,
    streak, courses) is read by its id.

    Sessions come from DUOLINGO_JWT (a pool of jwt_tokens the operator pastes) and from throwaway
    accounts the toolkit provisions for itself. A Duolingo account stops computing new contact matches
    once it has synced a lot (the already-synced matches are sticky and can't be removed), so sessions
    are rotated automatically: each lookup uses a live one, and a session is frozen (skipped from then
    on) when it misses an address that another live session then matches, or when it expires. When no
    live session is left the toolkit creates a fresh one on its own, so it keeps working hands-off.
    Duolingo may suggest a session's account to the owner in return, so these stay throwaways."""
    autocreate = str(get_setting("DUOLINGO_AUTOCREATE") or "").strip().lower() in ("1", "true", "yes", "on")
    pool = _duo_tokens() + _duo_auto_tokens()
    if not pool and not autocreate:
        return Answer(SKIPPED, "Needs a Duolingo session (Settings, Email accounts): paste a jwt_token, "
                               "or turn on auto-create to let the toolkit make its own throwaway accounts")
    kind = "number" if phone else "address"
    key = ("phone:" if phone else "") + _duo_hash(identifier)
    cached = _duo_cache_get(key)
    if cached is not None:
        if cached.get("notfound"):
            raise CheckError(f"Duolingo: this {kind} isn't findable by contacts")
        return _duo_profile(cached)
    _duo_used()          # once: the sessions made before it was kept count as used, never a new one
    frozen = _duo_frozen()
    live = [t for t in pool if _tok_id(t) not in frozen]
    missed: list = []            # (token, was_clean) for live sessions that didn't match this address

    async def resolve(token: str) -> Optional[Answer]:
        """Resolve on one session: on a match, freeze the live sessions that missed first (they were
        stale, since a healthy account matches a findable address) and return the profile."""
        try:
            prof, was_clean = await _duo_resolve_with(token, identifier, http, phone=phone)
        except CheckError as e:
            if str(e) == "expired":
                _duo_freeze(token)
                return None
            raise
        if prof:
            for stale, _ in missed:
                _duo_freeze(stale)
            _duo_cache_put(key, prof)
            return _duo_profile(prof)
        missed.append((token, was_clean))
        return None

    for token in live:
        answer = await resolve(token)
        if answer:
            return answer
    # a session that had synced nothing yet still saw no match means the address genuinely isn't findable
    if any(was_clean for _, was_clean in missed):
        _duo_cache_put(key, {"notfound": True})
        raise CheckError(f"Duolingo: this {kind} isn't findable by contacts (the account may have that "
                         "turned off, or there's no account for it)")
    # no live session resolved it (pool empty or every one stale)
    if not autocreate:
        raise CheckError("Duolingo didn't match it, and every session looks stale. Add a fresh throwaway "
                         "jwt_token in Settings, or turn on auto-create.")
    answer = await resolve(await _duo_provision(http))      # make a fresh account and try once more
    if answer:
        return answer
    _duo_cache_put(key, {"notfound": True})
    raise CheckError(f"Duolingo: this {kind} isn't findable by contacts")
