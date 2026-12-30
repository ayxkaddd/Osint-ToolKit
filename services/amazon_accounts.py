"""Whether an Amazon account signs in with an address: the sign-in page's first step (the address
only), which answers with the password page or "Looks like you're new to Amazon" (nothing is made
until that page's button is pressed).

AWS WAF turns the step down (HTTP 405) for plain clients and for a browser that goes straight to
it, so patchright's headless Chrome opens the homepage first. Nothing is sent to the address.
"""
import asyncio
import shutil
import weakref
from contextlib import suppress
from typing import Any, Optional

from services.bbc_accounts import browser_proxy
from services.email_accounts.base import NOT_REGISTERED, REGISTERED, SKIPPED, Answer
from services.mailbox_service import CheckError
from services.proxy_pool import other_addresses

HOME = "https://www.amazon.com/"
NS = "http%3A%2F%2Fspecs.openid.net%2Fauth%2F2.0"
SIGN_IN = (f"https://www.amazon.com/ap/signin?openid.pape.max_auth_age=0&openid.identity={NS}%2Fidentifier_select"
           "&openid.return_to=https%3A%2F%2Fwww.amazon.com%2F&openid.assoc_handle=usflex&openid.mode=checkid_setup"
           f"&openid.claimed_id={NS}%2Fidentifier_select&openid.ns={NS}")
FIELD = 'input[name="email"]'
PASSWORD = 'input[type="password"]:visible'
NEW = "new to Amazon"
SETTLE = 3.0
# one browser at a time, for each running loop
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def read(body: str, has_password: bool) -> Answer:
    if NEW in body:
        return Answer(NOT_REGISTERED)
    if has_password:
        return Answer(REGISTERED, details={"Signs in with": ["password"]})
    if "puzzle" in body.lower() or "enter the characters" in body.lower():
        raise CheckError("Amazon asks for a puzzle - try again later")
    raise CheckError("Amazon's sign-in turned the browser down - try again later")


async def _ask(email: str, proxy: Optional[str]) -> Answer:
    from patchright.async_api import async_playwright

    async with async_playwright() as playwright:
        binary = next((path for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
                       if (path := shutil.which(name))), None)
        if not binary:
            raise FileNotFoundError("chrome")
        browser = await playwright.chromium.launch(executable_path=binary, headless=True, proxy=browser_proxy(proxy))
        try:
            probe = await browser.new_page()
            agent = (await probe.evaluate("navigator.userAgent")).replace("Headless", "")
            context = await browser.new_context(locale="en-US", user_agent=agent)
            page = await context.new_page()

            await page.goto(HOME, timeout=20_000)
            await asyncio.sleep(SETTLE)      # WAF's script earns its pass
            await page.goto(SIGN_IN, wait_until="domcontentloaded", timeout=20_000)
            await asyncio.sleep(SETTLE)
            await page.fill(FIELD, email, timeout=10_000)
            await page.click("input#continue, #continue input, input[type=submit]")
            await page.locator(PASSWORD).or_(page.get_by_text(NEW)).first.wait_for(timeout=10_000)
            return read(await page.inner_text("body"), await page.locator(PASSWORD).count() > 0)
        finally:
            with suppress(Exception):
                await browser.close()


async def lookup(email: str, http: Any) -> Answer:
    try:
        from patchright.async_api import Error as BrowserError
    except ImportError:
        return Answer(SKIPPED, "Install the patchright dependency to ask Amazon")
    async with _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        turned_down = CheckError("Amazon's sign-in turned the browser down - try again later")
        # this computer's address first, then one of the saved proxies
        for proxy in [None, *other_addresses(1)]:
            try:
                return await _ask(email.strip(), proxy)
            except FileNotFoundError:
                return Answer(SKIPPED, "Install Chrome or Chromium to ask Amazon")
            except CheckError as e:
                turned_down = e
            except BrowserError:
                pass
        raise turned_down
