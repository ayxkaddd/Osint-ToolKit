"""OathNet (https://docs.oathnet.org): breach records, infostealer credentials and the
infected computers (victims) they came from, plus OathNet's smaller lookups (Holehe,
Discord, IP, Steam, Xbox, Roblox, Minecraft, GHunt, subdomains seen in stealer logs).

API: ``https://oathnet.org/api``, the key in the ``x-api-key`` header. Every call takes
a lookup from the plan's daily quota, except calls that share a search session: one
``POST /service/search/init`` per query, its id sent as ``search_id`` to every call
about that query for 60 minutes (and to "Load more" pages and a victim's files).

A lookup saves, per section, the records with empty fields dropped, the total, and the
cursor of the next page; "Load more" saves the next page as a follow-up of the lookup.
"""
import asyncio
import logging
import re
from typing import Any, Optional
from urllib.parse import quote

import httpx

from utils.config import get_setting
from utils.errors import describe

logger = logging.getLogger(__name__)

API_BASE = "https://oathnet.org/api"
KEY_SETTING = "OATHNET_API_KEY"

KINDS = ("email", "username", "phone", "ip", "domain", "name", "discord_id", "steam_id")
# OathNet's own names for what is searched (search/init); the rest it works out from the text
SEARCH_TYPES = {"email": "email", "username": "username", "ip": "ip", "domain": "domain",
                "discord_id": "discord_id", "steam_id": "steam_id"}
PAGE_SIZE = {"breaches": 100, "credentials": 100, "victims": 50}
SECTION_PATH = {"breaches": "/service/v2/breach/search", "credentials": "/service/v2/stealer/search",
                "victims": "/service/v2/victims/search"}
SECTION_NAMES = {"breaches": "Breaches", "credentials": "Stealer logs", "victims": "Infected computers"}
# Infected computers by the field that holds the value: in "q" the victim search matches each
# word anywhere (a username found 72 computers, 4 of them with that username on them)
VICTIM_FILTERS = {"email": "email[]", "username": "username[]", "phone": "phone[]", "ip": "ip[]",
                  "domain": "domain[]", "discord_id": "discord_id[]", "steam_id": "steam_id[]"}
# Stealer logs and infected computers have no name field: a name in "q" matched thousands of
# unrelated logs by its words. Names are searched in breaches only.
NOT_BY_NAME = ("credentials", "victims")
EXTRA_NAMES = {"holehe": "Holehe", "ghunt": "GHunt", "ip_info": "IP info", "subdomains": "Subdomains",
               "discord": "Discord", "discord_history": "Discord name history", "steam": "Steam",
               "xbox": "Xbox", "roblox": "Roblox", "minecraft": "Minecraft"}
FILE_MAX = 2 * 1024 * 1024

# the quota OathNet last reported (the dashboard shows what is left; there is no free call for it)
last_lookups: dict[str, Any] = {}

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
IP_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|^(?=[0-9a-f]*:)[0-9a-f:]{2,45}$", re.I)
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$", re.I)
STEAM_ID_RE = re.compile(r"^7656119\d{10}$")
DISCORD_ID_RE = re.compile(r"^\d{14,19}$")
PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,20}$")
# log and file ids go into the API's path
ID_RE = re.compile(r"^[\w.:@=+-]{1,200}$")


class OathNetError(Exception):
    """What OathNet refused, said so the page can show it."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def api_base() -> str:
    # OATHNET_API_BASE: only for pointing a test setup at a stand-in server
    return (get_setting("OATHNET_API_BASE") or API_BASE).rstrip("/")


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


def detect_kind(query: str) -> str:
    """What a typed query is, as OathNet searches it."""
    text = query.strip()
    if EMAIL_RE.match(text):
        return "email"
    if STEAM_ID_RE.match(text):
        return "steam_id"
    if DISCORD_ID_RE.match(text):
        return "discord_id"
    if IP_RE.match(text):
        return "ip"
    if text.startswith("+") and PHONE_RE.match(text):
        return "phone"
    if DOMAIN_RE.match(text):
        return "domain"
    if " " in text:
        return "name"
    return "username"


def _clean(value: Any) -> Any:
    """A record without empty fields and the index's bookkeeping."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in ("_version_", "_meta") or k.startswith("_"):
                continue
            v = _clean(v)
            if v not in (None, "", [], {}):
                out[k] = v
        return out
    if isinstance(value, list):
        return [c for c in (_clean(v) for v in value) if c not in (None, "", [], {})]
    return value


def _message(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    errors = body.get("errors")
    if isinstance(errors, dict):
        for key in ("error", "general", "detail"):
            if isinstance(errors.get(key), str):
                return errors[key]
        for value in errors.values():
            if isinstance(value, list) and value and isinstance(value[0], str):
                return value[0]
    for key in ("message", "detail", "error"):
        if isinstance(body.get(key), str):
            return body[key]
    return ""


def _refusal(status: int, body: Any) -> str:
    """Why OathNet said no, in words."""
    said = _message(body)
    if status == 401:
        return "OathNet rejected the API key - check it in Settings"
    if status == 429 or "quota" in said.lower() or "limit" in said.lower():
        return f"OathNet's daily lookups are used up ({said})" if said else "OathNet's daily lookups are used up"
    if status == 403:
        return f"Not on this OathNet plan ({said})" if said else "Not on this OathNet plan"
    if status in (502, 503, 504):
        # OathNet's service for that lookup (its GHunt, Minecraft...) is down, not this toolkit's
        return f"unavailable at OathNet right now, try again later (HTTP {status}" + (f": {said})" if said else ")")
    return f"OathNet answered HTTP {status}" + (f": {said}" if said else "")


class OathNet:
    def __init__(self, client: httpx.AsyncClient, key: str):
        self.client = client
        self.key = key
        self.lookups: Optional[dict[str, Any]] = None
        self.locked = 0

    async def call(self, method: str, path: str, *, params: Optional[dict] = None, json: Any = None,
                   empty_404: bool = True) -> Optional[Any]:
        """The answer's JSON (its ``data`` when it has one); None when there is nothing
        (404). OathNetError when OathNet refuses."""
        try:
            response = await self.client.request(method, api_base() + path, params=params, json=json,
                                                 headers={"x-api-key": self.key, "Accept": "application/json"})
        except httpx.HTTPError as e:
            logger.warning("OathNet request failed: %s", describe(e))
            raise OathNetError(f"OathNet: {describe(e)}") from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code == 404 and empty_404:
            return None
        if response.status_code >= 400:
            raise OathNetError(_refusal(response.status_code, body))
        if not isinstance(body, dict):
            raise OathNetError("OathNet's answer could not be read")
        if body.get("success") is False:
            said = _message(body)
            if re.search(r"no results|not found", said, re.I):
                return None
            raise OathNetError(f"OathNet: {said}" if said else "OathNet could not answer")
        meta = body.get("_meta") if isinstance(body.get("_meta"), dict) else {}
        data = body.get("data", body)
        if isinstance(data, dict) and isinstance(data.get("_meta"), dict):
            meta = {**meta, **data["_meta"]}
        if isinstance(meta.get("lookups"), dict):
            self.lookups = {k: meta["lookups"].get(k) for k in ("used_today", "left_today", "daily_limit",
                                                                 "is_unlimited")}
            last_lookups.update(self.lookups)
        access = meta.get("result_access") if isinstance(meta.get("result_access"), dict) else {}
        if isinstance(access.get("locked_preview_count"), int):
            self.locked += access["locked_preview_count"]
        return data

    async def session(self, query: str, kind: str) -> Optional[str]:
        """A search session's id (one lookup for every call about the query), or None
        when OathNet doesn't give one (each call then takes its own lookup)."""
        body = {"query": query}
        if kind in SEARCH_TYPES:
            body["search_type"] = SEARCH_TYPES[kind]
        try:
            data = await self.call("POST", "/service/search/init", json=body, empty_404=False)
        except OathNetError as e:
            if "API key" in str(e):
                raise
            logger.info("OathNet search session not started: %s", e)
            return None
        session = data.get("session") if isinstance(data, dict) else None
        if isinstance(data, dict) and isinstance((data.get("user") or {}).get("daily_lookups"), dict):
            daily = data["user"]["daily_lookups"]
            self.lookups = {"used_today": daily.get("used"), "left_today": daily.get("remaining"),
                            "daily_limit": daily.get("limit"), "is_unlimited": daily.get("is_unlimited")}
            last_lookups.update(self.lookups)
        return str(session["id"]) if isinstance(session, dict) and session.get("id") else None

    async def section(self, name: str, query: str, search_id: Optional[str],
                      cursor: Optional[str] = None, kind: Optional[str] = None) -> dict[str, Any]:
        params: dict[str, Any] = {"page_size": PAGE_SIZE[name]}
        if name == "victims" and kind in VICTIM_FILTERS:
            params[VICTIM_FILTERS[kind]] = query
        else:
            params["q"] = query
        if search_id:
            params["search_id"] = search_id
        if cursor:
            params["cursor"] = cursor
        data = await self.call("GET", SECTION_PATH[name], params=params)
        return read_section(name, data if isinstance(data, dict) else {})

    async def extra(self, name: str, query: str, search_id: Optional[str]) -> Any:
        path, params = EXTRA_CALLS[name](query)
        if search_id:
            params["search_id"] = search_id
        data = await self.call("GET", path, params=params)
        return read_extra(name, data) if data is not None else None


# ---------------------------------------------------------------------------
# Reading the answers
# ---------------------------------------------------------------------------

def _database(name: str, info: Any) -> dict[str, Any]:
    info = info if isinstance(info, dict) else {}
    return _clean({"title": info.get("Title"), "domain": info.get("Domain"), "date": info.get("BreachDate"),
                   "records": info.get("PwnCount"), "description": info.get("Description")})


# Victim fields: the docs' guide and its API spec name them differently
VICTIM_ALIASES = {"device_users": ("device_users", "device_user_str"), "hwids": ("hwids", "hwids_str"),
                  "device_emails": ("device_emails", "device_emails_str")}


def _victim(item: dict) -> dict[str, Any]:
    out = dict(item)
    for name, keys in VICTIM_ALIASES.items():
        for key in keys:
            if key in out and key != name:
                out.setdefault(name, out.pop(key))
    return out


def _credential(item: dict) -> dict[str, Any]:
    out = dict(item)
    if (out.get("url") or out.get("url_str")) and out.get("username") is not None:
        out.pop("log", None)    # "url:login:password" again
    return out


def read_section(name: str, data: dict) -> dict[str, Any]:
    items = [i for i in data.get("items") or [] if isinstance(i, dict)]
    if name == "victims":
        items = [_victim(i) for i in items]
    elif name == "credentials":
        items = [_credential(i) for i in items]
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    out = {"items": _clean(items), "total": meta.get("total") if meta.get("total") is not None else len(items),
           "next_cursor": data.get("next_cursor") if meta.get("has_more", True) else None}
    if meta.get("total_relation") == "gte":
        out["total_at_least"] = True
    if name == "breaches" and isinstance(data.get("dbname_info"), dict):
        out["databases"] = {str(k): _database(k, v) for k, v in data["dbname_info"].items()}
    return _clean(out) | {"items": out["items"]}


def _first(mapping: dict, *keys) -> Any:
    for key in keys:
        if mapping.get(key) not in (None, "", [], {}, "None"):
            return mapping[key]
    return None


def read_extra(name: str, data: Any) -> Any:
    """Each small lookup's answer, kept in a shape the view and the graph read."""
    if not isinstance(data, dict):
        return _clean(data)
    if name == "holehe":
        return {"domains": sorted({str(d) for d in data.get("domains") or [] if d})}
    if name == "discord_history":
        rows = []
        for entry in data.get("history") or []:
            names, times = entry.get("name") or [], entry.get("time") or []
            names = names if isinstance(names, list) else [names]
            times = times if isinstance(times, list) else [times]
            rows += [{"name": n, "time": times[i] if i < len(times) else None} for i, n in enumerate(names) if n]
        return {"history": _clean(rows)} if rows else None
    if name == "steam":
        raw = (data.get("meta") or {}).get("raw_data") or {}
        return _clean({"id": raw.get("steamid") or (data.get("meta") or {}).get("id") or data.get("id"),
                       "username": raw.get("personaname") or data.get("username"),
                       "profile_url": raw.get("profileurl"), "avatar": raw.get("avatarfull") or data.get("avatar"),
                       "created": raw.get("timecreated"), "real_name": raw.get("realname"),
                       "country": raw.get("loccountrycode"), "public": raw.get("communityvisibilitystate") == 3
                       if "communityvisibilitystate" in raw else None})
    if name == "xbox":
        meta = data.get("meta") or {}
        inner = meta.get("meta") or {}
        scraped = meta.get("scraper_data") or {}
        return _clean({"id": meta.get("id"), "username": data.get("username") or meta.get("username"),
                       "avatar": meta.get("avatar") or data.get("avatar"), "real_name": inner.get("realname"),
                       "bio": inner.get("bio"), "location": inner.get("location"),
                       "gamerscore": inner.get("gamerscore") or scraped.get("gamerscore"),
                       "tier": inner.get("accounttier"), "reputation": inner.get("xboxonerep"),
                       "games_played": scraped.get("games_played")})
    if name == "roblox":
        old = _first(data, "Old Usernames")
        return _clean({"id": _first(data, "user_id", "User ID"),
                       "username": _first(data, "Current Username", "username"),
                       "display_name": _first(data, "Display Name"), "joined": _first(data, "Join Date"),
                       "avatar": _first(data, "Avatar URL"), "discord": _first(data, "Discord"),
                       "old_usernames": [s.strip() for s in old.split(",")] if isinstance(old, str) else old})
    if name == "ghunt":
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        profile = inner.get("profile") if isinstance(inner.get("profile"), dict) else {}
        found = _clean({"name": profile.get("Name"), "picture": profile.get("Profile Picture"),
                        "gaia_id": profile.get("Gaia ID"), "updated": profile.get("Last Update"),
                        "maps_reviews": inner.get("maps_reviews"), "photos_url": inner.get("photos_url")})
        return found or None
    if name == "subdomains":
        subs = data.get("subdomains") or []
        return {"subdomains": sorted({str(s.get("subdomain") or s.get("host") or s.get("name") or "")
                                      if isinstance(s, dict) else str(s) for s in subs} - {""})}
    if name == "ip_info":
        return _clean({k: v for k, v in data.items() if k != "status"})
    return _clean(data)


def _is_gmail(email: str) -> bool:
    return email.lower().rsplit("@", 1)[-1] in ("gmail.com", "googlemail.com")


EXTRA_CALLS = {
    "holehe": lambda q: ("/service/holehe", {"email": q}),
    "ghunt": lambda q: ("/service/ghunt", {"email": q}),
    "ip_info": lambda q: ("/service/ip-info", {"ip": q}),
    "subdomains": lambda q: ("/service/v2/stealer/subdomain", {"domain": q}),
    "discord": lambda q: ("/service/discord-userinfo", {"discord_id": q}),
    "discord_history": lambda q: ("/service/discord-username-history", {"discord_id": q}),
    "steam": lambda q: ("/service/steam", {"steam_id": q}),
    "xbox": lambda q: ("/service/xbox", {"xbl_id": q}),
    "roblox": lambda q: ("/service/roblox-userinfo", {"username": q}),
    "minecraft": lambda q: ("/service/mc-history", {"username": q}),
}


def extras_for(kind: str, query: str) -> list[str]:
    """OathNet's other lookups that fit what is searched."""
    return {
        "email": ["holehe"] + (["ghunt"] if _is_gmail(query) else []),
        "username": ["roblox", "minecraft", "xbox", "steam"],
        "ip": ["ip_info"],
        "domain": ["subdomains"],
        "discord_id": ["discord", "discord_history"],
        "steam_id": ["steam"],
    }.get(kind, [])


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _key() -> str:
    key = get_setting(KEY_SETTING)
    if not key:
        raise OathNetError("Add the OathNet API key in Settings", 400)
    return key


async def lookup(query: str, kind: Optional[str] = None, extras: bool = True,
                 client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    """Everything OathNet has on one query: its breach records, stealer-log credentials
    and infected computers, and (``extras``) its smaller lookups for that kind."""
    query = query.strip()
    kind = kind if kind in KINDS else detect_kind(query)
    key = _key()
    async with (client or _client(40)) as http:
        api = OathNet(http, key)
        search_id = await api.session(query, kind)
        result: dict[str, Any] = {"query": query, "type": kind}
        problems: list[str] = []
        fatal: list[OathNetError] = []

        async def run_section(name: str):
            try:
                result[name] = await api.section(name, query, search_id, kind=kind)
            except OathNetError as e:
                if name == "breaches" or "API key" in str(e):
                    fatal.append(e)     # raised once every call is back
                else:
                    problems.append(f"{SECTION_NAMES[name]}: {e}")

        names = extras_for(kind, query) if extras else []
        found: dict[str, Any] = {}
        missing: list[str] = []

        async def run_extra(name: str):
            try:
                answer = await api.extra(name, query, search_id)
            except OathNetError as e:
                problems.append(f"{EXTRA_NAMES[name]}: {e}")
                return
            if answer:
                found[name] = answer
            else:
                missing.append(name)

        sections = [n for n in SECTION_PATH if not (kind == "name" and n in NOT_BY_NAME)]
        if len(sections) < len(SECTION_PATH):
            result["not_searched"] = [n for n in SECTION_PATH if n not in sections]
        await asyncio.gather(*(run_section(n) for n in sections), *(run_extra(n) for n in names))
    if fatal:
        raise fatal[0]
    if found:
        result["extras"] = {n: found[n] for n in names if n in found}
    if missing:
        result["not_found"] = [n for n in names if n in missing]
    if search_id:
        result["search_id"] = search_id
    if api.locked:
        result["locked"] = api.locked
    if api.lookups:
        result["lookups"] = _clean(api.lookups)
    if problems:
        result["problems"] = sorted(problems)
    return result


async def more(section: str, query: str, cursor: str, search_id: Optional[str] = None,
               kind: Optional[str] = None, client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    """The next page of one section, shaped like a lookup with that section alone."""
    if section not in SECTION_PATH:
        raise OathNetError(f"No section {section}", 422)
    query = query.strip()
    async with (client or _client(40)) as http:
        api = OathNet(http, _key())
        try:
            page = await api.section(section, query, search_id, cursor, kind=kind)
        except OathNetError as e:
            if "cursor" in str(e).lower():
                raise OathNetError("This page expired: search again to see more", 410) from None
            raise
    result = {"query": query, "type": kind if kind in KINDS else detect_kind(query), section: page, "page": True}
    if search_id:
        result["search_id"] = search_id
    if api.lookups:
        result["lookups"] = _clean(api.lookups)
    return result


def _check_id(value: str, what: str) -> str:
    if not ID_RE.match(value or ""):
        raise OathNetError(f"Not a {what}", 422)
    return quote(value, safe="")


async def victim_files(log_id: str, search_id: Optional[str] = None,
                       client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    """The files of one infected computer's stealer log (names and sizes, no contents)."""
    path = f"/service/v2/victims/{_check_id(log_id, 'log ID')}"
    async with (client or _client(40)) as http:
        api = OathNet(http, _key())
        data = await api.call("GET", path, params={"search_id": search_id} if search_id else None)
    if not isinstance(data, dict):
        raise OathNetError("OathNet has no files for this log", 404)
    return {"log_id": data.get("log_id") or log_id, "log_name": data.get("log_name"),
            "tree": data.get("victim_tree") if isinstance(data.get("victim_tree"), dict) else None}


# What a log's file is, by its first bytes (never by its name: the files come from an
# infected computer). Raster images only: an SVG could carry a script.
IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"),
               (b"GIF89a", "image/gif"))
SNIFF_BYTES = 8192
IMAGE_MAX = 20 * 1024 * 1024


def sniff(head: bytes) -> str:
    """"image/png" (or another raster type), "text" or "binary"."""
    for magic, mime in IMAGE_MAGIC:
        if head.startswith(magic):
            return mime
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:2] == b"BM" and len(head) > 10 and head[6:10] == b"\x00\x00\x00\x00":
        return "image/bmp"
    if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return "text"
    if b"\x00" in head:
        return "binary"
    controls = sum(1 for b in head if b < 9 or 13 < b < 32 or b == 127)
    return "binary" if head and controls / len(head) > 0.05 else "text"


def as_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def file_path(log_id: str, file_id: str) -> str:
    return f"/service/v2/victims/{_check_id(log_id, 'log ID')}/files/{_check_id(file_id, 'file ID')}"


def archive_path(log_id: str) -> str:
    """The whole log as a zip."""
    return f"/service/v2/victims/{_check_id(log_id, 'log ID')}/archive"


async def open_stream(path: str, search_id: Optional[str] = None,
                      timeout: float = 300) -> tuple[httpx.Response, httpx.AsyncClient]:
    """OathNet's answer, not read yet (a file, a zip); the caller reads it and closes both."""
    key = _key()
    http = _client(timeout)
    try:
        response = await http.send(http.build_request(
            "GET", api_base() + path, params={"search_id": search_id} if search_id else None,
            headers={"x-api-key": key}), stream=True)
    except httpx.HTTPError as e:
        await http.aclose()
        raise OathNetError(f"OathNet: {describe(e)}") from None
    if response.status_code >= 400:
        await response.aread()
        try:
            body = response.json()
        except ValueError:
            body = None
        await response.aclose()
        await http.aclose()
        if response.status_code == 404:
            raise OathNetError("OathNet has no such file", 404)
        raise OathNetError(_refusal(response.status_code, body))
    return response, http


async def close_stream(response: httpx.Response, http: httpx.AsyncClient) -> None:
    await response.aclose()
    await http.aclose()


async def victim_file(log_id: str, file_id: str, search_id: Optional[str] = None) -> tuple[str, bytes, bool]:
    """One file of a stealer log to show: (kind, content, cut). kind is an image's type
    (content up to IMAGE_MAX), "text" (up to FILE_MAX) or "binary" (no content: it is
    downloaded instead, as is an image too big to show)."""
    response, http = await open_stream(file_path(log_id, file_id), search_id, timeout=60)
    data, kind, limit = bytearray(), None, FILE_MAX
    try:
        async for chunk in response.aiter_bytes():
            data += chunk
            if kind is None and len(data) >= SNIFF_BYTES:
                kind = sniff(bytes(data[:SNIFF_BYTES]))
                if kind == "binary":
                    return kind, b"", False
                limit = IMAGE_MAX if kind.startswith("image/") else FILE_MAX
            if len(data) > limit:
                break
    except httpx.HTTPError as e:
        raise OathNetError(f"OathNet: {describe(e)}") from None
    finally:
        await close_stream(response, http)
    kind = kind or sniff(bytes(data))
    cut = len(data) > limit
    if kind.startswith("image/") and cut:
        return "binary", b"", False      # too big to show: downloaded
    return kind, bytes(data[:limit]), cut
