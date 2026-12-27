"""A web page kept as proof: opened in a headless browser with nothing of the operator's in it (no
cookies, no sign-ins). Its files, each with its SHA-256 (taken when the file is stored):

    page.png       its picture
    source.html    what the server sent, byte for byte (unpacked)
    page.html      the page as it was after its scripts ran
    page.mhtml     an archive of it with its images
    capture.json   how it was collected: addresses, redirects, the server's headers and
                   certificate, when it was opened and read (UTC), the browser, the other files' hashes

The page is asked from this computer's own address. Nothing on this computer or its network is
opened, nor a page that leads there (utils/public_hosts.py)."""
import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from services.samsung_browser import browser_binary
from utils.public_hosts import NotPublic, check_public, public_proxy
from utils.version import clock_synchronized, toolkit_version

MAX_HEIGHT = 12_000         # pixels of a page that never ends
MAX_ARCHIVE = 25 * 1024 * 1024
TIMEOUT = 60
SETTLE = 2.5                # seconds for what a page draws once it is loaded
SOURCE = "Saved page"       # the source of its result, by which saved pages are told from other files
_one_at_a_time: dict[asyncio.AbstractEventLoop, asyncio.Semaphore] = {}


class CaptureError(RuntimeError):
    pass


def page_key(url: str) -> str:
    """The same page written two ways has one key ("https://GitHub.com/jdoe/"); pageKey in lib/proof.js."""
    try:
        parts = urlsplit(url.strip())
        port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    except ValueError:
        return url.strip()
    return f"{(parts.hostname or '').lower()}{port}{parts.path.rstrip('/')}" + (f"?{parts.query}" if parts.query else "") \
        + (f"#{parts.fragment}" if parts.fragment else "")


async def _source(response) -> Optional[bytes]:
    """What the server sent; None when the browser no longer has it."""
    from playwright.async_api import Error
    try:
        body = await asyncio.wait_for(response.body(), 10)
    except (Error, asyncio.TimeoutError):
        return None
    return body if body and len(body) <= MAX_ARCHIVE else None


async def _answer(response) -> dict[str, Any]:
    """The server's answer, and the redirects before it (oldest first)."""
    from playwright.async_api import Error
    redirects, request = [], response.request.redirected_from
    try:
        while request:
            earlier = await request.response()
            redirects.insert(0, {"url": request.url, "status": earlier.status if earlier else None})
            request = request.redirected_from
        headers = await response.headers_array()
        certificate = await response.security_details()
    except Error:
        headers, certificate = [], None
    return {"status": response.status, "redirects": redirects, "headers": headers, "certificate": certificate or None}


async def capture(url: str) -> dict[str, Any]:
    """{"url" (where it ended), "asked", "title", "status", "at", "browser", "files": [(name, bytes)],
    "left_out": what could not be kept, in words}"""
    try:
        await check_public(url)
    except NotPublic as e:
        raise CaptureError(f"{e}. Only public web pages can be saved.") from e
    binary = browser_binary()
    if binary is None:
        raise CaptureError("No Chrome or Chromium on this computer: it is needed to save a page")
    limit = _one_at_a_time.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(2))
    async with limit:
        try:
            return await asyncio.wait_for(_open(url, binary), TIMEOUT)
        except asyncio.TimeoutError as e:
            raise CaptureError("The page took too long to open") from e


async def _open(url: str, binary: str) -> dict[str, Any]:
    from playwright.async_api import Error, async_playwright
    # Everything the page asks for goes through the proxy, which connects to the address it
    # checked: the browser's own lookup could answer differently (DNS rebinding)
    async with public_proxy() as proxy, async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                executable_path=binary, headless=True,
                proxy={"server": proxy, "bypass": "<-loopback>"},      # localhost through it too
                args=["--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
        except Error as e:
            raise CaptureError("The browser didn't start") from e
        try:
            context = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-US",
                                                service_workers="block", accept_downloads=False)
            page = await context.new_page()
            hosts: dict[str, bool] = {}
            inside: list[str] = []
            checks: set[asyncio.Task] = set()

            async def allowed(address: str) -> bool:
                host = urlsplit(address).netloc
                if host not in hosts:
                    try:
                        await check_public(address)
                        hosts[host] = True
                    except NotPublic:
                        hosts[host] = False
                return hosts[host]

            async def guard(route) -> None:
                if await allowed(route.request.url):
                    await route.continue_()
                else:
                    await route.abort()

            async def look_at(request) -> None:
                if request.url.startswith(("http:", "https:")) and not await allowed(request.url):
                    inside.append(request.url)

            def followed(request) -> None:      # redirects don't pass through guard
                if request.redirected_from:
                    task = asyncio.create_task(look_at(request))
                    checks.add(task)
                    task.add_done_callback(checks.discard)
            await context.route(re.compile(r"^https?://"), guard)
            page.on("request", followed)
            at = datetime.now(timezone.utc)
            try:
                response = await page.goto(url, wait_until="load", timeout=35_000)
            except Error as e:
                if "Timeout" not in str(e):
                    raise CaptureError("The page couldn't be opened") from e
                response = None     # still loading something: what is there is kept
            await asyncio.sleep(SETTLE)
            if checks:
                await asyncio.gather(*checks)
            if inside or not page.url.startswith(("http:", "https:")) or not await allowed(page.url):
                raise CaptureError("The page leads to an address on this computer or its network")
            try:
                title = (await page.title()).strip()
                html = await page.content()
                height = await page.evaluate("Math.max(document.documentElement.scrollHeight, 900)")
                tall = height > MAX_HEIGHT
                await page.set_viewport_size({"width": 1280, "height": min(int(height), MAX_HEIGHT)})
                await asyncio.sleep(0.6)    # pictures that load once they are in view
                picture = await page.screenshot(type="png", animations="disabled", timeout=20_000)
                source = await _source(response) if response else None
                answer = await _answer(response) if response else {}
                files = [("page.png", picture), ("page.html", html.encode("utf-8"))]
                left_out = []
                if source is not None:
                    files.insert(1, ("source.html", source))
                else:
                    left_out.append("what the server sent (source.html)")
                session = await context.new_cdp_session(page)
                archive = (await session.send("Page.captureSnapshot", {"format": "mhtml"})).get("data") or ""
                if archive and len(archive) <= MAX_ARCHIVE:
                    files.append(("page.mhtml", archive.encode("utf-8")))
                else:
                    left_out.append(f"the archive with its images ({len(archive) // 2 ** 20} MB, more than {MAX_ARCHIVE // 2 ** 20})"
                                    if archive else "the archive with its images")
                size = {"width": 1280, "height": min(int(height), MAX_HEIGHT)}
                about = {"asked": url, "url": page.url, "title": title, "opened_at": at.isoformat(timespec="milliseconds"),
                         "read_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **answer,
                         "browser": f"Chromium {browser.version}", "user_agent": await page.evaluate("navigator.userAgent"),
                         "window": size, "picture_has_whole_page": not tall, "signed_in": False, "left_out": left_out,
                         "toolkit": toolkit_version(), "clock_synchronized": clock_synchronized(),
                         "sha256": {name: hashlib.sha256(content).hexdigest() for name, content in files}}
                files.append(("capture.json", json.dumps(about, indent=2, ensure_ascii=False).encode("utf-8")))
            except Error as e:
                raise CaptureError("The page couldn't be read") from e
            return {"asked": url, "url": page.url, "title": title, "status": response.status if response else None, "at": at,
                    "browser": f"Chromium {browser.version}", "cut": tall, "files": files, "left_out": left_out}
        finally:
            await browser.close()
