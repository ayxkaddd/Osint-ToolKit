"""Who shared a link, or who owns what it points to.

Many sites put the sharer into the link they hand out, or show the owner to anyone who
opens it. The methods are the ones ShareTrace (github.com/loaded/sharetrace, fork
github.com/soxoj/sharetrace, GPL-3.0) collected, written again here from what each site
answers; none of its code is used.

- TikTok short links (vm./vt.tiktok.com, tiktok.com/t/): the page the link opens names the
  account that shared it (``shareUser``), the sharer's country, device and app, and when.
- Instagram posts and reels with their ``igsh`` code: the page names who shared it.
- Pinterest (pin.it): the short link's invite code names who sent the pin.
- Substack links with ``?r=``: the person whose referral it is.
- Suno (suno.com/s/): the share code names who shared the song.
- Reddit share links (/r/<sub>/s/<token>): the post's author (the token says nothing of the sharer).
- Discord invites: who made the invite. Discord message links: the dates of their IDs.
- Telegram invites made before 2021 (t.me/joinchat/...): the creator's user ID, in the link
  itself. Private channel message links: the channel's ID. Public t.me/<name>: the preview page.
- Shared ChatGPT, Claude and Perplexity chats: who shared them.
- OneDrive/SharePoint personal links: the owner's work address, in the link itself.
- Google Docs, Sheets, Slides, Drawings, Forms, Drive files and folders, Apps Script,
  Jamboard, My Maps: the owner's name, address and Google ID (Drive's own API, with the key
  the Drive website uses; the method first published by xeuledoc).
- Notion public pages: the people who edited them (names, addresses, photos).
- GitHub and GitLab commits: the author's name and address (the commit's .patch).
- Profiles (GitHub, GitLab, Hugging Face, YouTube, LinkedIn, TikTok): what the profile shows,
  and for GitHub the addresses of the account's recent public commits.

Requests go through utils.browser_client (Chrome's fingerprint, the proxy pool).

Run from the command line:
    python -m services.share_links check URL [URL ...]
"""
import asyncio
import base64
import json
import re
import sys
import time
from datetime import datetime, timezone
from email.utils import parseaddr
from html import unescape
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit

from services.entities import make_entity, norm_share_link, telegram_invite
from utils.browser_client import BrowserClient, RequestError
from utils.config import get_setting

MOBILE_UA = ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/143.0.0.0 Mobile Safari/537.36")
DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/143.0.0.0 Safari/537.36")
LANGUAGE = {"Accept-Language": "en-US,en;q=0.9"}
# The key the Drive website itself sends (public, in its pages)
DRIVE_KEY = "AIzaSyC1eQ1xj69IdTMeii5r7brs3R90eck-m7k"
DRIVE_FIELDS = ("alternateLink,title,mimeType,createdDate,modifiedDate,"
                "permissions(id,name,emailAddress,domain,role,additionalRoles,photoLink,type,withLink)")
NOTION_API = "https://www.notion.so/api/v3"
DISCORD_EPOCH = 1420070400000
MAX_HOPS = 5
MANY_AT_ONCE = 4
UUID = r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"


class ShareLinkError(Exception):
    """The link could not be read; the message says why, in a few words."""


class _Ask:
    """The client for a lookup, and one that doesn't follow redirects (made when first needed),
    for links whose next address is the answer."""

    def __init__(self, client, hops=None):
        self.client = client
        self._hops = hops
        self._own = None

    async def get(self, url: str, what: str, headers: Optional[dict] = None):
        return await self.request("GET", url, what, headers=headers)

    async def request(self, method: str, url: str, what: str, **kwargs):
        try:
            return await self.client.request(method, url, **kwargs)
        except RequestError as e:
            raise ShareLinkError(f"{what} did not answer ({e})") from None

    async def location(self, url: str, what: str, headers: Optional[dict] = None) -> Optional[str]:
        """Where ``url`` sends a visitor, or None when it doesn't redirect."""
        if self._hops is None:
            self._hops = self._own = BrowserClient(timeout=15, follow_redirects=False)
        try:
            response = await self._hops.get(url, headers=headers)
        except RequestError as e:
            raise ShareLinkError(f"{what} did not answer ({e})") from None
        if response.status_code not in (301, 302, 303, 307, 308):
            return None
        target = response.headers.get("location")
        return urljoin(url, target) if target else None

    async def close(self):
        if self._own is not None:
            await self._own.aclose()


def _json(response) -> Any:
    try:
        return json.loads(response.text)
    except ValueError:
        return None


def _clean(value: Any) -> Optional[str]:
    text = unescape(str(value)).strip() if value is not None else ""
    return text or None


def _utc(seconds: Any) -> Optional[str]:
    try:
        return datetime.fromtimestamp(float(seconds), timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _iso(value: Any) -> Optional[str]:
    """An ISO time as "YYYY-MM-DD HH:MM:SS UTC"."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return text[:40]
    if moment.tzinfo:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC")


def snowflake_time(snowflake: Any) -> Optional[str]:
    """When a Discord ID was made (its first 42 bits are milliseconds since 2015)."""
    try:
        return _utc(((int(snowflake) >> 22) + DISCORD_EPOCH) / 1000)
    except (TypeError, ValueError):
        return None


def country(code: Any) -> Optional[str]:
    """A country's name from its two-letter code (the code when unknown)."""
    text = str(code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", text):
        return _clean(code)
    try:
        from phonenumbers.geocoder import _region_display_name
        return _region_display_name(text, "en") or text
    except Exception:  # noqa: BLE001 - a private helper of phonenumbers; the code will do
        return text


def _meta(html: str, prop: str) -> Optional[str]:
    match = (re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']*)["\']', html)
             or re.search(rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']', html))
    return _clean(match.group(1)) if match else None


def _object_after(text: str, start: int) -> Optional[Any]:
    """The JSON object or array that begins at or after ``start`` (counting brackets)."""
    begin = min((i for i in (text.find("{", start), text.find("[", start)) if i >= 0), default=-1)
    if begin < 0:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text, begin)
    except ValueError:
        return None
    return value


def _blob(html: str, marker: str) -> Optional[Any]:
    at = html.find(marker)
    return _object_after(html, at + len(marker)) if at >= 0 else None


def _count(text: Any) -> Optional[int]:
    """"9.73M", "1,234", "12 345" as a number."""
    raw = re.sub(r"(?<=\d)[\s ,](?=\d)", "", str(text or "").strip())
    match = re.match(r"(\d+(?:\.\d+)?)\s*([KMB])?", raw, re.I)
    if not match:
        return None
    return int(float(match.group(1)) * {"K": 1e3, "M": 1e6, "B": 1e9}.get((match.group(2) or "").upper(), 1))


# ---------------------------------------------------------------------------
# Readers: (link, ask) -> the reading
# ---------------------------------------------------------------------------
async def _tiktok_share(link: str, ask: _Ask) -> dict:
    opened = await ask.get(link, "TikTok")
    path = urlsplit(opened.url or link).path
    if not re.fullmatch(r"/@[A-Za-z0-9._]+(?:/(?:video|photo)/\d+)?/?", path):
        raise ShareLinkError("The link no longer opens a video or a profile (deleted, or a dead link)")
    page = await ask.get(opened.url, "TikTok", headers={"User-Agent": MOBILE_UA, **LANGUAGE})
    html = page.text
    match = re.search(r'"webapp\.reflow\.global\.shareUser"\s*:', html)
    data = _object_after(html, match.end()) if match else None
    sharer = data.get("shareUser") if isinstance(data, dict) else None
    if not isinstance(sharer, dict) or not sharer.get("uniqueId"):
        reading = _tiktok_author(html)
        if reading:
            return {**reading, "note": "TikTok didn't say who shared it: this is the post's author"}
        raise ShareLinkError("TikTok's page didn't say who shared the link (it may be too old)")

    def field(name: str) -> Optional[str]:
        found = re.search(rf'"{name}"\s*:\s*"([^"]+)"', html)
        return found.group(1) if found else None

    stamp = field("timestamp")
    shared = _utc(stamp) if stamp and stamp.isdigit() else None
    return {**_tiktok_user(sharer), "relation": "shared the link", "date": shared,
            "details": {"Country": country(field("share_region")), "Device": field("utm_medium"),
                        "Shared through": field("utm_source"), "Shared": shared,
                        "Followers": sharer.get("followerCount"), "Following": sharer.get("followingCount"),
                        "Videos": sharer.get("videoCount"), "Likes": sharer.get("heartCount"),
                        "Private account": sharer.get("privateAccount"), "Messages open": sharer.get("dmAvailable")}}


def _tiktok_user(user: dict) -> dict:
    username = _clean(user.get("uniqueId"))
    return {"site": "TikTok", "username": username, "user_id": _clean(user.get("id")),
            "name": _clean(user.get("nickname")), "bio": _clean(user.get("signature")),
            "avatar_url": _clean(str(user.get("avatarLarger") or "").replace("\\u002F", "/")),
            "profile_url": f"https://www.tiktok.com/@{username}" if username else None,
            "country": country(user.get("region")) if user.get("region") else None}


def _tiktok_author(html: str) -> Optional[dict]:
    """The account of a profile or video page (``__UNIVERSAL_DATA_FOR_REHYDRATION__``)."""
    match = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    try:
        scope = (json.loads(match.group(1)) if match else {}).get("__DEFAULT_SCOPE__") or {}
    except ValueError:
        return None
    for key, where in (("webapp.user-detail", ("userInfo", "user", "stats")),
                       ("webapp.video-detail", ("itemInfo", "author", "authorStats"))):
        detail = scope.get(key)
        if not isinstance(detail, dict):
            continue
        holder = detail.get(where[0]) or {}
        if key == "webapp.video-detail":
            holder = holder.get("itemStruct") or {}
        user, stats = holder.get(where[1]) or {}, holder.get(where[2]) or {}
        if isinstance(user, dict) and user.get("uniqueId"):
            return {**_tiktok_user(user), "relation": "the account",
                    "details": {"Followers": stats.get("followerCount"), "Following": stats.get("followingCount"),
                                "Videos": stats.get("videoCount"), "Likes": stats.get("heartCount") or stats.get("heart"),
                                "Private account": user.get("privateAccount")}}
    return None


async def _tiktok_page(link: str, ask: _Ask) -> dict:
    page = await ask.get(link, "TikTok", headers=LANGUAGE)
    reading = _tiktok_author(page.text)
    if not reading:
        raise ShareLinkError("TikTok's page didn't show the account")
    return reading


async def _instagram(link: str, ask: _Ask) -> dict:
    page = await ask.get(link, "Instagram", headers={"User-Agent": MOBILE_UA, **LANGUAGE})
    user = None
    for key in ("user_for_shid_logged_out", "sharer"):
        match = re.search(rf'"{key}"\s*:\s*(\{{[^{{}}]*\}})', page.text)
        if match:
            try:
                user = json.loads(match.group(1))
                break
            except ValueError:
                continue
    if not isinstance(user, dict) or not user.get("username"):
        raise ShareLinkError("Instagram's page didn't say who shared it (share codes stop working after a few days)")
    username = _clean(user.get("username"))
    return {"site": "Instagram", "relation": "shared the link", "username": username, "user_id": _clean(user.get("id")),
            "name": _clean(user.get("full_name")), "avatar_url": _clean(unquote(str(user.get("profile_pic_url") or ""))),
            "profile_url": f"https://www.instagram.com/{username}/"}


async def _pinterest(link: str, ask: _Ask) -> dict:
    code = urlsplit(link).path.strip("/")
    target = await ask.location(f"https://api.pinterest.com/url_shortener/{code}/redirect/", "Pinterest")
    invite = re.search(r"invite_code=([A-Za-z0-9]+)", target or "")
    if not invite:
        raise ShareLinkError("This pin.it link has no invite code: it doesn't say who sent it")
    pin = re.search(r"/pin/(\d+)", target or "")
    source = f"/pin/{pin.group(1) if pin else '0'}/sent/?invite_code={invite.group(1)}"
    query = {"source_url": source, "_": str(int(time.time() * 1000)),
             "data": json.dumps({"options": {"invite_code": invite.group(1), "field_set_key": "default"}, "context": {}})}
    response = await ask.get(f"https://www.pinterest.com/resource/InviteCodeMetadataResource/get/?{urlencode(query)}",
                             "Pinterest", headers={"Accept": "application/json, text/javascript, */*, q=0.01",
                                                   "X-Requested-With": "XMLHttpRequest", "X-Pinterest-AppState": "active",
                                                   "X-Pinterest-Source-Url": source,
                                                   "X-Pinterest-PWS-Handler": "www/pin/[id]/sent.js",
                                                   "Referer": "https://www.pinterest.com/"})
    body = _json(response) or {}
    sender = (((body.get("resource_response") or {}).get("data") or {}).get("sender")) if isinstance(body, dict) else None
    if not isinstance(sender, dict) or not sender.get("username"):
        raise ShareLinkError("Pinterest didn't say who sent the pin")
    username = _clean(sender.get("username"))
    return {"site": "Pinterest", "relation": "shared the link", "username": username, "user_id": _clean(sender.get("id")),
            "name": _clean(sender.get("full_name")), "avatar_url": _clean(sender.get("image_large_url")),
            "profile_url": f"https://www.pinterest.com/{username}/"}


async def _substack(link: str, ask: _Ask) -> dict:
    page = await ask.get(link, "Substack", headers=LANGUAGE)
    match = re.search(r'window\._preloads\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', page.text)
    try:
        data = json.loads(json.loads(match.group(1))) if match else None
    except ValueError:
        data = None
    user = data.get("referringUser") if isinstance(data, dict) else None
    if not isinstance(user, dict) or not (user.get("handle") or user.get("name")):
        raise ShareLinkError("Substack's page didn't name whose referral link it is")
    handle = _clean(user.get("handle"))
    return {"site": "Substack", "relation": "shared the link", "username": handle, "user_id": _clean(user.get("id")),
            "name": _clean(user.get("name")), "bio": _clean(user.get("bio")), "avatar_url": _clean(user.get("photo_url")),
            "profile_url": f"https://substack.com/@{handle}" if handle else None,
            "details": {"Earlier name": user.get("previous_name"), "Profile made": _iso(user.get("profile_set_up_at")),
                        "App installed": _iso(user.get("reader_installed_at"))}}


async def _suno(link: str, ask: _Ask) -> dict:
    code = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]
    token = base64.b64encode(json.dumps({"timestamp": int(time.time() * 1000)}).encode()).decode()
    response = await ask.get(f"https://studio-api.prod.suno.com/api/share/code/{code}", "Suno",
                             headers={"Accept": "*/*", "Origin": "https://suno.com", "Referer": "https://suno.com/",
                                      "browser-token": json.dumps({"token": token})})
    body = _json(response)
    if not isinstance(body, dict) or not body.get("success") or not body.get("sharer_handle"):
        raise ShareLinkError("Suno didn't say who shared the song")
    handle = _clean(body.get("sharer_handle"))
    return {"site": "Suno", "relation": "shared the link", "username": handle,
            "name": _clean(body.get("sharer_display_name")), "avatar_url": _clean(body.get("sharer_avatar_url")),
            "profile_url": f"https://suno.com/@{handle}"}


async def _reddit(link: str, ask: _Ask) -> dict:
    current, post = link, None
    for _ in range(MAX_HOPS):
        current = await ask.location(current, "Reddit")
        if not current:
            break
        if re.search(r"reddit\.com/r/[A-Za-z0-9_]+/comments/[A-Za-z0-9]+", current):
            parts = urlsplit(current)
            post = f"https://www.reddit.com{parts.path.rstrip('/')}"
            break
    if not post:
        raise ShareLinkError("The share link didn't lead to a Reddit post")
    body = _json(await ask.get(f"{post}.json", "Reddit"))
    try:
        data = body[0]["data"]["children"][0]["data"]
    except (TypeError, LookupError):
        raise ShareLinkError("Reddit's answer about the post couldn't be read") from None
    author = _clean(data.get("author"))
    if not author or author == "[deleted]":
        raise ShareLinkError("The post's author deleted their account")
    return {"site": "Reddit", "relation": "posted it", "username": author,
            "profile_url": f"https://www.reddit.com/user/{author}",
            "note": "Reddit's share token doesn't say who shared it: this is the post's author",
            "date": _utc(data.get("created_utc")),
            "details": {"Subreddit": data.get("subreddit"), "Post": data.get("title"), "Post link": post}}


async def _discord_invite(link: str, ask: _Ask) -> dict:
    code = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]
    response = await ask.get(f"https://discord.com/api/v9/invites/{code}?with_counts=true", "Discord")
    body = _json(response)
    if response.status_code == 404:
        raise ShareLinkError("Discord says this invite doesn't exist or has expired")
    if not isinstance(body, dict) or response.status_code != 200:
        raise ShareLinkError(f"Discord answered HTTP {response.status_code}")
    guild = body.get("guild") or {}
    server = {"Server": guild.get("name"), "Server ID": guild.get("id"), "Server made": snowflake_time(guild.get("id")),
              "Members": body.get("approximate_member_count"), "Channel": (body.get("channel") or {}).get("name"),
              "Expires": _iso(body.get("expires_at"))}
    inviter = body.get("inviter")
    if not isinstance(inviter, dict) or not inviter.get("id"):
        raise ShareLinkError(f"The invite doesn't name who made it (a server's own link)"
                             f"{': ' + str(guild.get('name')) if guild.get('name') else ''}")
    user_id, avatar = str(inviter["id"]), inviter.get("avatar")
    return {"site": "Discord", "relation": "made the invite", "username": _clean(inviter.get("username")),
            "user_id": user_id, "name": _clean(inviter.get("global_name")),
            "avatar_url": f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.{'gif' if str(avatar).startswith('a_') else 'png'}"
            if avatar else None,
            "details": {"Account made": snowflake_time(user_id), **server}}


def _discord_channel(link: str) -> dict:
    match = re.search(r"discord(?:app)?\.com/channels/(@me|\d+)/(\d+)(?:/(\d+))?", link)
    if not match:
        raise ShareLinkError("Not a Discord message or channel link")
    guild, channel, message = match.groups()
    return {"site": "Discord", "relation": "decoded",
            "note": "A message link doesn't say who wrote it: these are the dates its IDs hold",
            "details": {"Kind": "Direct message" if guild == "@me" else ("Server message" if message else "Server channel"),
                        "Server ID": None if guild == "@me" else guild,
                        "Server made": None if guild == "@me" else snowflake_time(guild),
                        "Channel ID": channel, "Channel made": snowflake_time(channel),
                        "Message ID": message, "Message sent": snowflake_time(message) if message else None}}


async def _telegram(link: str, ask: _Ask) -> dict:
    path = urlsplit(link).path.strip("/")
    invite = re.fullmatch(r"(?:joinchat/|\+)([A-Za-z0-9_-]+)", path)
    if invite:
        decoded = telegram_invite(invite.group(1))
        if not decoded:
            raise ShareLinkError("A newer invite link: its code is random and doesn't name who made it")
        creator, chat = decoded
        details = {"Chat ID": chat, "As a channel or supergroup": f"-100{chat}"}
        if not creator:
            return {"site": "Telegram", "relation": "decoded", "details": details,
                    "note": "The link has no creator in it (a channel's own link)"}
        return {"site": "Telegram", "relation": "made the invite", "user_id": str(creator), "details": details,
                "note": "From the link itself: Telegram links made before 2021 hold their creator's user ID"}
    private = re.fullmatch(r"c/(\d+)(?:/(\d+))?", path)
    if private:
        return {"site": "Telegram", "relation": "decoded", "note": "A private channel: only members can open it",
                "details": {"Channel ID": f"-100{private.group(1)}", "Message ID": private.group(2)}}
    name = re.match(r"(?:s/)?([A-Za-z0-9_]{4,32})", path)
    if not name:
        raise ShareLinkError("Not a Telegram link this can read")
    page = await ask.get(f"https://t.me/s/{name.group(1)}", "Telegram", headers=LANGUAGE)
    html = page.text
    subscribers = re.search(r'<span class="counter_value">([^<]+)</span>\s*<span class="counter_type">subscribers?</span>', html)
    avatar = _meta(html, "og:image")
    reading = {"site": "Telegram", "relation": "the account", "username": name.group(1),
               "name": _meta(html, "og:title"), "bio": _meta(html, "og:description"),
               "avatar_url": None if not avatar or avatar.endswith("t_logo.png") else avatar,
               "profile_url": f"https://t.me/{name.group(1)}",
               "details": {"Subscribers": _count(subscribers.group(1)) if subscribers else None}}
    if not (reading["name"] or reading["details"]["Subscribers"]):
        raise ShareLinkError("Telegram shows no public page for this name")
    return reading


async def _chatgpt(link: str, ask: _Ask) -> dict:
    page = await ask.get(link, "ChatGPT", headers=LANGUAGE)
    shared = re.search(r"Shared by (.+?) via ChatGPT", _meta(page.text, "og:description") or "")
    if not shared:
        raise ShareLinkError("The chat doesn't say who shared it (anonymous, or removed)")
    return {"site": "ChatGPT", "relation": "shared the chat", "name": _clean(shared.group(1)),
            "details": {"Chat": _meta(page.text, "og:title")}}


async def _claude(link: str, ask: _Ask) -> dict:
    share = re.search(UUID, link)
    response = await ask.get(f"https://claude.ai/api/chat_snapshots/{share.group(0)}", "Claude",
                             headers={"Accept": "application/json"})
    body = _json(response)
    creator = body.get("creator") if isinstance(body, dict) else None
    if not isinstance(creator, dict) or not creator.get("full_name"):
        if response.status_code in (403, 503) and "<html" in response.text[:500].lower():
            raise ShareLinkError("Claude's site asked for a browser check: try again later")
        raise ShareLinkError("The chat doesn't say who shared it (removed, or not shared)")
    return {"site": "Claude", "relation": "shared the chat", "name": _clean(creator.get("full_name")),
            "user_id": _clean(creator.get("uuid")), "date": _iso(body.get("created_at")),
            "details": {"Chat": body.get("snapshot_name") or body.get("name")}}


async def _perplexity(link: str, ask: _Ask) -> dict:
    slug = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]
    # the headers ShareTrace sends, which Perplexity answers
    response = await ask.get(f"https://www.perplexity.ai/rest/thread/{slug}", "Perplexity",
                             headers={"Accept": "application/json", **LANGUAGE, "Cache-Control": "no-cache",
                                      "Pragma": "no-cache", "User-Agent": DESKTOP_UA})
    if response.status_code == 403:
        raise ShareLinkError("Perplexity asked for a browser check: try again later")
    body = _json(response)
    entries = body.get("entries") if isinstance(body, dict) and body.get("status") == "success" else None
    entry = entries[0] if isinstance(entries, list) and entries and isinstance(entries[0], dict) else None
    if not entry or not (entry.get("author_username") or entry.get("author_id")):
        raise ShareLinkError("The thread doesn't say who made it (private, or removed)")
    username = _clean(entry.get("author_username"))
    return {"site": "Perplexity", "relation": "shared the chat", "username": username,
            "user_id": _clean(entry.get("author_id")), "avatar_url": _clean(entry.get("author_image")),
            "date": _iso(entry.get("updated_datetime") or entry.get("entry_created_datetime")),
            "details": {"Question": entry.get("query_str")}}


# Second-level names a domain can end in (contoso.co.uk), and Microsoft's own tenant domain
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu", "or", "ne", "onmicrosoft"}


def sharepoint_owner(link: str) -> Optional[str]:
    """The owner's address in a OneDrive for work link: /personal/jane_doe_contoso_com/ is
    jane.doe@contoso.com (the address's dots and @ written as _). Where the @ was is not in
    the link: the domain is taken to be the last two parts (three for contoso.co.uk and
    contoso.onmicrosoft.com)."""
    match = re.search(r"/personal/([A-Za-z0-9_.-]+)", link)
    parts = [p for p in match.group(1).split("_") if p] if match else []
    size = 3 if len(parts) >= 4 and parts[-2].lower() in SECOND_LEVEL else 2
    if len(parts) <= size:
        return None
    return f"{'.'.join(parts[:-size])}@{'.'.join(parts[-size:])}".lower()


def _sharepoint(link: str) -> dict:
    email = sharepoint_owner(link)
    if not email:
        raise ShareLinkError("The link doesn't hold its owner's address")
    return {"site": "OneDrive", "relation": "owns the file", "email": email,
            "note": "From the link itself: OneDrive for work links hold their owner's address (with _ for its dots "
                    "and @, so where the @ goes is a guess when the name has more parts)"}


def drive_id(link: str) -> Optional[str]:
    for pattern in (r"/d/([A-Za-z0-9_-]{25,})", r"/folders/([A-Za-z0-9_-]{25,})", r"[?&](?:mid|id)=([A-Za-z0-9_-]{25,})"):
        match = re.search(pattern, link)
        if match:
            return match.group(1)
    return None


async def _google(link: str, ask: _Ask) -> dict:
    file_id = drive_id(link)
    if not file_id:
        raise ShareLinkError("The link doesn't hold a Google file ID")
    url = (f"https://clients6.google.com/drive/v2beta/files/{file_id}?"
           + urlencode({"fields": DRIVE_FIELDS, "supportsTeamDrives": "true", "key": DRIVE_KEY}))
    for attempt in range(4):
        response = await ask.get(url, "Google Drive", headers={"X-Origin": "https://drive.google.com"})
        text = response.text
        if response.status_code == 429 or "ateLimitExceeded" in text or response.status_code >= 500:
            await asyncio.sleep(0.5 * 2 ** attempt)
            continue
        break
    else:
        raise ShareLinkError("Google is limiting requests: try again in a minute")
    if response.status_code == 404:
        raise ShareLinkError("Google says the file doesn't exist or isn't shared with everyone who has the link")
    if response.status_code in (401, 403):
        raise ShareLinkError("Google refused the Drive website's key (it may have changed)")
    body = _json(response)
    if not isinstance(body, dict):
        raise ShareLinkError(f"Google Drive answered HTTP {response.status_code}")
    owner, public = None, []
    for permission in body.get("permissions") or []:
        if not isinstance(permission, dict):
            continue
        if permission.get("id") in ("anyoneWithLink", "anyone") or permission.get("type") == "anyone":
            public += [permission.get("role")] + list(permission.get("additionalRoles") or [])
        elif permission.get("role") == "owner" and owner is None:
            owner = permission
    others = [{"name": _clean(p.get("name")), "email": _clean(p.get("emailAddress")), "role": p.get("role")}
              for p in body.get("permissions") or []
              if isinstance(p, dict) and p is not owner and p.get("emailAddress")]
    document = {"File": body.get("title"), "Kind": str(body.get("mimeType") or "").rsplit(".", 1)[-1] or None,
                "Made": _iso(body.get("createdDate")), "Last changed": _iso(body.get("modifiedDate")),
                "Anyone with the link can": ", ".join(sorted({r for r in public if r})) or None}
    if not owner or not (owner.get("emailAddress") or owner.get("name")):
        raise ShareLinkError("The file is shared, but Google doesn't show its owner (a shared drive's, or hidden)")
    return {"site": "Google", "relation": "owns the file", "name": _clean(owner.get("name")),
            "email": _clean(owner.get("emailAddress")), "user_id": _clean(owner.get("id")),
            "avatar_url": _clean(owner.get("photoLink")), "date": _iso(body.get("createdDate")),
            "details": document, "others": others[:20]}


async def _notion(link: str, ask: _Ask) -> dict:
    path = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1].replace("-", "")
    found = re.search(r"[a-f0-9]{32}$", path)
    page_id = None
    if found:
        h = found.group(0)
        page_id = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
    else:
        page = await ask.get(link, "Notion")
        match = re.search(rf'"pageId"\s*:\s*"({UUID})"', page.text)
        page_id = match.group(1) if match else None
    if not page_id:
        raise ShareLinkError("The link doesn't hold a Notion page ID")

    async def post(endpoint: str, payload: dict) -> Any:
        body = None
        for _ in range(3):  # its public API answers a 502 now and then
            body = _json(await ask.request("POST", f"{NOTION_API}/{endpoint}", "Notion", json=payload))
            if isinstance(body, dict) and not body.get("errorId"):
                return body
        return body

    space = await post("getPublicPageData", {"blockId": page_id})
    if not isinstance(space, dict) or space.get("errorId") or not space.get("spaceId"):
        raise ShareLinkError("The page isn't public, or doesn't exist")
    chunk = await post("loadPageChunk", {"pageId": page_id, "limit": 100, "cursor": {"stack": []},
                                         "chunkNumber": 0, "verticalColumns": False})
    text = json.dumps(chunk or {})
    ids = list(dict.fromkeys(re.findall(rf'"(?:created_by_id|last_edited_by_id|block_locked_by|user_id)"\s*:\s*"({UUID})"', text)))
    people = []
    if ids:
        records = await post("syncRecordValuesMain", {"requests": [
            {"pointer": {"table": "notion_user", "id": uid, "spaceId": ""}, "version": -1} for uid in ids[:50]]})
        users = (((records or {}).get("recordMap") or {}).get("notion_user") or {}) if isinstance(records, dict) else {}
        for uid in ids:
            value = ((users.get(uid) or {}).get("value") or {})
            value = value.get("value", value) if isinstance(value, dict) else {}
            name = _clean(value.get("name")) or _clean(" ".join(filter(None, [value.get("given_name"), value.get("family_name")])))
            if name or value.get("email"):
                people.append({"name": name, "email": _clean(value.get("email")), "user_id": uid,
                               "avatar_url": _clean(value.get("profile_photo"))})
    workspace = {"Workspace": space.get("spaceName"), "Workspace address": space.get("spaceDomain"),
                 "Workspace ID": space.get("spaceId")}
    if not people:
        return {"site": "Notion", "relation": "decoded", "details": workspace,
                "note": "The page doesn't show who edited it"}
    first = people[0]
    return {"site": "Notion", "relation": "edited the page", "name": first["name"], "email": first["email"],
            "user_id": first["user_id"], "avatar_url": first["avatar_url"], "details": workspace,
            "others": [{k: v for k, v in p.items() if k != "avatar_url"} for p in people[1:20]]}


def _patch_author(text: str) -> Optional[tuple[str, str]]:
    for line in text[:8192].splitlines():
        if line.startswith("From: "):
            name, email = parseaddr(line[6:])
            if "@" in email:
                return name.strip(), email.strip()
    return None


async def _commit(link: str, ask: _Ask) -> dict:
    gitlab = "gitlab.com" in link
    match = (re.search(r"gitlab\.com/((?:[^/]+/)+?[^/]+)/-/commit/([0-9a-f]{7,40})", link) if gitlab
             else re.search(r"github\.com/([^/]+/[^/]+)/(?:commit|pull/\d+/commits)/([0-9a-f]{7,40})", link))
    if not match:
        raise ShareLinkError("Not a commit link")
    project, sha = match.groups()
    site = "GitLab" if gitlab else "GitHub"
    if not gitlab:
        reading = await _github_commit(project, sha, ask)
        if reading:
            return reading
    url = f"https://gitlab.com/{project}/-/commit/{sha}.patch" if gitlab else f"https://github.com/{project}/commit/{sha}.patch"
    response = await ask.get(url, site)
    if response.status_code == 404:
        raise ShareLinkError("The commit doesn't exist, or its repository is private")
    if response.status_code == 429:
        raise ShareLinkError(f"{site} is limiting requests: try again later")
    author = _patch_author(response.text) if response.status_code == 200 else None
    if not author:
        raise ShareLinkError(f"{site} answered HTTP {response.status_code}" if response.status_code != 200
                             else "The commit's patch has no author line")
    name, email = author
    date = re.search(r"^Date: (.+)$", response.text[:8192], re.M)
    noreply = email.endswith(("users.noreply.github.com", "users.noreply.gitlab.com"))
    return {"site": site, "relation": "wrote the commit", "name": name or None, "email": email,
            "username": email.split("@")[0].split("+")[-1] if noreply else None,
            "date": _clean(date.group(1)) if date else None,
            "note": f"{site}'s private address: it names the account, not a mailbox" if noreply else None,
            "details": {"Repository": project, "Commit": sha}}


def _github_headers() -> dict:
    token = get_setting("GITHUB_TOKEN")
    return {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {})}


async def _github_commit(project: str, sha: str, ask: _Ask) -> Optional[dict]:
    """A GitHub commit's author from GitHub's API (also the account it is linked to); None
    when the API doesn't answer (its limit without a token: the commit's .patch is read then)."""
    response = await ask.get(f"https://api.github.com/repos/{project}/commits/{sha}", "GitHub", headers=_github_headers())
    if response.status_code in (404, 422):
        raise ShareLinkError("The commit doesn't exist, or its repository is private")
    body = _json(response)
    author = ((body.get("commit") or {}).get("author") or {}) if isinstance(body, dict) else {}
    if response.status_code != 200 or not author.get("email"):
        return None
    email = str(author["email"])
    account = body.get("author") if isinstance(body.get("author"), dict) else {}
    noreply = email.endswith("users.noreply.github.com")
    return {"site": "GitHub", "relation": "wrote the commit", "name": _clean(author.get("name")), "email": email,
            "username": _clean(account.get("login")) or (email.split("@")[0].split("+")[-1] if noreply else None),
            "avatar_url": _clean(account.get("avatar_url")), "date": _iso(author.get("date")),
            "profile_url": _clean(account.get("html_url")),
            "note": "GitHub's private address: it names the account, not a mailbox" if noreply else None,
            "details": {"Repository": project, "Commit": sha,
                        "Message": str((body.get("commit") or {}).get("message") or "").split("\n")[0][:200] or None}}


async def _github_profile(link: str, ask: _Ask) -> dict:
    user = re.match(r"https?://(?:www\.)?github\.com/([A-Za-z0-9-]{1,39})", link).group(1)
    response = await ask.get(f"https://api.github.com/users/{user}/events/public?per_page=100", "GitHub",
                             headers=_github_headers())
    if response.status_code == 404:
        raise ShareLinkError("GitHub has no such account")
    if response.status_code in (403, 429):
        raise ShareLinkError("GitHub's limit for requests without a token is reached (60 an hour): "
                             "add GITHUB_TOKEN in Settings or try later")
    events = _json(response)
    if not isinstance(events, list):
        raise ShareLinkError(f"GitHub answered HTTP {response.status_code}")
    seen: dict[str, str] = {}
    for event in events:
        if isinstance(event, dict) and event.get("type") == "PushEvent":
            for commit in (event.get("payload") or {}).get("commits") or []:
                author = (commit.get("author") or {}) if isinstance(commit, dict) else {}
                if author.get("email") and author["email"] not in seen:
                    seen[author["email"]] = author.get("name") or ""
    real = [{"email": e, "name": n or None} for e, n in seen.items() if not e.endswith("users.noreply.github.com")]
    return {"site": "GitHub", "relation": "the account", "username": user, "profile_url": f"https://github.com/{user}",
            "email": real[0]["email"] if real else None, "name": real[0]["name"] if real else None,
            "others": real[1:20],
            "note": None if real else "No address in the account's recent public commits (the last 90 days)",
            "details": {"Private addresses": [e for e in seen if e.endswith("users.noreply.github.com")][:5]}}


async def _gitlab_profile(link: str, ask: _Ask) -> dict:
    user = urlsplit(link).path.strip("/").split("/")[0]
    found = _json(await ask.get(f"https://gitlab.com/api/v4/users?username={user}", "GitLab"))
    if not isinstance(found, list) or not found or not isinstance(found[0], dict):
        raise ShareLinkError("GitLab has no such account")
    detail = _json(await ask.get(f"https://gitlab.com/api/v4/users/{found[0].get('id')}", "GitLab"))
    detail = detail if isinstance(detail, dict) else found[0]
    return {"site": "GitLab", "relation": "the account", "username": _clean(detail.get("username")) or user,
            "user_id": _clean(detail.get("id")), "name": _clean(detail.get("name")), "email": _clean(detail.get("public_email")),
            "bio": _clean(detail.get("bio")), "avatar_url": _clean(detail.get("avatar_url")),
            "profile_url": _clean(detail.get("web_url")) or f"https://gitlab.com/{user}",
            "date": _iso(detail.get("created_at")),
            "details": {"Location": detail.get("location"), "Company": detail.get("organization"),
                        "Website": detail.get("website_url"), "Joined": _iso(detail.get("created_at"))}}


async def _huggingface(link: str, ask: _Ask) -> dict:
    user = urlsplit(link).path.strip("/").split("/")[0]
    response = await ask.get(f"https://huggingface.co/api/users/{user}/overview", "Hugging Face")
    body = _json(response)
    if response.status_code == 404 or not isinstance(body, dict):
        raise ShareLinkError("Hugging Face has no such user (an organisation, or the link isn't a profile)")
    name = _clean(body.get("user")) or user
    return {"site": "Hugging Face", "relation": "the account", "username": name, "name": _clean(body.get("fullname")),
            "avatar_url": _clean(body.get("avatarUrl")), "profile_url": f"https://huggingface.co/{name}",
            "date": _iso(body.get("createdAt")),
            "details": {"Followers": body.get("numFollowers"), "Organisations":
                        [o.get("name") for o in body.get("orgs") or [] if isinstance(o, dict) and o.get("name")],
                        "Joined": _iso(body.get("createdAt"))}}


YOUTUBE_HEADERS = {**LANGUAGE, "Cookie": "CONSENT=YES+cb.20210328-17-p0.en+FX+000; SOCS=CAI"}


async def _youtube(link: str, ask: _Ask) -> dict:
    parts = urlsplit(link)
    video = (parse_qs(parts.query).get("v") or [None])[0] if parts.path == "/watch" else None
    short = re.match(r"/(?:shorts|live|embed)/([A-Za-z0-9_-]{11})", parts.path)
    video = video or (short.group(1) if short else None)
    if (parts.hostname or "").endswith("youtu.be"):
        video = parts.path.strip("/")[:11]
    if video:
        page = await ask.get(f"https://www.youtube.com/watch?v={video}", "YouTube", headers=YOUTUBE_HEADERS)
        player = _blob(page.text, "ytInitialPlayerResponse = ") or {}
        info = player.get("videoDetails") or {} if isinstance(player, dict) else {}
        micro = ((player.get("microformat") or {}).get("playerMicroformatRenderer") or {}) if isinstance(player, dict) else {}
        if not info.get("channelId"):
            raise ShareLinkError("YouTube didn't show the video (removed, private or age-restricted)")
        shared = next((k for k in ("si", "sl", "is") if k in parse_qs(parts.query)), None)
        handle = re.search(r"/@([A-Za-z0-9._-]+)", str(micro.get("ownerProfileUrl") or ""))
        return {"site": "YouTube", "relation": "posted it", "name": _clean(info.get("author")),
                "username": handle.group(1) if handle else None, "user_id": info["channelId"],
                "profile_url": f"https://www.youtube.com/channel/{info['channelId']}",
                "date": _clean(micro.get("publishDate")),
                "note": "The link's share code (si=) doesn't say who shared it" if shared else None,
                "details": {"Video": info.get("title"), "Views": info.get("viewCount"),
                            "Published": _clean(micro.get("publishDate"))}}
    handle = re.match(r"/(@[A-Za-z0-9._-]+|channel/UC[A-Za-z0-9_-]{22})", parts.path)
    if not handle:
        raise ShareLinkError("Not a YouTube video or channel link")
    page = await ask.get(f"https://www.youtube.com/{handle.group(1)}/about", "YouTube", headers=YOUTUBE_HEADERS)
    data = _blob(page.text, "ytInitialData = ") or {}
    meta = ((data.get("metadata") or {}).get("channelMetadataRenderer") or {}) if isinstance(data, dict) else {}
    if not meta.get("externalId"):
        raise ShareLinkError("YouTube didn't show the channel")
    about = {}

    def find(value: Any):
        if isinstance(value, dict):
            if "aboutChannelViewModel" in value:
                about.update(value["aboutChannelViewModel"])
                return
            for v in value.values():
                find(v)
        elif isinstance(value, list):
            for v in value:
                find(v)

    find(data)
    joined = ((about.get("joinedDateText") or {}).get("content") or "").removeprefix("Joined ")
    links = [((item.get("channelExternalLinkViewModel") or {}).get("link") or {}).get("content")
             for item in about.get("links") or [] if isinstance(item, dict)]
    vanity = re.search(r"/@([A-Za-z0-9._-]+)", str(meta.get("vanityChannelUrl") or ""))
    return {"site": "YouTube", "relation": "the account", "user_id": meta["externalId"], "name": _clean(meta.get("title")),
            "username": vanity.group(1) if vanity else None, "bio": _clean(meta.get("description")),
            "avatar_url": _clean(((meta.get("avatar") or {}).get("thumbnails") or [{}])[-1].get("url")),
            "profile_url": f"https://www.youtube.com/channel/{meta['externalId']}",
            "country": _clean(about.get("country")),
            "details": {"Joined": joined or None, "Subscribers": about.get("subscriberCountText"),
                        "Views": about.get("viewCountText"), "Videos": about.get("videoCountText"),
                        "Links": [x for x in links if x][:10]}}


async def _linkedin(link: str, ask: _Ask) -> dict:
    match = re.search(r"linkedin\.com/(in|posts|pulse)/([A-Za-z0-9_%-]+)", link)
    url = f"https://www.linkedin.com/{match.group(1)}/{match.group(2)}"
    response = await ask.get(url, "LinkedIn", headers=LANGUAGE)
    html = response.text
    blocked = ShareLinkError("LinkedIn refused the request (it blocks visitors who aren't signed in): try later")
    if response.status_code in (403, 429, 999) or "authwall" in html.lower():
        raise blocked
    ld = re.search(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.+?)</script>', html, re.S | re.I)
    try:
        data = json.loads(ld.group(1)) if ld else {}
    except ValueError:
        data = {}
    author = (data.get("author") or data.get("creator")) if isinstance(data, dict) else None
    author = author[0] if isinstance(author, list) and author else author
    if isinstance(author, dict) and author.get("name"):
        image = author.get("image")
        return {"site": "LinkedIn", "relation": "posted it" if match.group(1) != "in" else "the account",
                "name": _clean(author.get("name")), "profile_url": _clean(author.get("url")),
                "avatar_url": _clean(image.get("url") if isinstance(image, dict) else image),
                "date": _iso(data.get("datePublished")), "details": {"Post": data.get("headline")}}
    title = _meta(html, "og:title")
    if not title:
        raise blocked
    title = re.sub(r"\s*\|\s*LinkedIn\s*$", "", title)
    name, _, headline = title.partition(" - ")
    return {"site": "LinkedIn", "relation": "the account", "name": name.strip(), "profile_url": url,
            "avatar_url": _meta(html, "og:image"), "details": {"Headline": headline.strip() or None}}


async def _google_short(link: str, ask: _Ask) -> dict:
    current = link
    for _ in range(MAX_HOPS):
        target = await ask.location(current, "Google")
        if not target:
            break
        current = target
        if "share.google" not in current:
            break
    if current == link or site_of(current) in (None, "google_short"):
        raise ShareLinkError(f"The short link opens {urlsplit(current).hostname or 'a page'}, which this can't read")
    return {**await _read(current, ask), "opened": current}


# The links this reads: (pattern, site, reader); the first that matches reads it
READERS: list[tuple[re.Pattern, str]] = [(re.compile(p, re.I), s) for p, s in (
    (r"^https?://(?:vm|vt)\.tiktok\.com/|^https?://(?:www\.|m\.)?tiktok\.com/t/", "tiktok_share"),
    (r"^https?://(?:www\.|m\.)?tiktok\.com/@[A-Za-z0-9._]+", "tiktok"),
    (r"^https?://(?:www\.)?instagram\.com/(?:p|reels?)/", "instagram"),
    (r"^https?://pin\.it/[A-Za-z0-9]+", "pinterest"),
    (r"^https?://(?:[a-z0-9-]+\.)?substack\.com/.*[?&]r=", "substack"),
    (r"^https?://suno\.com/s/", "suno"),
    (r"^https?://(?:www\.|old\.)?reddit\.com/r/[A-Za-z0-9_]+/s/", "reddit"),
    (r"^https?://(?:discord\.gg/|(?:www\.)?discord(?:app)?\.com/invite/)", "discord"),
    (r"^https?://(?:www\.)?discord(?:app)?\.com/channels/", "discord_channel"),
    (r"^https?://(?:t|telegram)\.me/", "telegram"),
    (r"^https?://(?:chatgpt\.com|chat\.openai\.com)/share/", "chatgpt"),
    (rf"^https?://claude\.ai/share/{UUID}", "claude"),
    (r"^https?://(?:www\.)?perplexity\.ai/search/", "perplexity"),
    (r"^https?://[a-z0-9-]+-my\.sharepoint\.com/:[a-z]:/g/personal/", "sharepoint"),
    (r"^https?://(?:docs|drive|script|jamboard)\.google\.com/|^https?://(?:www\.)?google\.com/maps/d/", "google"),
    (r"^https?://(?:share\.google/|(?:www\.)?google\.com/share\.google)", "google_short"),
    (r"^https?://(?:www\.)?notion\.so/|^https?://[a-z0-9-]+\.notion\.site", "notion"),
    (r"^https?://(?:www\.)?(?:github|gitlab)\.com/.+/(?:commit|pull/\d+/commits)/[0-9a-f]{7,40}", "commit"),
    (r"^https?://(?:www\.)?github\.com/[A-Za-z0-9-]{1,39}(?:/[A-Za-z0-9._-]+)?/?(?:[?#].*)?$", "github"),
    (r"^https?://(?:www\.)?gitlab\.com/[A-Za-z0-9][A-Za-z0-9._-]*/?$", "gitlab"),
    (r"^https?://(?:www\.)?huggingface\.co/[A-Za-z0-9][A-Za-z0-9._-]*(?:/[^/?#]+)?/?(?:[?#].*)?$", "huggingface"),
    (r"^https?://(?:youtu\.be/[A-Za-z0-9_-]{11}|(?:www\.|m\.)?youtube\.com/(?:watch\?|shorts/|live/|embed/|@|channel/UC))", "youtube"),
    (r"^https?://(?:[a-z]{2,3}\.|www\.)?linkedin\.com/(?:in|posts|pulse)/", "linkedin"),
)]
# GitHub, GitLab and Hugging Face pages that aren't anyone's profile
NOT_PROFILES = {"explore", "users", "help", "admin", "api", "dashboard", "profile", "groups", "projects", "search",
                "public", "snippets", "settings", "login", "join", "new", "pricing", "docs", "blog", "spaces",
                "datasets", "models", "tasks", "chat", "features", "topics", "trending", "marketplace", "orgs",
                "organizations", "sponsors", "about", "enterprise", "collections", "notifications", "pulls", "issues"}
SITE_NAMES = {"tiktok_share": "TikTok", "tiktok": "TikTok", "instagram": "Instagram", "pinterest": "Pinterest",
              "substack": "Substack", "suno": "Suno", "reddit": "Reddit", "discord": "Discord",
              "discord_channel": "Discord", "telegram": "Telegram", "chatgpt": "ChatGPT", "claude": "Claude",
              "perplexity": "Perplexity", "sharepoint": "OneDrive", "google": "Google", "google_short": "Google",
              "notion": "Notion", "commit": "Commit", "github": "GitHub", "gitlab": "GitLab",
              "huggingface": "Hugging Face", "youtube": "YouTube", "linkedin": "LinkedIn"}


def normalize(link: str) -> str:
    text = str(link or "").strip().rstrip(".,;:!?)]}'\"")
    return text if re.match(r"^https?://", text, re.I) else f"https://{text}"


def site_name(link: str) -> str:
    site = site_of(link) or ""
    if site == "commit":
        return "GitLab" if "gitlab.com" in link.lower() else "GitHub"
    return SITE_NAMES.get(site, "Link")


def canonical(link: str) -> str:
    """The link as an identifier (a share link cut to the part that says what it is)."""
    return norm_share_link(link) or normalize(link)


def site_of(link: str) -> Optional[str]:
    """Which reader reads this link (None: none of them)."""
    link = normalize(link)
    for pattern, site in READERS:
        if pattern.search(link):
            if site in ("github", "gitlab", "huggingface") \
                    and urlsplit(link).path.strip("/").split("/")[0].lower() in NOT_PROFILES:
                return None
            return site
    return None


async def _read(link: str, ask: _Ask) -> dict:
    site = site_of(link)
    if site is None:
        raise ShareLinkError("Not a link this can read")
    offline = {"discord_channel": _discord_channel, "sharepoint": _sharepoint}
    if site in offline:
        return offline[site](link)
    readers = {"tiktok_share": _tiktok_share, "tiktok": _tiktok_page, "instagram": _instagram,
               "pinterest": _pinterest, "substack": _substack, "suno": _suno, "reddit": _reddit,
               "discord": _discord_invite, "telegram": _telegram, "chatgpt": _chatgpt, "claude": _claude,
               "perplexity": _perplexity, "google": _google, "google_short": _google_short, "notion": _notion,
               "commit": _commit, "github": _github_profile, "gitlab": _gitlab_profile,
               "huggingface": _huggingface, "youtube": _youtube, "linkedin": _linkedin}
    return await readers[site](link, ask)


def reading_entities(reading: dict) -> dict[str, list[str]]:
    """The identifiers a reading names, by type (as ``payment_links.merchant_entities``)."""
    out: dict[str, list[str]] = {}

    def add(kind: str, value: Any):
        entity = make_entity(kind, value, typed=True) if value else None
        if entity and entity.value not in out.setdefault(kind, []):
            out[kind].append(entity.value)

    site = reading.get("site")
    people = [reading] + [o for o in reading.get("others") or [] if isinstance(o, dict)]
    for person in people:
        add("email", person.get("email"))
        add("name", person.get("name") if site in ("Google", "Notion", "GitHub", "GitLab", "Commit", "LinkedIn",
                                                    "ChatGPT", "Claude") else None)
    if site == "Telegram":
        add("telegram_id", reading.get("user_id"))
        add("telegram_username", reading.get("username"))
    elif site == "Google":
        add("gaia_id", reading.get("user_id"))
    elif reading.get("username") and site not in ("YouTube",):
        add("username", reading.get("username"))
    add("url", reading.get("profile_url"))
    return {k: v for k, v in out.items() if v}


def _tidy(reading: dict) -> dict:
    """Empty fields and details left out."""
    details = {k: v for k, v in (reading.get("details") or {}).items() if v not in (None, "", [], False)}
    out = {k: v for k, v in reading.items() if v not in (None, "", [], {}) and k != "details"}
    if details:
        out["details"] = details
    return out


async def lookup(link: str, client, hops=None) -> dict[str, Any]:
    """The saved form of one link's reading: who, how they relate to the link, what else it
    says, and the identifiers. Raises ShareLinkError."""
    link = canonical(link)
    ask = _Ask(client, hops)
    try:
        reading = _tidy(await _read(link, ask))
    finally:
        await ask.close()
    reading.setdefault("site", site_name(link))
    return {"link": link, **reading, "entities": reading_entities(reading)}


async def lookup_many(links: list[str], client, hops=None) -> list[dict[str, Any]]:
    """Each link's reading, or ``{"link", "site", "error"}``; a few at a time, in the given order."""
    limit = asyncio.Semaphore(MANY_AT_ONCE)

    async def one(link: str) -> dict[str, Any]:
        async with limit:
            try:
                return await lookup(link, client, hops)
            except ShareLinkError as e:
                return {"link": canonical(link), "site": site_name(link), "error": str(e)}

    return list(await asyncio.gather(*(one(link) for link in links)))


async def _cli(args: list[str]) -> None:
    if args[:1] == ["check"] and len(args) > 1:
        async with BrowserClient(timeout=20) as client:
            for row in await lookup_many(args[1:], client):
                print(json.dumps(row, ensure_ascii=False, indent=1))
    else:
        print((__doc__ or "").split("Run from the command line:")[1])


if __name__ == "__main__":
    asyncio.run(_cli(sys.argv[1:]))
