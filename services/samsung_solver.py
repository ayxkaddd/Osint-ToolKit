"""Select Samsung's explicitly configured provider; never switch providers on failure."""
from services import anticaptcha_solver, samsung_accounts, samsung_browser
from services.mailbox_service import CheckError
from utils.browser_client import BrowserClient
from utils.config import get_setting

DEFAULT = "free_headless"
MODES = {DEFAULT, "free_headed", "paid"}


class Unavailable(CheckError):
    """The selected provider needs setup; other account checks can still run."""


def mode() -> str:
    value = get_setting("SAMSUNG_SOLVER") or DEFAULT
    if value not in MODES:
        raise Unavailable("Choose a valid Samsung solver in Settings")
    return value


async def lookup(account: str, http=None) -> samsung_accounts.Lookup:
    selected = mode()  # A saved change applies to the next lookup, not this one.
    if selected == "paid":
        if not anticaptcha_solver.configured():
            raise Unavailable("Samsung's paid solver is selected; add the Anti-captcha API key and balance in Settings")
        if http is None:
            async with BrowserClient(timeout=15, sticky=True, follow_redirects=False) as client:
                return await samsung_accounts.lookup(account, client)
        return await samsung_accounts.lookup(account, http)
    if not samsung_browser.configured():
        raise Unavailable("Samsung needs its free browser setup: install requirements.txt and Chrome/Chromium")
    if selected == "free_headed":
        if problem := samsung_browser.headed_problem():
            raise Unavailable(problem)
        return await samsung_browser.lookup(account, http, headed=True)
    return await samsung_browser.lookup(account, http)
