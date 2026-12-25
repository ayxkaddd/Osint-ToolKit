"""Prints of profile photos: two copies of one picture, resized or compressed again, have nearly
the same print (a difference hash, 128 bits: which of two neighbours is brighter, across and down).
It says "the same picture", not "the same face"."""
import asyncio
import io
import logging
from typing import Optional

import httpx
from PIL import Image, ImageStat

from utils.public_hosts import NotPublic, public_client

logger = logging.getLogger(__name__)
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
PARALLEL = 8
PLAIN = 12          # a picture with less contrast than this (one colour, a letter) says nothing


def photo_print(data: bytes) -> Optional[str]:
    """32 hex digits, or None for what isn't a picture or shows next to nothing."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS or min(image.size) < 32:
                return None
            image.draft("L", (256, 256))
            grey = image.convert("RGBA")
            page = Image.new("RGBA", grey.size, "white")
            page.alpha_composite(grey)
            grey = page.convert("L")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    if ImageStat.Stat(grey).stddev[0] < PLAIN:
        return None
    across, down = grey.resize((9, 8), Image.LANCZOS).tobytes(), grey.resize((8, 9), Image.LANCZOS).tobytes()
    bits = [across[y * 9 + x] < across[y * 9 + x + 1] for y in range(8) for x in range(8)]
    bits += [down[y * 8 + x] < down[(y + 1) * 8 + x] for y in range(8) for x in range(8)]
    if not 16 < sum(bits) < 112:        # a letter on a plain ground, a gradient
        return None
    return f"{int(''.join('1' if b else '0' for b in bits), 2):032x}"


async def _fetch(client: httpx.AsyncClient, url: str) -> Optional[bytes]:
    async with client.stream("GET", url) as response:
        if response.status_code != 200:
            return None
        data = bytearray()
        async for chunk in response.aiter_bytes():
            data += chunk
            if len(data) > MAX_BYTES:
                return None
        return bytes(data)


async def prints(urls: list[str]) -> dict[str, Optional[str]]:
    """{url: print or None}; pictures that couldn't be fetched just now are left out, to try again."""
    found: dict[str, Optional[str]] = {}
    limit = asyncio.Semaphore(PARALLEL)
    async with public_client(timeout=15, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*,*/*;q=0.5"}) as client:
        async def one(url: str) -> None:
            async with limit:
                try:
                    data = await _fetch(client, url)
                except NotPublic:
                    found[url] = None
                    return
                except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
                    logger.info("A profile photo couldn't be read (%s)", type(e).__name__)
                    return
                found[url] = await asyncio.to_thread(photo_print, data) if data else None
        await asyncio.gather(*(one(url) for url in urls))
    return found
