"""Site icons (favicons) for result cards, fetched once and cached under media/site_icons.

The browser loads them from /api/oi/icon/<domain>, so the icon services only see
which sites appear in results, never the query or the investigation.
"""
import asyncio
import io
import logging
import os
import re
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Optional
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageChops, ImageOps

from utils.files import replace_file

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

SOURCE_SECONDS = 5            # how long one source gets to answer
FAILED_RETRY_SECONDS = 600    # before asking again when the sources couldn't be reached
_downloads = asyncio.Semaphore(12)
_images = ThreadPoolExecutor(max_workers=1, thread_name_prefix="site-icons")

_pending: dict[str, asyncio.Task] = {}
_failed: dict[str, float] = {}      # domain -> when its sources couldn't be reached


@lru_cache(maxsize=1)
def _ssl_context() -> ssl.SSLContext:
    """One for all downloads: making it takes most of the time a client takes to make."""
    return httpx.create_ssl_context()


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
    r, g, b, a = image.split()
    white = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v >= NEAR_WHITE else 0)
    clear = a.point(lambda v: 0 if v else 255)
    # One byte a pixel, with a border of zeros around, so the fill needs no bounds checks
    row = w + 2
    grid = bytearray(ImageOps.expand(ImageChops.lighter(white, clear), 1, fill=0).tobytes())
    stack = [row + x for x in range(1, w + 1)] + [h * row + x for x in range(1, w + 1)]
    stack += [y * row + 1 for y in range(1, h + 1)] + [y * row + w for y in range(1, h + 1)]
    while stack:
        at = stack.pop()
        if grid[at] == 255:
            grid[at] = 1
            stack += (at + 1, at - 1, at + row, at - row)
    filled = Image.frombytes("L", (row, h + 2), bytes(grid)).crop((1, 1, w + 1, h + 1))
    image.putalpha(ImageChops.subtract(a, filled.point(lambda v: 255 if v == 1 else 0)))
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
            if min(image.size) < 16 or max(image.size) > MAX_SIDE:
                continue
            image.load()
        except Exception:  # noqa: BLE001 - not a readable raster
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
    replace_file(path + ".part", path)
    return path


def _mark_missing(domain: str) -> None:
    with open(os.path.join(ICON_DIR, domain + ".missing"), "w", encoding="utf-8"):
        pass
    return None


def _store_best(domain: str, candidates: list[bytes]) -> Optional[str]:
    png = _best_png(candidates)
    return _save(domain, ".png", png) if png else None


async def _ask(client: httpx.AsyncClient, url: str) -> tuple[Optional[httpx.Response], bool]:
    """(the answer, whether the source failed: unreachable, too slow, or refusing for now)."""
    try:
        response = await asyncio.wait_for(client.get(url), SOURCE_SECONDS)
    except (httpx.HTTPError, asyncio.TimeoutError):
        return None, True
    return response, response.status_code == 429 or response.status_code >= 500


async def _download(domain: str) -> Optional[str]:
    os.makedirs(ICON_DIR, exist_ok=True)
    async with _downloads, httpx.AsyncClient(timeout=SOURCE_SECONDS, follow_redirects=True,
                                             verify=_ssl_context()) as client:
        # Google decides whether the site has a favicon at all (404 = none; the sharper sources
        # would otherwise cache a generic icon for it) and is one candidate image.
        google, google_failed = await _ask(client, GOOGLE.format(domain=domain))
        if google is not None and google.status_code == 404:
            return _mark_missing(domain)
        crisp = await asyncio.gather(*(_ask(client, source.format(domain=domain)) for source in CRISP))
    # Candidates in preference order (crisp first), then pick the best transparent PNG.
    answers = [response for response, _ in crisp] + [google]
    candidates = [data for data in (_usable(r) for r in answers if r is not None) if data]
    # Off the event loop, one at a time: clearing a background is plain Python work, and
    # every page waits while the loop does it
    path = await asyncio.get_running_loop().run_in_executor(_images, _store_best, domain, candidates)
    if path:
        return path
    if google_failed or any(failed for _, failed in crisp):
        _failed[domain] = time.monotonic()      # no connection, say: not the same as having no icon
        return None
    return _mark_missing(domain)


async def _fetch(domain: str) -> Optional[str]:
    try:
        return await _download(domain)
    except Exception:
        logger.exception("Icon download failed for %s", domain)
        _failed[domain] = time.monotonic()
        return None
    finally:
        _pending.pop(domain, None)


def _look(domain: str) -> tuple[Optional[str], Optional[asyncio.Task]]:
    """(the cached icon's path, the download under way if there is no answer yet, started here)."""
    found = domain_from_url(domain)
    if not found:
        return None, None
    domain = ICON_DOMAINS.get(found, found)
    path, missing = _cached(domain)
    if path or missing:
        return path, None
    if domain not in _pending:
        if time.monotonic() - _failed.get(domain, -FAILED_RETRY_SECONDS) < FAILED_RETRY_SECONDS:
            return None, None
        _pending[domain] = asyncio.ensure_future(_fetch(domain))
    return None, _pending[domain]


def _with_type(path: Optional[str]) -> Optional[tuple[str, str]]:
    return (path, ICON_TYPES[os.path.splitext(path)[1]]) if path else None


def icon_now(domain: str) -> tuple[Optional[tuple[str, str]], bool]:
    """((path, media type) if the icon is cached, whether it is being downloaded). Never waits:
    a browser opens six connections to the toolkit, and icons that hold them keep every page
    and lookup waiting."""
    path, task = _look(domain)
    return _with_type(path), task is not None


async def get_icon(domain: str) -> Optional[tuple[str, str]]:
    """(path, media type) of the site's icon, or None if it has none; waits for the download."""
    path, task = _look(domain)
    if task is not None:
        path = await asyncio.shield(task)
    return _with_type(path)
