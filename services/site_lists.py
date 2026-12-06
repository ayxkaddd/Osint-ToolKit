"""Maigret's site list, made into sites username search can check beside WhatsMyName's.

Maigret (https://github.com/soxoj/maigret, MIT License, copyright Soxoj) knows about
16,000 sites (December 2026); about 14,700 of them are on domains WhatsMyName doesn't
cover, nearly all small forums and wikis (Discourse, uCoz, XenForo, MediaWiki...). Its
entries are read here into the same shape as WhatsMyName's (``name``, ``uri_check``,
``uri_pretty``, ``cat``, ``known``), with its own way of telling a profile from a missing
one in ``maigret``. None of them is used before the self-test (services/site_health.py)
has seen it find a known account and not find made-up names: unchecked, 1-3 in a hundred
say "found" for any name, and half of them decide by the status code alone.

``tier``: "top" for the sites in the top 100k by traffic, the rest "deep" (only with
Deep search on).
"""
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from utils.config import get_setting
from utils.proxy_transport import proxied_get

logger = logging.getLogger(__name__)

MAIGRET_URL = "https://raw.githubusercontent.com/soxoj/maigret/main/maigret/resources/data.json"
MAIGRET_LOCAL = Path("assets") / "maigret-data.json"
MAX_AGE = 24 * 3600
TOP_RANK = 100_000
ACCOUNT = "{account}"   # where the username goes, as in WhatsMyName's entries

# Maigret's tags -> WhatsMyName's categories (the page groups the accounts by them)
TAG_CATEGORIES = {
    "coding": "coding", "tech": "tech", "gaming": "gaming", "music": "music", "art": "art", "photo": "images",
    "video": "video", "streaming": "video", "blog": "blog", "news": "news", "business": "business",
    "finance": "finance", "crypto": "finance", "shopping": "shopping", "dating": "dating", "medicine": "health",
    "health": "health", "politics": "political", "social": "social", "forum": "social", "discussion": "social",
    "hobby": "hobby", "sport": "hobby", "travel": "hobby", "education": "misc", "wiki": "misc", "nsfw": "xx NSFW xx",
    "porn": "xx NSFW xx",
}

_lock = threading.Lock()
_cache: dict[str, Any] = {"mtime": None, "data": None}


def registrable(url_or_host: str) -> str:
    """example.co.uk / example.com from a URL or host: how a site is matched across lists."""
    text = url_or_host.replace("{account}", "x").replace("{username}", "x")
    host = (urlsplit(text if "//" in text else f"https://{text}").hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    if len(parts) > 2 and parts[-2] in ("co", "com", "org", "net", "ac", "gov", "edu"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def enabled() -> bool:
    """MAIGRET_SITES=false: WhatsMyName's sites only."""
    return (get_setting("MAIGRET_SITES") or "true").strip().lower() not in ("0", "false", "no", "off")


def loaded_at() -> Optional[float]:
    return _cache["mtime"]


def load() -> Optional[dict]:
    """The local copy of Maigret's list (refreshed in the background when over a day old)."""
    try:
        mtime = MAIGRET_LOCAL.stat().st_mtime
    except OSError:
        _refresh_in_background()
        return None
    if time.time() - mtime > MAX_AGE:
        _refresh_in_background()
    if _cache["mtime"] != mtime:
        try:
            _cache.update(mtime=mtime, data=json.loads(MAIGRET_LOCAL.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            logger.warning("Maigret's site list can't be read: %s", e)
            return None
    return _cache["data"]


def _refresh_in_background() -> None:
    if not _lock.acquire(blocking=False):
        return

    def refresh():
        try:
            response = proxied_get(MAIGRET_URL, timeout=30, follow_redirects=True)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data.get("sites"), dict) or len(data["sites"]) < 1000:
                raise ValueError("not Maigret's site list")
            MAIGRET_LOCAL.parent.mkdir(exist_ok=True)
            tmp = MAIGRET_LOCAL.with_suffix(".json.part")
            tmp.write_text(response.text, encoding="utf-8")
            tmp.replace(MAIGRET_LOCAL)
            logger.info("Maigret's site list updated: %d sites", len(data["sites"]))
        except Exception as e:  # noqa: BLE001 - the local copy (or none) stays
            logger.warning("Could not update Maigret's site list (%s)", e)
            try:
                os.utime(MAIGRET_LOCAL)   # don't try again on every search
            except OSError:
                pass
        finally:
            _lock.release()

    threading.Thread(target=refresh, daemon=True).start()


def _fill(template: str, site: dict[str, Any]) -> str:
    return (template.replace("{urlMain}", site.get("urlMain") or "")
            .replace("{urlSubpath}", site.get("urlSubpath") or "")
            .replace("{username}", ACCOUNT))


def convert(data: dict[str, Any], skip_domains: set[str], taken_names: set[str]) -> list[dict[str, Any]]:
    """Maigret's entries as sites: only usable ones on domains not in ``skip_domains``,
    named so no name in ``taken_names`` (WhatsMyName's) is used twice."""
    engines = data.get("engines") or {}
    out, seen = [], set(taken_names)
    for name, entry in (data.get("sites") or {}).items():
        if not isinstance(entry, dict):
            continue
        site = {**((engines.get(entry.get("engine")) or {}).get("site") or {}), **entry}
        if (site.get("disabled") or site.get("activation") or site.get("protocol") or site.get("type")
                or site.get("similarSearch") or str(site.get("requestMethod") or "GET").upper() != "GET"
                or site.get("requestPayload")):
            continue
        check_type = site.get("checkType") or "status_code"
        url = site.get("url") or ""
        if check_type not in ("status_code", "message", "response_url") or "{username}" not in url:
            continue
        pretty = _fill(url, site)
        probe = _fill(site.get("urlProbe") or url, site)
        if not pretty.startswith(("http://", "https://")) or registrable(site.get("urlMain") or pretty) in skip_domains:
            continue
        unique = name if name not in seen else f"{name} (Maigret)"
        seen.add(unique)
        rank = site.get("alexaRank") or 0
        tags = [str(t).lower() for t in site.get("tags") or []]
        out.append({
            "name": unique, "source": "maigret",
            "cat": next((TAG_CATEGORIES[t] for t in tags if t in TAG_CATEGORIES), "misc"),
            "uri_check": probe, "uri_pretty": pretty, "headers": site.get("headers") or {},
            "known": [site["usernameClaimed"]] if site.get("usernameClaimed") else [],
            "tier": "top" if 0 < rank < TOP_RANK else "deep", "rank": rank or None,
            "regex": site.get("regexCheck"),
            "maigret": {
                "check": check_type,
                "presence": [s for s in site.get("presenseStrs") or [] if s],
                "absence": [s for s in site.get("absenceStrs") or [] if s],
                "errors": {k: v for k, v in (site.get("errors") or {}).items() if k},
                "ignore403": bool(site.get("ignore403")),
                "error_url": _fill(site.get("errorUrl") or "", site) or None,
            },
        })
    return out


def username_fits(site: dict[str, Any], username: str) -> bool:
    """Whether the site allows such a username (Maigret's regexCheck): one it doesn't allow
    can't have an account there, and asking only invites a wrong "found"."""
    pattern = site.get("regex")
    if not pattern:
        return True
    try:
        return re.search(pattern, username) is not None
    except re.error:
        return True


def decide(site: dict[str, Any], status: int, text: str, redirected: bool, final_url: str,
           username: str = "") -> tuple[str, str]:
    """("found" | "not_found" | "error", why) for a Maigret site's answer, as Maigret decides
    it, except that an answer that can't be read is an error, never "not found", and that a
    page found by its status code alone must name the username: an error, busy or home page
    answering 200 doesn't (Maigret does the same for names in other alphabets)."""
    rules = site["maigret"]
    for marker, message in rules["errors"].items():
        if marker in text:
            return "error", f"{message} - check it in a browser"
    if status == 429:
        return "error", "Rate limited (HTTP 429) - try again later"
    if status == 401 or (status == 403 and not rules["ignore403"]):
        return "error", f"Access denied (HTTP {status}) - the site blocks automated checks"
    if status >= 500:
        return "error", f"The site had an error (HTTP {status})"
    if rules["error_url"] and final_url.startswith(rules["error_url"]):
        return "not_found", ""
    presence = any(p in text for p in rules["presence"]) if rules["presence"] \
        else not username or username.casefold() in text.casefold()
    check = rules["check"]
    if check == "message":
        if any(a in text for a in rules["absence"]):
            return "not_found", ""
        if not rules["presence"] and status >= 400:
            return "not_found", ""   # Maigret: "found" unless the absence text is there; a 404 page isn't a profile
        return ("found", "") if presence else ("not_found", "")
    if check == "response_url":
        if redirected:
            return "not_found", ""
        return ("found", "") if 200 <= status < 300 and presence else ("not_found", "")
    return ("found", "") if 200 <= status < 300 and presence else ("not_found", "")
