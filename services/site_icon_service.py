"""Site icons (favicons) for result cards, fetched once and cached under media/site_icons.

The browser loads them from /api/oi/icon/<domain>, so the icon services only see
which sites appear in results, never the query or the investigation.
"""
import asyncio
import logging
import os
import re
import time
from typing import Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

ICON_DIR = os.path.join("media", "site_icons")
MAX_ICON_BYTES = 200_000
MISSING_RETRY_SECONDS = 7 * 86400
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
ICON_TYPES = {".png": "image/png", ".ico": "image/x-icon", ".jpg": "image/jpeg",
              ".webp": "image/webp", ".svg": "image/svg+xml"}

# Google's s2 answers 404 for a site with no favicon (icon.horse and DuckDuckGo hand back a generic
# one instead), so it decides whether an icon exists and is the fall-back image. icon.horse serves a
# much sharper icon (up to 256px vs Google's 32-64), so it's preferred once Google says one exists.
GOOGLE = "https://www.google.com/s2/favicons?domain={domain}&sz=128"
CRISP = (
    "https://icon.horse/icon/{domain}",
    "https://icons.duckduckgo.com/ip3/{domain}.ico",
)

_pending: dict = {}


def domain_from_url(url: Optional[str]) -> Optional[str]:
    host = (urlparse(url).hostname or "") if isinstance(url, str) and "://" in url else (url or "")
    host = host.lower().strip(".")
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host if DOMAIN_RE.match(host) else None


def _cached(domain: str) -> tuple[Optional[str], bool]:
    """(path of the cached icon, whether a recent lookup found nothing)."""
    for ext in ICON_TYPES:
        path = os.path.join(ICON_DIR, domain + ext)
        if os.path.isfile(path):
            return path, False
    missing = os.path.join(ICON_DIR, domain + ".missing")
    return None, os.path.isfile(missing) and time.time() - os.path.getmtime(missing) < MISSING_RETRY_SECONDS


def _extension(content_type: str) -> Optional[str]:
    content_type = content_type.split(";")[0].strip().lower()
    return next((ext for ext, kind in ICON_TYPES.items() if kind == content_type or
                 (ext == ".ico" and content_type == "image/vnd.microsoft.icon")), None)


def _usable(response) -> Optional[str]:
    """The file extension if the answer is a real icon we can store, else None."""
    ext = _extension(response.headers.get("content-type", ""))
    if response.status_code == 200 and ext and 0 < len(response.content) <= MAX_ICON_BYTES:
        return ext
    return None


def _save(domain: str, ext: str, content: bytes) -> str:
    path = os.path.join(ICON_DIR, domain + ext)
    with open(path + ".part", "wb") as f:
        f.write(content)
    os.replace(path + ".part", path)
    return path


def _mark_missing(domain: str) -> None:
    with open(os.path.join(ICON_DIR, domain + ".missing"), "w", encoding="utf-8"):
        pass
    return None


async def _download(domain: str) -> Optional[str]:
    os.makedirs(ICON_DIR, exist_ok=True)
    async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
        # Google decides whether the site has a favicon at all (404 = none; the sharper sources
        # would otherwise cache a generic icon for it) and is the fall-back image.
        google = None
        try:
            response = await client.get(GOOGLE.format(domain=domain))
            if response.status_code == 404:
                return _mark_missing(domain)
            ext = _usable(response)
            if ext:
                google = (ext, response.content)
        except httpx.HTTPError:
            pass
        # Prefer a crisp, high-resolution icon.
        for source in CRISP:
            try:
                response = await client.get(source.format(domain=domain))
            except httpx.HTTPError:
                continue
            ext = _usable(response)
            if ext:
                return _save(domain, ext, response.content)
        if google:
            return _save(domain, *google)
    return _mark_missing(domain)


async def get_icon(domain: str) -> Optional[tuple[str, str]]:
    """(path, media type) of the site's icon, or None if it has none."""
    found = domain_from_url(domain)
    if not found:
        return None
    domain = found
    path, missing = _cached(domain)
    if not path and not missing:
        task = _pending.get(domain)
        if task is None:
            task = _pending[domain] = asyncio.ensure_future(_download(domain))
            task.add_done_callback(lambda _: _pending.pop(domain, None))
        try:
            path = await asyncio.shield(task)
        except Exception:
            logger.exception("Icon download failed for %s", domain)
            return None
    if not path:
        return None
    return path, ICON_TYPES[os.path.splitext(path)[1]]
