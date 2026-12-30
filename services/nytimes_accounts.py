"""Whether an address has a New York Times account, from the sign-in page's own first step.

DataDome guards the page and its call: plain requests get 403 whatever their fingerprint. A
real Chrome with the GPU on a private display passes its device check from this computer's own
address; through proxies it is mostly asked to solve a puzzle, so one proxy is only the second
try. Codes and links are separate calls that are never made.
"""
import asyncio
import json
import shutil
import tempfile
import weakref
from contextlib import suppress
from typing import Any, Optional

from services.email_accounts.base import NOT_REGISTERED, REGISTERED, SKIPPED, Answer, _detail
from services.mailbox_service import CheckError
from services.proxy_pool import pool
from utils.xvfb import XvfbUnavailable, private_display

PAGE = ("https://myaccount.nytimes.com/auth/enter-email?response_type=cookie&client_id=lgcl"
        "&redirect_uri=https%3A%2F%2Fwww.nytimes.com%2F")
ENDPOINT = "authorize-email/check"
EMAIL_FIELD = "input[name=email]"
GPU = ["--enable-gpu", "--ignore-gpu-blocklist", "--use-gl=angle", "--use-angle=gl-egl"]
REGISTERED_STEPS = ("show-login", "show-login-with-password-only", "show-new-regilite", "show-welcome-back",
                    "show-locked-account")
# one browser at a time, for each running loop
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


class Challenged(Exception):
    """DataDome kept the page from coming up."""


def read(body: str) -> Answer:
    try:
        data = json.loads(body)
        step = data["data"]["further_action"]
    except (ValueError, KeyError, TypeError):
        raise CheckError("The New York Times' sign-in gave an answer that could not be read") from None
    if step == "show-register":
        return Answer(NOT_REGISTERED)
    if step in REGISTERED_STEPS:
        return Answer(REGISTERED, details={"Signs in with": _detail(data, "data.further_action|methods")})
    raise CheckError(f"The New York Times' sign-in answered {str(step)[:60]}, not seen before")


async def _ask(email: str, proxy: Optional[str]) -> str:
    from patchright.async_api import async_playwright

    from services.bbc_accounts import browser_proxy

    binary = next((path for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
                   if (path := shutil.which(name))), None)
    if not binary:
        raise FileNotFoundError("chrome")
    async with private_display() as display, async_playwright() as playwright:
        with tempfile.TemporaryDirectory(prefix="nyt-", ignore_cleanup_errors=True) as profile:
            context = await playwright.chromium.launch_persistent_context(
                profile, executable_path=binary, headless=False, no_viewport=True, args=GPU,
                proxy=browser_proxy(proxy), env={"DISPLAY": display})
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(PAGE, wait_until="domcontentloaded", timeout=30_000)
                field = page.locator(EMAIL_FIELD)
                for _ in range(60):     # the device check reloads the page once it passes
                    if await field.count():
                        break
                    await asyncio.sleep(0.25)
                else:
                    raise Challenged
                async with page.expect_response(lambda r: ENDPOINT in r.url, timeout=20_000) as answered:
                    await field.press_sequentially(email, delay=40)
                    await page.keyboard.press("Enter")
                response = await answered.value
                if response.status != 200:
                    raise Challenged
                return await response.text()
            finally:
                with suppress(Exception):
                    await context.close()


async def lookup(email: str, _http: Any = None) -> Answer:
    try:
        from patchright.async_api import Error as BrowserError
    except ImportError:
        return Answer(SKIPPED, "Install the patchright dependency to ask The New York Times")
    async with _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        ways = [None] + ([pool.pick()] if pool.enabled() else [])
        for proxy in ways:
            try:
                return read(await _ask(email.strip(), proxy))
            except FileNotFoundError:
                return Answer(SKIPPED, "Install Chrome or Chromium to ask The New York Times")
            except XvfbUnavailable:
                return Answer(SKIPPED, "Install Xvfb to ask The New York Times")
            except (BrowserError, Challenged):
                continue
        raise CheckError("The New York Times' bot check didn't let the browser through this time")
