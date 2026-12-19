"""Site icons (favicons) for result cards, fetched once and cached under media/site_icons.

The browser loads them from /api/oi/icon/<domain>, so the icon services only see
which sites appear in results, never the query or the investigation.
"""
import asyncio
import io
import logging
import os
import re
import time
from typing import Optional
from urllib.parse import urlparse

import httpx
from PIL import Image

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

# Account hosts can have no favicon of their own. Use the brand's icon for both
# current results and saved results, before consulting any cached missing marker.
ICON_DOMAINS = {
    "account.samsung.com": "samsung.com",
    "accounts.samsung.com": "samsung.com",
}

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


NEAR_WHITE = 238          # a pixel this bright on every channel counts as background
MAX_SIDE = 512            # don't process icons larger than this


def _usable(response) -> Optional[bytes]:
    """The icon bytes if the answer is a real icon we can store, else None."""
    ext = _extension(response.headers.get("content-type", ""))
    if response.status_code == 200 and ext and 0 < len(response.content) <= MAX_ICON_BYTES:
        return response.content
    return None


def _flood_white(image: "Image.Image") -> "Image.Image":
    """Make the white background transparent: clear white pixels reachable from the four edges,
    so a logo on a white card loses its backdrop but white inside the logo stays."""
    image = image.convert("RGBA")
    w, h = image.size
    px = image.load()
    stack = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)]
    stack += [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    seen = set()
    while stack:
        x, y = stack.pop()
        if (x, y) in seen or not (0 <= x < w and 0 <= y < h):
            continue
        seen.add((x, y))
        r, g, b, a = px[x, y]
        if a == 0 or (r >= NEAR_WHITE and g >= NEAR_WHITE and b >= NEAR_WHITE):
            px[x, y] = (r, g, b, 0)
            stack += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return image


def _transparent(image: "Image.Image") -> bool:
    alpha = image.convert("RGBA").getchannel("A")
    return alpha.getextrema()[0] < 250


def _best_png(candidates: list[bytes]) -> Optional[bytes]:
    """The best icon as a transparent PNG: a source that is already transparent (the largest one),
    else the most-preferred source with its white background flooded away. ``candidates`` is in
    preference order; a vector (SVG) is returned as-is (already scalable and usually transparent)."""
    loaded = []
    for data in candidates:
        if data[:5] == b"<?xml" or data[:4] == b"<svg" or b"<svg" in data[:200]:
            return data
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception:  # noqa: BLE001 - not a readable raster
            continue
        if min(image.size) < 16 or max(image.size) > MAX_SIDE:
            continue
        loaded.append(image.convert("RGBA"))
    if not loaded:
        return None
    transparent = [im for im in loaded if _transparent(im)]
    chosen = max(transparent, key=lambda im: min(im.size)) if transparent else _flood_white(loaded[0])
    out = io.BytesIO()
    chosen.save(out, "PNG")
    return out.getvalue()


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
        # would otherwise cache a generic icon for it) and is one candidate image.
        google = None
        try:
            response = await client.get(GOOGLE.format(domain=domain))
            if response.status_code == 404:
                return _mark_missing(domain)
            google = _usable(response)
        except httpx.HTTPError:
            pass
        # Candidates in preference order (crisp first), then pick the best transparent PNG.
        candidates = []
        for source in CRISP:
            try:
                data = _usable(await client.get(source.format(domain=domain)))
            except httpx.HTTPError:
                continue
            if data:
                candidates.append(data)
        if google:
            candidates.append(google)
        png = _best_png(candidates)
        if png:
            return _save(domain, ".png", png)
    return _mark_missing(domain)


async def get_icon(domain: str) -> Optional[tuple[str, str]]:
    """(path, media type) of the site's icon, or None if it has none."""
    found = domain_from_url(domain)
    if not found:
        return None
    domain = ICON_DOMAINS.get(found, found)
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
