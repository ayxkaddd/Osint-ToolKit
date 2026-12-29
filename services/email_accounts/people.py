"""Checks in code that name a person: Gravatar, GitHub, PGP keys, Teams, Voxer..."""
import hashlib
import json
import re
import time
import uuid
from typing import Any, Optional
from urllib.parse import quote, unquote, urlencode, urlsplit

from services.mailbox_service import CheckError, _unexpected
from utils.blowfish import Blowfish
from utils.browser_client import BrowserClient, BrowserResponse, RequestError, RequestTimeout
from utils.config import get_setting

from .base import Answer, NOT_REGISTERED, REGISTERED, SKIPPED, _as_date, _bearer


async def gravatar(email: str, http: BrowserClient) -> Answer:
    """A public profile, found by the address's hash: the name, place, and the accounts
    its owner verified on Gravatar (links to their other profiles)."""
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    key = get_setting("GRAVATAR_API_KEY")
    response = await http.get(f"https://api.gravatar.com/v3/profiles/{digest}",
                              headers={"Authorization": f"Bearer {key}"} if key else None)
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "Gravatar")
    try:
        p = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Gravatar") from None
    profile = str(p.get("profile_url") or "")
    accounts = [{"service": a.get("service_label") or a.get("service_type"), "url": a.get("url")}
                for a in p.get("verified_accounts") or [] if isinstance(a, dict) and not a.get("is_hidden") and a.get("url")]
    links = [a.get("url") for a in p.get("links") or [] if isinstance(a, dict) and a.get("url")]
    details = {"Name": p.get("display_name"), "Username": urlsplit(profile).path.strip("/") or None,
               "Location": p.get("location"), "Job": p.get("job_title"), "Company": p.get("company"),
               "Pronouns": p.get("pronouns"), "About": p.get("description"), "Picture": p.get("avatar_url"),
               "Joined": _as_date(p.get("registration_date")), "Links": links, "Verified accounts": accounts}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url=profile or None)


async def libravatar(email: str, http: BrowserClient) -> Answer:
    """A picture on Libravatar (the open, federated Gravatar), found by the address's hash. With
    ``d=404`` the service answers the picture itself, or sends the asker on to its Gravatar
    proxy: that redirect is not followed, so a Gravatar picture is never mistaken for a Libravatar one."""
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    base = f"https://seccdn.libravatar.org/avatar/{digest}"
    response = await http.get(f"{base}?d=404&s=64")
    kind = str(response.headers.get("content-type") or "").lower()
    if response.status_code == 200 and kind.startswith("image/"):
        return Answer(REGISTERED, details={"Picture": f"{base}?s=200"})
    where = str(response.headers.get("location") or "")
    if response.status_code in (301, 302, 303, 307, 308) and "/gravatarproxy/" in where:
        return Answer(NOT_REGISTERED)
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "Libravatar")


async def _github_get(http: BrowserClient, path: str, headers: dict[str, str]) -> Any:
    """GitHub's API answer as JSON; CheckError on a rate limit."""
    response = await http.get("https://api.github.com" + path, headers=headers)
    if response.status_code in (403, 429):
        raise CheckError("Rate limited by GitHub - try again in a minute"
                         + ("" if "Authorization" in headers else " (a GitHub token in Settings raises the limit)"))
    if response.status_code != 200:
        raise _unexpected(response, "GitHub")
    try:
        return json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "GitHub") from None


GITHUB_PROFILE = (("Name", "name"), ("Company", "company"), ("Location", "location"), ("Bio", "bio"),
                  ("Website", "blog"), ("X (Twitter)", "twitter_username"), ("Public email", "email"),
                  ("Repositories", "public_repos"), ("Followers", "followers"), ("Joined", "created_at"))


async def github(email: str, http: BrowserClient) -> Answer:
    """The GitHub account behind the address and its profile: the account its public commits
    are linked to (GitHub links a commit only when the address is verified on that account),
    else the account that shows the address as its public email (user search, each match
    confirmed on its profile, as the search also matches parts of it)."""
    token = get_setting("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {})}
    wanted = email.strip().lower()
    data = await _github_get(http, "/search/commits?per_page=20&q=" + quote(f"author-email:{email}"), headers)
    items = [i for i in data.get("items") or [] if isinstance(i, dict)]
    logins = list(dict.fromkeys(str(i["author"]["login"]) for i in items
                                if isinstance(i.get("author"), dict) and i["author"].get("login")))
    names = list(dict.fromkeys(n for n in (str(((i.get("commit") or {}).get("author") or {}).get("name") or "")
                                            for i in items) if n))
    repos = [r for r in dict.fromkeys(str((i.get("repository") or {}).get("full_name") or "") for i in items) if r][:5]
    total = data.get("total_count") or 0
    profile, how = None, "commits"
    try:
        if logins:
            profile = await _github_get(http, f"/users/{quote(logins[0])}", headers)
        else:
            found = await _github_get(http, "/search/users?per_page=5&q=" + quote(f"{email} in:email"), headers)
            for item in (found.get("items") or [])[:3]:
                candidate = await _github_get(http, f"/users/{quote(str(item.get('login')))}", headers)
                if str(candidate.get("email") or "").strip().lower() == wanted:
                    profile, how = candidate, "public email"
                    logins = [str(candidate.get("login"))]
                    break
    except CheckError:
        if not logins:
            raise
    if not logins:
        if total:
            return Answer(NOT_REGISTERED, f"Used in {total} public commit{'s' if total != 1 else ''}"
                                          f"{' by ' + ', '.join(names[:3]) if names else ''}, not linked to an account")
        return Answer(NOT_REGISTERED)
    profile = profile if isinstance(profile, dict) else {}
    details: dict[str, Any] = {"Username": logins[0], "Found by": how}
    for label, key in GITHUB_PROFILE:
        value = profile.get(key)
        details[label] = str(value)[:10] if key == "created_at" and value else value
    details.update({"Other accounts": logins[1:] or None,
                    "Names on commits": [n for n in names if n != profile.get("name")][:4] or None,
                    "Commits": total or None, "Committed to": repos or None,
                    "Picture": profile.get("avatar_url") or next((i["author"].get("avatar_url") for i in items
                                                                  if isinstance(i.get("author"), dict)), None)})
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {}, 0)},
                  url=f"https://github.com/{logins[0]}")


async def pgp_keys(email: str, http: BrowserClient) -> Answer:
    """Public PGP keys for the address (keyserver.ubuntu.com, which syncs the SKS pool): the
    names and other addresses on them, and when they were made."""
    response = await http.get("https://keyserver.ubuntu.com/pks/lookup?op=index&options=mr&search=" + quote(email))
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "PGP keyserver")
    wanted = email.strip().lower()
    keys, names, others, created = 0, [], [], []
    for line in response.text.splitlines():
        parts = line.split(":")
        if parts[0] == "pub":
            keys += 1
            if len(parts) > 4 and parts[4].isdigit():
                created.append(int(parts[4]))
        elif parts[0] == "uid" and len(parts) > 1:
            uid = unquote(parts[1])
            match = re.match(r"([^<]*)<([^<>]+)>", uid)
            name, address = (match.group(1).strip(), match.group(2).lower()) if match else (uid, "")
            if name and name not in names:
                names.append(name)
            if address and address != wanted and address not in others:
                others.append(address)
    if not keys or wanted not in response.text.lower().replace("%40", "@"):
        return Answer(NOT_REGISTERED)
    details = {"Name": names[0] if names else None, "Other names": names[1:5] or None,
               "Other addresses": others[:10] or None, "Keys": keys,
               "First key": time.strftime("%Y-%m-%d", time.gmtime(min(created))) if created else None}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url="https://keyserver.ubuntu.com/pks/lookup?op=index&search=" + quote(email))


# Pandora's app API (tuner.pandora.com, the one its apps and open-source players such as pianobar
# use), not its website, which PerimeterX keeps from anything but a browser. The Android app's
# partner login is public; requests after it are Blowfish-encrypted with the partner's keys.
PANDORA_API = "https://tuner.pandora.com/services/json/"
PANDORA_PARTNER = {"username": "android", "password": "AC7IBG09A3DTSYM4R41UJWL07VLN8JI7",
                   "deviceModel": "android-generic", "version": "5"}
PANDORA_KEYS = (b"6#26FRL$ZWD", b"R=U!LH$O2B#")     # encrypt, decrypt


def _pandora_answer(response: BrowserResponse) -> dict:
    try:
        data = json.loads(response.text)
    except ValueError:
        raise _unexpected(response, "Pandora") from None
    if not isinstance(data, dict) or data.get("stat") != "ok" or not isinstance(data.get("result"), dict):
        message = data.get("message") if isinstance(data, dict) else None
        raise CheckError(f"Pandora says: {message}" if message else "Unexpected answer from Pandora")
    return data["result"]


async def pandora(email: str, http: BrowserClient) -> Answer:
    """Whether the address is taken as a Pandora username (user.validateUsername, which the app's
    sign-up asks before it registers anything)."""
    partner = _pandora_answer(await http.request(
        "POST", PANDORA_API + "?method=auth.partnerLogin", content=json.dumps(PANDORA_PARTNER).encode(),
        headers={"Content-Type": "text/plain"}))
    encrypt, decrypt = (Blowfish(key) for key in PANDORA_KEYS)
    try:
        server_time = int(decrypt.decrypt(bytes.fromhex(partner["syncTime"]))[4:14])
        token, partner_id = partner["partnerAuthToken"], partner["partnerId"]
    except (KeyError, TypeError, ValueError):
        raise CheckError("Unexpected answer from Pandora") from None
    body = json.dumps({"username": email, "partnerAuthToken": token, "syncTime": server_time}).encode()
    body += b"\0" * (-len(body) % 8)
    result = _pandora_answer(await http.request(
        "POST", f"{PANDORA_API}?method=user.validateUsername&partner_id={partner_id}&auth_token={quote(token, safe='')}",
        content=encrypt.encrypt(body).hex().encode(), headers={"Content-Type": "text/plain"}))
    if result.get("isValid") is False:
        raise CheckError("Pandora doesn't take this address as a username")
    if result.get("isUnique") is False:
        return Answer(REGISTERED)
    if result.get("isUnique") is True:
        return Answer(NOT_REGISTERED)
    raise CheckError("Unexpected answer from Pandora")


# MapMyWalk / the Under Armour MapMy apps (MapMyRun, MapMyRide, MapMyFitness). Anonymously the
# login page only tells whether an address is registered; with the operator's own MapMy session
# (a Bearer token and the web Api-Key, both read from the browser) the documented user API
# (developer.mapmyfitness.com) searches by address and returns the account's profile.
MAPMY_API = "https://web-api.mapmyfitness.com/v7.2"


def _mapmy_details(user: dict) -> dict:
    """The human-meaningful fields of a MapMy user record, each only when present."""
    details: dict[str, Any] = {}
    name = user.get("display_name") or " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
    if name and name.strip():
        details["Name"] = name.strip()
    if user.get("username"):
        details["Username"] = user["username"]
    if user.get("id"):
        # the public profile photo CDN, built from the id (a default avatar when none, hidden on error)
        details["Picture"] = f"https://cdn01.mapmyfitness.com/profile/{quote(str(user['id']))}/picture?size=medium"
    location = user.get("location")
    if isinstance(location, dict):
        place = ", ".join(str(v) for v in (location.get("locality"), location.get("region"),
                                           location.get("country")) if v)
        if place:
            details["Location"] = place
    elif isinstance(location, str) and location.strip():
        details["Location"] = location.strip()
    for keys, label in ((("date_joined", "datetime_joined", "time_created", "registration_datetime"), "Joined"),
                        (("last_login", "last_login_datetime", "last_active", "last_activity"), "Last active")):
        for key in keys:
            when = _as_date(user.get(key))
            if when:
                details[label] = when
                break
    if user.get("gender"):
        details["Gender"] = str(user["gender"])
    return details


async def mapmywalk(email: str, http: BrowserClient) -> Answer:
    """With the operator's MapMy session (MAPMY_TOKEN + MAPMY_API_KEY), the account's profile from
    the user API; otherwise only whether the address is registered (the login page's own check)."""
    token, api_key = get_setting("MAPMY_TOKEN"), get_setting("MAPMY_API_KEY")
    if token and api_key:
        headers = {"Authorization": f"Bearer {token}", "Api-Key": api_key, "Accept": "application/json",
                   "Origin": "https://www.mapmywalk.com", "Referer": "https://www.mapmywalk.com/"}
        response = await http.get(f"{MAPMY_API}/user/?q={quote(email)}", headers=headers)
        if response.status_code in (401, 403):
            raise CheckError("Your MapMy session has expired: sign in at mapmywalk.com again and "
                             "update MAPMY_TOKEN and MAPMY_API_KEY in Settings")
        if response.status_code != 200:
            raise _unexpected(response, "MapMy")
        try:
            users = json.loads(response.text).get("_embedded", {}).get("user") or []
        except (ValueError, AttributeError):
            raise _unexpected(response, "MapMy") from None
        if not users:
            return Answer(NOT_REGISTERED)
        user = users[0]
        details = _mapmy_details(user)
        full = await http.get(f"{MAPMY_API}/user/{quote(str(user.get('id')))}/", headers=headers)
        if full.status_code == 200:
            try:
                details = {**_mapmy_details(json.loads(full.text)), **details}
            except ValueError:
                pass
        username = details.get("Username") or user.get("username")
        return Answer(REGISTERED, details=details,
                      url=f"https://www.mapmywalk.com/profile/{quote(str(username))}/" if username else None)
    # no session: the sign-in page's own "is there an account for this address" call
    await http.get("https://www.mapmywalk.com/auth/login/")      # its cookies
    response = await http.get("https://www.mapmywalk.com/auth/find-user-by-email/" + quote(email),
                              headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json",
                                       "Referer": "https://www.mapmywalk.com/auth/login/"})
    try:
        exists = json.loads(response.text).get("userExists")
    except (ValueError, AttributeError):
        exists = None
    if exists is True:
        return Answer(REGISTERED)
    if exists is False:
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "MapMyWalk")


TEAMS_SEARCH = "https://teams.microsoft.com/api/mt/{region}/beta/users/{email}/externalsearchv3?includeTFLUsers=true"
TEAMS_PRESENCE = "https://presence.teams.microsoft.com/v1/presence/getpresence/"
TEAMS_REGIONS = ("emea", "amer", "apac")
TEAMS_LIVE_SEARCH = "https://teams.live.com/api/mt/beta/users/searchUsers"


def _teams_token(value: Optional[str]) -> str:
    """The Teams token, also as teams.live.com's authtoken cookie holds it
    (``Bearer%3D<token>%26Origin%3D...``)."""
    raw = unquote(str(value or "").strip().strip("\"'"))
    cookie = re.match(r"bearer=([^&\s]+)", raw, flags=re.I)
    return _bearer(cookie.group(1) if cookie else raw)


async def teams(email: str, http: BrowserClient) -> Answer:
    """With the operator's Teams token (TEAMS_TOKEN), Teams' search for people outside the
    organisation, as its "new chat" box asks: the name, organisation and account behind a work or
    personal address, then whether they are available (and an out-of-office note). A directory
    lookup: nothing reaches the person, no chat is started."""
    token = _teams_token(get_setting("TEAMS_TOKEN"))
    if not token:
        return Answer(SKIPPED, "Needs your Teams token (Settings, Sessions)")
    skype = _bearer(get_setting("TEAMS_SKYPE_TOKEN"))
    if skype:
        # a personal account (teams.live.com): its search wants the Skype token as well
        origin = "https://teams.live.com"
        headers = {"Authorization": f"Bearer {token}", "x-skypetoken": skype, "Accept": "application/json",
                   "ms-ic3-product": "tfl", "ms-ic3-additional-product": "Sfl", "Origin": origin, "Referer": origin + "/"}
        response = await http.request("POST", TEAMS_LIVE_SEARCH, json={"emails": [email], "phones": []},
                                      headers=headers)
    else:
        region = str(get_setting("TEAMS_REGION") or "emea").strip().lower()
        region = region if region in TEAMS_REGIONS else "emea"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
                   "Origin": "https://teams.microsoft.com", "Referer": "https://teams.microsoft.com/"}
        response = await http.get(TEAMS_SEARCH.format(region=region, email=quote(email, safe="@")), headers=headers)
    if response.status_code == 401:
        raise CheckError("Your Teams token has expired (they last about a day): copy a new one "
                         "into TEAMS_TOKEN in Settings")
    if response.status_code == 403:
        raise CheckError("Teams refused the search: your organisation may not allow searching people outside it")
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "Teams")
    try:
        users = json.loads(response.text)
    except ValueError:
        raise _unexpected(response, "Teams") from None
    if skype and isinstance(users, dict):
        found = next(iter(users.values()), None) if len(users) == 1 else users.get(email)
        found = found if isinstance(found, dict) else {}
        if found.get("status") not in ("Success", "NotFound"):
            raise CheckError(f"Teams couldn't search ({found.get('status') or 'no answer'}): copy a new "
                             "TEAMS_SKYPE_TOKEN (x-skypetoken, it lasts 8 hours) into Settings")
        users = found.get("userProfiles")
    users = [u for u in (users if isinstance(users, list) else []) if isinstance(u, dict)]
    if not users:
        return Answer(NOT_REGISTERED)
    user = users[0]
    name = user.get("displayName") or " ".join(str(user[k]) for k in ("givenName", "surname") if user.get(k))
    upn = str(user.get("userPrincipalName") or "")
    details: dict[str, Any] = {
        "Name": name or None, "Organisation": user.get("tenantName"),
        "Sign-in name": upn if upn.lower() != email.strip().lower() else None,
        "Account": user.get("type"), "Tenant ID": user.get("tenantId"), "Object ID": user.get("objectId"),
        "Disabled": True if user.get("accountEnabled") is False else None}
    # their status: optional, its endpoint may want another token
    if user.get("mri"):
        presence: dict[str, Any] = {}
        try:
            seen = await http.request("POST", TEAMS_PRESENCE, json=[{"mri": user["mri"]}], headers=headers)
            if seen.status_code == 200:
                presence = ((json.loads(seen.text) or [{}])[0] or {}).get("presence") or {}
        except (ValueError, AttributeError, IndexError, KeyError, RequestError, RequestTimeout):
            presence = {}
        away = ((presence.get("calendarData") or {}).get("outOfOfficeNote") or {}).get("message")
        details.update({"Availability": presence.get("availability"), "Activity": presence.get("activity"),
                        "Device": presence.get("deviceType"), "Out of office": away})
    details = {k: v for k, v in details.items() if v not in (None, "", "Unknown", "PresenceUnknown")}
    return Answer(REGISTERED, details=details)


# Voxer's people search (progressive_search, the web app's "find people" box) takes a full email address
# or a phone number and returns the matching public profile: name, username, picture. It needs a signed-in
# session (any regular account): Rv_session_key in the query string, sent to the account's home server
# (VOXER_ROUTER). With the operator's own session, direct, never self-tested; a lookup only reads
# the directory, nothing reaches the person.
VOXER_SEARCH = "https://{router}/4/cs/progressive_search"
VOXER_STOCK = "/assets/img/person.png"


def _voxer_router(value: Optional[str]) -> str:
    """The home server's host, from whatever was pasted (a URL, host:port, or a bare host)."""
    value = (value or "").strip()
    value = re.sub(r"^[a-z]+://", "", value).split("/")[0]
    return value if re.fullmatch(r"[A-Za-z0-9.-]+\.voxer\.com(:\d+)?", value) else ""


async def voxer_lookup(query: str, http: BrowserClient) -> Answer:
    """The Voxer profile behind an address or a number (E.164), from the people search."""
    session_key = (get_setting("VOXER_SESSION_KEY") or "").strip()
    cookies = (get_setting("VOXER_COOKIES") or "").strip()
    if cookies.lower().startswith("cookie:"):
        cookies = cookies[len("cookie:"):].strip()
    router = _voxer_router(get_setting("VOXER_ROUTER"))
    if not session_key or not router:
        return Answer(SKIPPED, "Needs your Voxer session (VOXER_SESSION_KEY and VOXER_ROUTER in Settings)")
    now = time.time()
    body = json.dumps({"message_id": uuid.uuid4().hex, "create_time": now, "model": "mozilla/5.0",
                       "q": query.strip(), "index": "profiles", "limit": 50}) + "\r\n"
    params = urlencode({"now": now, "Rv_session_key": session_key})
    headers = {"Content-Type": "text/plain", "Origin": "https://web.voxer.com",
               "Referer": "https://web.voxer.com/"}
    if cookies:
        headers["Cookie"] = cookies
    response = await http.request("POST", VOXER_SEARCH.format(router=router) + "?" + params,
                                  content=body, headers=headers)
    if response.status_code in (401, 403):
        raise CheckError("Your Voxer session has expired: sign in at web.voxer.com again and update "
                         "VOXER_SESSION_KEY in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "Voxer")
    try:
        payload = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Voxer") from None
    if not isinstance(payload, dict):
        raise _unexpected(response, "Voxer")
    if payload.get("error"):
        if "session" in str(payload["error"]).lower():
            raise CheckError("Voxer rejected your session: sign in at web.voxer.com again and update "
                             "VOXER_SESSION_KEY in Settings")
        raise _unexpected(response, "Voxer")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise _unexpected(response, "Voxer")
    people = [r for r in rows if isinstance(r, dict) and r.get("user_id") and not r.get("is_team")]
    if not people:
        return Answer(NOT_REGISTERED)
    person = people[0]
    name = (person.get("name") or " ".join(str(person.get(k) or "").strip() for k in ("first", "last"))).strip()
    picture = person.get("avatar_url") or person.get("image_url")
    if not isinstance(picture, str) or VOXER_STOCK in picture or not picture.startswith("http"):
        picture = None
    details = {"Name": name or None, "Username": person.get("username"), "Picture": picture,
               "User ID": person.get("user_id")}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "")})


async def voxer(email: str, http: BrowserClient) -> Answer:
    return await voxer_lookup(email, http)


NOTION_FIND = "https://app.notion.com/api/v3/findUser"
# Notion turns the call down (UserValidationError) without its web client's version header
NOTION_CLIENT_VERSION = "23.13.0.3000"


async def notion(email: str, http: BrowserClient) -> Answer:
    """With the operator's own Notion session (NOTION_TOKEN, the ``token_v2`` cookie), the web
    client's ``findUser``: the lookup its invite box makes for a typed address, which invites
    nobody and sends nothing. Ported from notion-py (https://github.com/jamalex/notion-py, MIT).
    Without a session Notion says every address has an account, so nothing is asked then."""
    token = str(get_setting("NOTION_TOKEN") or "").strip().removeprefix("token_v2=").strip("\"' ;")
    if not token:
        return Answer(SKIPPED, "Needs your Notion session (Settings, Sessions)")
    response = await http.request("POST", NOTION_FIND, json={"email": email}, headers={
        "Cookie": f"token_v2={token}", "notion-client-version": NOTION_CLIENT_VERSION,
        "Origin": "https://app.notion.com", "Referer": "https://app.notion.com/"})
    if response.status_code in (401, 403):
        raise CheckError("Notion turned your session down: copy a new token_v2 cookie into "
                         "NOTION_TOKEN in Settings")
    try:
        data = json.loads(response.content)
    except ValueError:
        data = None
    if response.status_code != 200 or not isinstance(data, dict):
        raise _unexpected(response, "Notion")
    if data == {}:
        return Answer(NOT_REGISTERED)
    record = data.get("value")
    if isinstance(record, dict) and isinstance(record.get("value"), dict):
        record = record["value"]
    if not isinstance(record, dict) or not record.get("id"):
        raise _unexpected(response, "Notion")
    name = " ".join(str(record.get(k) or "").strip() for k in ("given_name", "family_name")).strip()
    picture = str(record.get("profile_photo") or "")
    details = {"Name": name or str(record.get("name") or "").strip(),
               "Picture": picture if picture.startswith("https://") else None,
               "User ID": str(record["id"])}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v})


TRELLO_FIND = "https://trello.com/1/search/members/"


async def trello(email: str, http: BrowserClient) -> Answer:
    """With the operator's own Trello session (TRELLO_SESSION, the ``cloud.session.token``
    cookie), the member search behind a board's Share box: it invites nobody and sends nothing.
    An address without an account comes back as a "ghost" entry holding only the address."""
    token = str(get_setting("TRELLO_SESSION") or "").strip()
    token = token.removeprefix("cloud.session.token=").strip("\"' ;")
    if not token:
        return Answer(SKIPPED, "Needs your Trello session (Settings, Sessions)")
    response = await http.request("GET", f"{TRELLO_FIND}?query={quote(email)}", headers={
        "Cookie": f"cloud.session.token={token}", "Accept": "application/json"})
    if response.status_code in (401, 403):
        raise CheckError("Trello turned your session down: copy a new cloud.session.token cookie "
                         "into TRELLO_SESSION in Settings")
    try:
        data = json.loads(response.content)
    except ValueError:
        data = None
    if response.status_code != 200 or not isinstance(data, list):
        raise _unexpected(response, "Trello")
    # one address, one entry: anything else (a search by name, a new shape) says nothing
    member = data[0] if len(data) == 1 and isinstance(data[0], dict) else None
    if member is None:
        raise _unexpected(response, "Trello")
    if member.get("memberType") == "ghost" and not member.get("id"):
        return Answer(NOT_REGISTERED)
    if not member.get("id") or not member.get("username"):
        raise _unexpected(response, "Trello")
    picture = str(member.get("avatarUrl") or "")
    details = {"Name": str(member.get("fullName") or "").strip(),
               "Username": str(member["username"]),
               "Picture": f"{picture}/170.png" if picture.startswith("https://") else None,
               "Last active": str(member.get("dateLastActive") or "")[:10],
               "User ID": str(member["id"])}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v},
                  url=f"https://trello.com/u/{quote(str(member['username']), safe='')}")
