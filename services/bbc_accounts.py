"""Whether a BBC account signs in with an address, from the sign-in page's own check.

The page asks /auth/identifier/check when an address is typed, before any password or email link.
AWS WAF guards it: a request without the pass its script gives a real browser isn't refused, it is
told "exists": false for every address. So headless Chrome opens the page, lets that script run and
asks from there, and without the pass the answer is "couldn't tell", never "not registered".
"""
import asyncio
import json
import re
import shutil
import weakref
from contextlib import suppress
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlsplit

from services.email_accounts.base import NOT_REGISTERED, REGISTERED, SKIPPED, Answer
from services.mailbox_service import CheckError
from services.proxy_pool import pool

PAGE = ("https://account.bbc.com/auth/identifier/signin?realm=%2F&clientId=Account&action=register"
        "&ptrt=https%3A%2F%2Fwww.bbc.com%2F&userOrigin=BBCS_BBC&purpose=free")
PASS = "aws-waf-token"
PASS_WAIT = 20      # seconds for the page's script to earn it (3 on a fast connection, 12 through a proxy)
SKIP = re.compile(r"\.(png|jpe?g|webp|gif|svg|woff2?|mp4)(\?|$)|dotmetrics|piano|chartbeat|doubleclick", re.I)
# asked from the page itself, with the values its address carries
ASK = """async (email) => {
    const query = new URLSearchParams(location.search);
    if (!query.get('nonce')) {
        const found = document.documentElement.innerHTML.match(/"nonce":"([^"]+)"/);
        if (found) query.set('nonce', found[1]);
    }
    const reply = await fetch('/auth/identifier/check?' + query, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({userIdentifier: email})});
    return [reply.status, await reply.text()];
}"""
# one browser at a time, for each running loop
_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def read(status: int, text: str, has_pass: bool) -> Answer:
    if not has_pass:
        raise CheckError("BBC's bot check (AWS WAF) didn't let the browser through, and then it says "
                         "every address is free")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    exists = data.get("exists") if isinstance(data, dict) and not data.get("error") else None
    if exists is True and status == 200:
        return Answer(REGISTERED, details={"Signs in with": ["password"]} if data.get("hasPassword") else {})
    if exists is False and status == 404:
        return Answer(NOT_REGISTERED)
    raise CheckError(f"Unexpected answer (HTTP {status}) from BBC")


def browser_proxy(url: Optional[str]) -> Optional[dict[str, str]]:
    """A proxy as Playwright takes it."""
    if not url:
        return None
    at = urlsplit(url)
    login = {"username": unquote(at.username), "password": unquote(at.password or "")} if at.username else {}
    return {"server": f"{at.scheme.replace('socks5h', 'socks5')}://{at.hostname}:{at.port}", **login}


async def _ask(email: str, proxy: Optional[str]) -> tuple[int, str, bool]:
    """(status, body, whether the page had its pass)"""
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        binary = next((path for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
                       if (path := shutil.which(name))), playwright.chromium.executable_path)
        if not Path(binary).is_file():
            raise FileNotFoundError(binary)
        browser = await playwright.chromium.launch(executable_path=binary, headless=True, proxy=browser_proxy(proxy))
        try:
            context = await browser.new_context(locale="en-US", service_workers="block")
            page = await context.new_page()

            async def leave_out(route: Any) -> None:
                await route.abort()
            await page.route(SKIP, leave_out)
            await page.goto(PAGE, wait_until="domcontentloaded", timeout=30_000)

            async def has_pass() -> bool:
                return any(c["name"] == PASS and c["value"] for c in await context.cookies("https://account.bbc.com"))
            for _ in range(PASS_WAIT * 4):
                if await has_pass():
                    break
                await asyncio.sleep(0.25)
            else:
                return 0, "", False
            status, text = await page.evaluate(ASK, email)
            return status, text, await has_pass()
        finally:
            with suppress(Exception):
                await browser.close()


async def lookup(email: str, http: Any) -> Answer:
    try:
        from playwright.async_api import Error as BrowserError
    except ImportError:
        return Answer(SKIPPED, "Install the Playwright dependency to ask BBC")
    async with _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        try:
            return read(*await _ask(email.strip(), pool.pick() if pool.enabled() else None))
        except FileNotFoundError:
            return Answer(SKIPPED, "Install Chrome or Chromium to ask BBC")
        except BrowserError:
            raise CheckError("BBC's sign-in page could not be opened in the browser") from None
