"""CaratLane's anonymous userExistence query, with its browser-issued headers.

Lightpanda runs the public page's bootstrap. All page POSTs are aborted; their
headers are captured before dispatch. The identifier is submitted only in one
explicit GraphQL query, outside the UI, so it cannot advance to OTP/login actions.
"""
import asyncio
import json
import shutil
import socket
import sys
import weakref
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import phonenumbers

from services.email_accounts import NOT_REGISTERED, REGISTERED, SKIPPED, Answer, valid_email
from services.mailbox_service import CheckError

PAGE = "https://www.caratlane.com/"
LOOKUP = PAGE + "cg/gql"
QUERY = (
    "query userExistence($mobile:String,$isdCode:String,$email:String){"
    "userExistence(input:{mobile:$mobile,isdCode:$isdCode,email:$email}){"
    "status{code message}is_exist is_dummy_email login_flag{email_otp mobile_otp password}}}"
)
HEADER_NAMES = {"authorization", "x-authorization", "uniqid", "cookieenabled", "ib",
                "setsamesite", "cs-request", "referer", "user-agent", "content-type", "accept"}
_locks = weakref.WeakKeyDictionary()


def binary() -> str | None:
    local = Path(sys.executable).with_name("lightpanda")
    return str(local) if local.is_file() else shutil.which("lightpanda")


def classify(status: int, data) -> Answer:
    """Only a successful query with an actual boolean is an account answer."""
    if status != 200 or not isinstance(data, dict) or data.get("errors"):
        raise CheckError(f"CaratLane refused the account lookup (HTTP {status})")
    envelope = data.get("data")
    found = envelope.get("userExistence") if isinstance(envelope, dict) else None
    result = found.get("status") if isinstance(found, dict) else None
    if (not isinstance(result, dict) or result.get("code") is not True
            or type(found.get("is_exist")) is not bool):
        raise CheckError("CaratLane did not confirm whether the identifier has an account")
    if not found["is_exist"]:
        return Answer(NOT_REGISTERED)
    flags = found.get("login_flag")
    methods = [label for key, label in (("password", "Password"), ("email_otp", "Email code"),
                                       ("mobile_otp", "Phone code"))
               if isinstance(flags, dict) and flags.get(key) is True]
    return Answer(REGISTERED, details={"Sign-in methods": methods} if methods else {})


class Bootstrap:
    """Capture session headers while stopping every automatic form/API submission."""
    def __init__(self):
        self.headers = {}
        self.ready = asyncio.Event()

    async def __call__(self, route):
        request = route.request
        if request.method == "POST" and request.url == LOOKUP:
            headers = {k.lower(): v for k, v in request.headers.items() if k.lower() in HEADER_NAMES}
            if headers.get("authorization") and headers.get("x-authorization"):
                self.headers = headers
                self.ready.set()
        if request.method in ("GET", "HEAD"):
            await route.continue_()
        else:
            await route.abort()


@asynccontextmanager
async def _browser(executable):
    from playwright.async_api import async_playwright

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = await asyncio.create_subprocess_exec(executable, "serve", "--host", "127.0.0.1",
        "--port", str(port), "--log-level", "error",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        for _ in range(50):
            if process.returncode is not None:
                raise CheckError("Lightpanda could not start")
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                break
            except OSError:
                await asyncio.sleep(.1)
        else:
            raise CheckError("Lightpanda did not become ready")
        async with async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=10000)
            try:
                context = await browser.new_context(service_workers="block")
                try:
                    yield context
                finally:
                    with suppress(Exception):
                        await context.close()
            finally:
                with suppress(Exception):
                    await browser.close()
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()


async def lookup(identifier: str, http=None, *, phone=False) -> Answer:
    if phone:
        try:
            number = phonenumbers.parse(identifier, None)
            if not identifier.startswith("+") or not phonenumbers.is_possible_number(number):
                raise ValueError
        except (ValueError, phonenumbers.NumberParseException):
            raise CheckError("CaratLane needs a phone number with its country code") from None
        variables = {"mobile": phonenumbers.national_significant_number(number),
                     "isdCode": str(number.country_code)}
    else:
        email = valid_email(identifier)
        if not email:
            raise CheckError("CaratLane needs a valid email address")
        variables = {"email": email}
    executable = binary()
    if not executable:
        return Answer(SKIPPED, "Install Lightpanda with python scripts/install_lightpanda.py")
    try:
        from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout
    except ImportError:
        return Answer(SKIPPED, "Install the Playwright Python dependency")
    loop = asyncio.get_running_loop()
    lock = _locks.setdefault(loop, asyncio.Lock())
    async with lock:
        try:
            async with _browser(executable) as context:
                page = await context.new_page()
                bootstrap = Bootstrap()
                await page.route("**/*", bootstrap)
                response = await page.goto(PAGE, wait_until="domcontentloaded", timeout=25000)
                if not response or response.status != 200:
                    raise CheckError("CaratLane blocked the public sign-in page")
                try:
                    await asyncio.wait_for(bootstrap.ready.wait(), 12)
                except asyncio.TimeoutError:
                    raise CheckError("CaratLane's page did not provide an anonymous browser session") from None
                response = await context.request.post(LOOKUP, data={"query": QUERY, "variables": variables},
                    headers=bootstrap.headers, max_redirects=0, timeout=15000)
                try:
                    data = json.loads(await response.body())
                except (ValueError, UnicodeError):
                    raise CheckError("CaratLane returned a browser challenge or an unreadable answer") from None
                return classify(response.status, data)
        except BrowserTimeout:
            raise CheckError("CaratLane's browser lookup timed out") from None
        except BrowserError:
            raise CheckError("CaratLane's browser session failed") from None


async def phone_lookup(e164: str, http=None) -> Answer:
    return await lookup(e164, http, phone=True)
