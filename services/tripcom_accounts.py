"""Whether a Trip.com account signs in with an address, from the sign-in box's own identifier
step (``getLoginTypesByLoginName``): registered, how it signs in, or that it is free.

Trip.com's bot defence ("whaleguard") turns the call down (HTTP 430) for a headless browser,
patchright included, so it needs a real, headed Chrome - on a private Xvfb display this starts
and stops itself, never the app's own display or the operator's desktop. Nothing is sent to the
address - this is only the identifier step, before any password or code.
"""
import asyncio
import json
import shutil
import weakref
from contextlib import suppress
from typing import Any, Optional

from services.email_accounts.base import NOT_REGISTERED, REGISTERED, SKIPPED, Answer
from services.mailbox_service import CheckError
from services.proxy_pool import pool
from utils.xvfb import private_display

PAGE = "https://us.trip.com/"
EMAIL_FIELD = 'input[placeholder="Please enter an email address"]'
ENDPOINT = "getLoginTypesByLoginName"
# one browser at a time, for each running loop
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def read(body: str) -> Answer:
    try:
        data = json.loads(body)
    except ValueError:
        raise CheckError("Trip.com's sign-in box gave an answer that could not be read") from None
    code = data.get("returnCode")
    if code == 0 and data.get("loginTypeList"):
        return Answer(REGISTERED, details={"Signs in with": data["loginTypeList"]})
    if data.get("registerTypeList"):
        return Answer(NOT_REGISTERED)
    raise CheckError(f"Trip.com's sign-in box answered returnCode {code}, not seen before")


def _proxy(url: Optional[str]) -> Any:
    from services.bbc_accounts import browser_proxy
    return browser_proxy(url)


async def _ask(email: str, proxy: Optional[str]) -> str:
    """The identifier step's own response body, from a headed Chrome on a private Xvfb display."""
    from patchright.async_api import async_playwright

    binary = next((path for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
                   if (path := shutil.which(name))), None)
    if not binary:
        raise FileNotFoundError("chrome")
    async with private_display() as display:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                executable_path=binary, headless=False, proxy=_proxy(proxy), env={"DISPLAY": display})
            try:
                page = await (await browser.new_context(locale="en-US")).new_page()
                found: list[Any] = []
                page.on("response", lambda r: found.append(r) if ENDPOINT in r.url else None)
                await page.goto(PAGE, wait_until="domcontentloaded", timeout=30_000)
                await asyncio.sleep(3)
                await page.locator("text=Sign in").first.click(timeout=15_000)
                await page.locator(EMAIL_FIELD).first.wait_for(state="visible", timeout=15_000)
                await page.fill(EMAIL_FIELD, email, timeout=10_000)
                await page.get_by_role("button", name="Continue").first.click(timeout=10_000)
                for _ in range(120):
                    if found:
                        return await found[0].text()
                    await asyncio.sleep(0.25)
                raise CheckError("Trip.com's sign-in box never answered the identifier step")
            finally:
                with suppress(Exception):
                    await browser.close()


async def lookup(email: str, _http: Any) -> Answer:
    try:
        from patchright.async_api import Error as BrowserError
    except ImportError:
        return Answer(SKIPPED, "Install the patchright dependency to ask Trip.com")
    async with _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        try:
            return read(await _ask(email.strip(), pool.pick() if pool.enabled() else None))
        except FileNotFoundError:
            return Answer(SKIPPED, "Install Chrome or Chromium to ask Trip.com")
        except BrowserError:
            raise CheckError("Trip.com's sign-in box could not be opened in the browser") from None
