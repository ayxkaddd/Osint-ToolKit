"""A Yandex account's public profile, by its login (the part before @yandex.ru).

Without a login, Yandex shows one thing to anyone: the Yandex Music profile
(api.music.yandex.net/users/<login>): the uid, the name, the public ID, the links
to other networks the owner added, and what they like. Yandex Music only answers
where it works (mostly Russia and the other CIS countries): from elsewhere - a VPN
in Germany, for one - it answers "451 Unavailable For Legal Reasons" or a stand-in
profile ("test", Иван Иванов), and this says so instead of showing it.

With the operator's own Yandex session (YANDEX_SESSION_COOKIES, used only when the
operator ticks it for a lookup, never through a proxy), Yandex Messenger's search
finds the account by its login (name, picture, uid), and the public ID opens the
owner's public pages: Reviews, Market and Zen. The owner isn't told.

Methods after YaSeeker / YaSINT (https://github.com/HowToFind-bot/YaSeeker,
https://github.com/TAbdiukov/YaSINT) and socid-extractor's Yandex schemes.
"""
import json
import logging
import uuid
from typing import Any, Optional
from urllib.parse import quote

from utils.browser_client import BrowserClient, RequestError
from utils.config import get_setting
from utils.errors import describe

logger = logging.getLogger(__name__)

SESSION_KEY = "YANDEX_SESSION_COOKIES"
MUSIC_API = "https://api.music.yandex.net/users/{login}"
MUSIC_PLAYLISTS = "https://api.music.yandex.net/users/{login}/playlists/list"
MESSENGER_API = "https://yandex.ru/messenger/api/registry/api/"
PUBLIC_PAGES = {
    "Reviews": "https://reviews.yandex.ru/user/{public_id}",
    "Market": "https://market.yandex.ru/user/{public_id}/reviews",
    "Zen": "https://zen.yandex.ru/user/{public_id}",
}
MAX_PLAYLISTS = 30
COUNTRY_NOTE = ("Yandex Music doesn't answer from this network's country. It works mostly from Russia and the "
                "other CIS countries; through a VPN elsewhere (Germany, for one) it shows nothing.")


def avatar_url(avatar_id: Any) -> Optional[str]:
    """A Yandex picture by its id (an avatar of 0/0-0 is Yandex's default face)."""
    text = str(avatar_id or "").strip()
    return f"https://avatars.yandex.net/get-yapic/{quote(text)}/islands-200" if text and text != "0/0-0" else None


def session_cookies() -> str:
    return (get_setting(SESSION_KEY) or "").strip()


def _source(name: str, url: str, status: str, note: str = "") -> dict[str, str]:
    """What one Yandex service said: read, empty (no profile there), blocked or error."""
    return {"name": name, "url": url, "status": status, **({"note": note} if note else {})}


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _put(profile: dict, key: str, value: Any) -> None:
    """The first non-empty value wins: the sources agree, and Music's comes first."""
    if value not in (None, "", [], {}) and profile.get(key) in (None, "", [], {}):
        profile[key] = value


def read_music_user(status: int, body: Any) -> tuple[str, dict[str, Any], str]:
    """(status, fields, note) from api.music.yandex.net/users/<login>."""
    error = (body.get("error") or {}) if isinstance(body, dict) else {}
    message = str(error.get("message") or error.get("name") or "")
    if status == 451 or "Legal Reasons" in message:
        return "blocked", {}, COUNTRY_NOTE
    if status == 403 and "music sid" in message:
        return "empty", {}, "The account never used Yandex Music"
    result = body.get("result") if isinstance(body, dict) else None
    if status != 200 or not isinstance(result, dict):
        return "error", {}, f"Unexpected answer from Yandex Music (HTTP {status})"
    if not result.get("uid") and result.get("login") == "test":
        return "blocked", {}, COUNTRY_NOTE    # the stand-in profile Yandex shows outside its countries
    stats = result.get("statistics") if isinstance(result.get("statistics"), dict) else {}
    social = result.get("socialProfiles")
    links = []
    for item in social if isinstance(social, list) else []:
        if isinstance(item, dict):
            links += [a for a in item.get("addresses") or [] if isinstance(a, str)]
            if item.get("username") and item.get("provider"):
                links.append(f"{item['provider']}: {item['username']}")
    fields = {
        "uid": str(result.get("uid") or "") or None,
        "login": result.get("login"),
        "name": result.get("fullName") or result.get("displayName") or result.get("name"),
        "public_id": result.get("publicId"),
        "verified": result.get("verified"),
        "gender": {"male": "male", "female": "female"}.get(str(result.get("sex") or "")),
        "links": links,
        "music": {k: v for k, v in {
            "has_tracks": stats.get("hasTracks"), "liked_artists": stats.get("likedArtists"),
            "liked_albums": stats.get("likedAlbums"), "liked_users": stats.get("likedUsers"),
            "liked_by_users": stats.get("likedByUsers"), "own_tracks": stats.get("ugcTracks"),
            "private": True if result.get("statistics") == "private" else None,
        }.items() if v not in (None, 0, False)},
    }
    return "read", {k: v for k, v in fields.items() if v not in (None, "", [], {})}, ""


def read_playlists(status: int, body: Any) -> list[str]:
    result = body.get("result") if isinstance(body, dict) else None
    if status != 200 or not isinstance(result, list):
        return []
    return [str(p.get("title")) for p in result if isinstance(p, dict) and p.get("title")][:MAX_PLAYLISTS]


def _same_login(a: Any, b: str) -> bool:
    # Yandex treats "." and "-" in a login as the same character
    def norm(x):
        return str(x or "").strip().lower().replace(".", "-")
    return bool(a) and norm(a) == norm(b)


def read_messenger_search(body: Any, login: str) -> Optional[dict[str, Any]]:
    """The one user whose login (nickname) is exactly ``login``: the search is fuzzy, and a
    near match is somebody else."""
    items = (((body or {}).get("data") or {}).get("users_and_chats") or {}).get("items") \
        if isinstance(body, dict) else None
    for item in items if isinstance(items, list) else []:
        data = item.get("data") if isinstance(item, dict) else None
        nicknames = ((item.get("matches") or {}).get("nickname") or []) if isinstance(item, dict) else []
        if not isinstance(data, dict):
            continue
        if any(_same_login(n, login) for n in nicknames) or _same_login(data.get("nickname"), login):
            return {k: v for k, v in {
                "name": data.get("display_name"), "uid": str(data.get("uid") or "") or None,
                "messenger_guid": data.get("guid"), "picture": avatar_url(data.get("avatar_id")),
            }.items() if v}
    return None


def read_public_page(name: str, html: str) -> dict[str, Any]:
    """A Reviews, Market or Zen page, read by socid-extractor's Yandex schemes."""
    try:
        from socid_extractor import extract
        found = extract(html) or {}
    except Exception as e:  # noqa: BLE001 - a page that changed: nothing read from it
        logger.info("Yandex %s page not read: %s", name, e)
        return {}
    links = found.get("links")
    if isinstance(links, str):
        links = [x.strip() for x in links.strip("[]").replace("'", "").split(",") if x.strip()]
    out = {
        "name": found.get("fullname") or found.get("name"),
        "picture": found.get("image"),
        "bio": found.get("bio"),
        "links": links if isinstance(links, list) else None,
        "reviews": found.get("reviews_count"),
        "followers": found.get("following_count"),
        "following": found.get("follower_count"),
    }
    return {k: v for k, v in out.items() if v not in (None, "", [], "None", "0")}


async def lookup(login: str, http: BrowserClient, use_session: bool = False) -> dict[str, Any]:
    """The profile of login@yandex.ru. ``use_session``: also with the operator's Yandex
    session (only if they ticked it and saved their cookies in Settings)."""
    login = login.strip().lower()
    cookies = session_cookies() if use_session else ""
    profile: dict[str, Any] = {"login": login, "session": bool(cookies), "sources": []}
    if use_session and not cookies:
        profile["problems"] = ["Your Yandex session isn't set: paste its cookies in Settings, Email finder"]
    music_page = f"https://music.yandex.ru/users/{quote(login)}/playlists"

    async def get(url: str, client: BrowserClient, **kwargs):
        return await client.request("GET", url, **kwargs)

    # The session's requests go direct, never through a proxy (the cookies are the operator's)
    async with BrowserClient(timeout=15, direct=True) as private:
        session: dict[str, str] = {"Cookie": cookies} if cookies else {}
        client = private if cookies else http
        try:
            r = await get(MUSIC_API.format(login=quote(login)), client, headers=session or None)
            status, fields, note = read_music_user(r.status_code, _json(r.text))
        except RequestError as e:
            status, fields, note = "error", {}, describe(e)
        profile["sources"].append(_source("Yandex Music", music_page, status, note))
        for key, value in fields.items():
            _put(profile, key, value)
        if status == "read":
            try:
                r = await get(MUSIC_PLAYLISTS.format(login=quote(login)), client, headers=session or None)
                _put(profile, "playlists", read_playlists(r.status_code, _json(r.text)))
            except RequestError:
                pass

        if cookies:
            try:
                body = json.dumps({"method": "search", "params": {"query": login, "limit": 10,
                                                                  "entities": ["users_and_chats"]}})
                boundary = f"----ya{uuid.uuid4().hex}"
                form = (f'--{boundary}\r\nContent-Disposition: form-data; name="request"\r\n\r\n{body}\r\n'
                        f"--{boundary}--\r\n").encode()
                r = await private.request("POST", MESSENGER_API, content=form,
                                          headers={**session, "Content-Type": f"multipart/form-data; boundary={boundary}",
                                                   "Origin": "https://yandex.ru", "Referer": "https://yandex.ru/chat"})
                found = read_messenger_search(_json(r.text), login) if r.status_code == 200 else None
                if r.status_code in (401, 403):
                    profile["sources"].append(_source("Yandex Messenger", "https://yandex.ru/chat", "error",
                                                      "Yandex refused your session (expired?) - copy the cookies again"))
                else:
                    profile["sources"].append(_source(
                        "Yandex Messenger", "https://yandex.ru/chat", "read" if found else "empty",
                        "" if found else "No Messenger user with exactly this login"))
                for key, value in (found or {}).items():
                    _put(profile, key, value)
            except RequestError as e:
                profile["sources"].append(_source("Yandex Messenger", "https://yandex.ru/chat", "error", describe(e)))

            public_id = profile.get("public_id")
            for name, template in PUBLIC_PAGES.items():
                if not public_id:
                    break
                url = template.format(public_id=quote(str(public_id)))
                try:
                    r = await get(url, private, headers=session or None)
                    page = read_public_page(name, r.text) if r.status_code == 200 else {}
                except RequestError as e:
                    profile["sources"].append(_source(f"Yandex {name}", url, "error", describe(e)))
                    continue
                profile["sources"].append(_source(f"Yandex {name}", url, "read" if page else "empty"))
                if page:
                    profile.setdefault("pages", {})[name.lower()] = page
                    for key in ("name", "picture", "bio"):
                        _put(profile, key, page.get(key))
                    profile["links"] = sorted(set(profile.get("links") or []) | set(page.get("links") or []))
            if not public_id:
                profile.setdefault("problems", []).append(
                    "No public ID found (Yandex Music didn't give one), so Reviews, Market and Zen weren't read")
    if profile.get("public_id"):
        profile["url"] = f"https://reviews.yandex.ru/user/{quote(str(profile['public_id']))}"
    if not profile.get("links"):
        profile.pop("links", None)
    return profile
