"""Snapchat's native browser identifier lookup, before any password/OTP action.

Chrome runs the site's own anonymous initialization and CAPTCHA scripts. A route
guard permits one identifier lookup and at most two native CAPTCHA answers, withholding
the final response so the UI cannot advance to a password or delivery step.
Protocol discovery was informed by morvein/watson and checked against the live client.
"""
import asyncio
import re
import shutil
import weakref
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import phonenumbers

from services.email_accounts import NOT_REGISTERED, REGISTERED, SKIPPED, Answer, valid_email
from services.mailbox_service import CheckError
from utils.config import get_setting

PAGE = "https://accounts.snapchat.com/v2/login"
LOOKUP = "https://accounts.snapchat.com/snapchat.janus.api.WebLoginService/WebLogin"
INITIAL = {
    "https://session.snapchat.com/snap.security.WebAttestationService/BootstrapAttestationSession": 1,
    "https://accounts.snapchat.com/accounts/sso": 2,
    "https://accounts.snapchat.com/snapchat.auth.passkey.api.external.PasskeyExternalService/GetPasskeyLoginOptions": 1,
    "https://aws.api.snapchat.com/snapchat.cdp.cof.CircumstancesService/targetingQuery": 1,
}
CAPTCHA_HOSTS = {"www.google.com", "www.recaptcha.net", "recaptcha.net"}
MAX_BYTES = 2 * 1024 * 1024
_locks = weakref.WeakKeyDictionary()


def _protobuf(data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("Oversized protobuf")
    position = 0
    result = {}

    def integer():
        nonlocal position
        number = 0
        for shift in range(0, 70, 7):
            if position >= len(data):
                break
            byte = data[position]
            position += 1
            number |= (byte & 127) << shift
            if byte < 128:
                return number
        raise ValueError("Invalid protobuf integer")

    while position < len(data):
        tag = integer()
        field, wire = tag >> 3, tag & 7
        if not field or field in result:
            raise ValueError("Ambiguous protobuf field")
        if wire == 0:
            result[field] = integer()
        else:
            size = integer() if wire == 2 else {1: 8, 5: 4}.get(wire, -1)
            if size < 0 or position + size > len(data):
                raise ValueError("Invalid protobuf field")
            result[field] = data[position:position + size]
            position += size
    return result


def _grpc(data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("Oversized gRPC body")
    position, message = 0, None
    while position < len(data):
        if position + 5 > len(data):
            raise ValueError("Truncated gRPC frame")
        flag = data[position]
        size = int.from_bytes(data[position + 1:position + 5], "big")
        position += 5
        if position + size > len(data):
            raise ValueError("Truncated gRPC payload")
        payload = data[position:position + size]
        position += size
        if flag == 0 and message is None:
            message = _protobuf(payload)
        elif flag == 128:
            for line in payload.split(b"\r\n"):
                key, _, value = line.partition(b":")
                if key.lower() == b"grpc-status" and value.strip() != b"0":
                    raise ValueError("gRPC error trailer")
        else:
            raise ValueError("Unsupported gRPC frame")
    if message is None:
        raise ValueError("Missing gRPC message")
    return message


def _challenge(fields: dict) -> dict:
    value = fields.get(7)
    return _protobuf(value) if isinstance(value, bytes) else {}


def _classify(fields: dict) -> Answer:
    if fields.get(1) == 11 and not {6, 7, 13}.intersection(fields):
        return Answer(NOT_REGISTERED)
    challenge = _challenge(fields)
    if fields.get(1) == 2 and set(challenge) == {2} and isinstance(challenge[2], bytes):
        _protobuf(challenge[2])
        return Answer(REGISTERED)
    if fields.get(1) == 10:
        raise CheckError("Snapchat rate-limited the lookup")
    raise CheckError("Snapchat requires additional verification or did not confirm an account")


class _Guard:
    def __init__(self, identifier: str, alternate: str, *, email: bool = False):
        self.identifier = identifier
        self.identifier_field = 3 if email else 4
        self.protected = tuple(value.encode() for value in {identifier, alternate} if value)
        self.submitted = False
        self.captcha_pending = False
        self.captcha_answers = 0
        self.initial = {}
        self.reply = asyncio.get_running_loop().create_future()

    def _allow_lookup(self, body: bytes):
        fields = _grpc(body)
        if not self.submitted:
            if (set(fields) - {self.identifier_field, 8, 10}
                    or fields.get(self.identifier_field) != self.identifier.encode()):
                raise ValueError("Unexpected identifier request")
            self.submitted = True
            return
        answer = _protobuf(fields[6]) if isinstance(fields.get(6), bytes) else {}
        if (not self.captcha_pending or self.captcha_answers >= 2 or set(fields) - {6, 8, 10}
                or set(answer) != {13} or not isinstance(answer[13], bytes)):
            raise ValueError("Blocked non-CAPTCHA continuation")
        token = _protobuf(answer[13])
        if set(token) != {1} or not isinstance(token[1], bytes) or not token[1]:
            raise ValueError("Invalid native CAPTCHA answer")
        self.captcha_pending = False
        self.captcha_answers += 1

    async def __call__(self, route):
        request = route.request
        if request.method in ("GET", "HEAD", "OPTIONS"):
            await route.continue_()
            return
        if request.method == "POST" and request.url == LOOKUP and not self.reply.done():
            delivered = False
            try:
                self._allow_lookup(request.post_data_buffer or b"")
                response = await route.fetch(max_redirects=0, max_retries=0, timeout=20000)
                if response.status != 200 or response.headers.get("grpc-status", "0") != "0":
                    raise CheckError(f"Snapchat blocked the lookup (HTTP {response.status})")
                body = await response.body()
                fields = _grpc(body)
                challenge = _challenge(fields)
                if fields.get(1) == 2 and set(challenge) == {12} and isinstance(challenge[12], bytes):
                    if self.captcha_answers >= 2:
                        raise CheckError("Snapchat still requires CAPTCHA; registration status is unknown")
                    self.captcha_pending = True
                    # The stock page may complete its own CAPTCHA. No CAPTCHA
                    # tokens, signatures, passwords or codes are generated here.
                    await route.fulfill(response=response, body=body)
                    delivered = True
                else:
                    self.reply.set_result(_classify(fields))
            except Exception as error:  # noqa: BLE001 - event handlers must settle the awaiting lookup
                if not self.reply.done():
                    self.reply.set_exception(error if isinstance(error, CheckError) else
                                             CheckError("Snapchat returned an unrecognized lookup response"))
            finally:
                if not delivered:
                    with suppress(Exception):
                        await route.abort()
            return
        body = request.post_data_buffer or b""
        if (not self.reply.done() and not self.submitted and request.url in INITIAL
                and self.initial.get(request.url, 0) < INITIAL[request.url]
                and not any(value in body for value in self.protected)):
            self.initial[request.url] = self.initial.get(request.url, 0) + 1
            await route.continue_()
        elif not self.reply.done() and urlsplit(request.url).hostname in CAPTCHA_HOSTS:
            await route.continue_()
        else:
            await route.abort()


async def _browser_lookup(identifier: str, region: str, national: str, *, email: bool = False) -> Answer:
    from playwright.async_api import Error as BrowserError, async_playwright

    async with async_playwright() as playwright:
        configured = (get_setting("SNAPCHAT_BROWSER_BIN") or "").strip()
        binary = configured or next((path for name in ("google-chrome-stable", "google-chrome", "chromium",
            "chromium-browser") if (path := shutil.which(name))), playwright.chromium.executable_path)
        if not Path(binary).is_file():
            return Answer(SKIPPED, "Install Chrome/Chromium or set SNAPCHAT_BROWSER_BIN")
        browser = None
        guard = None
        try:
            # expose the real GPU: headless default (SwiftShader) gives a software-GL WebGL
            # fingerprint that Snapchat's bot check tends to reject; the real renderer passes more often
            browser = await playwright.chromium.launch(executable_path=binary, headless=True,
                args=["--enable-gpu", "--ignore-gpu-blocklist", "--use-gl=angle", "--use-angle=gl-egl"])
            context = await browser.new_context(locale="en-US", service_workers="block")
            page = await context.new_page()
            page.set_default_timeout(20000)
            response = await page.goto(PAGE, wait_until="domcontentloaded")
            if response is None or response.status != 200:
                raise CheckError("Snapchat's browser login page could not be opened")
            with suppress(BrowserError):
                await page.wait_for_load_state("networkidle", timeout=15000)
            reject = page.get_by_role("button", name=re.compile(r"reject|necessary|decline|essential", re.I)).first
            if await reject.is_visible():
                await reject.click()
            guard = _Guard(identifier, national, email=email)
            await context.route("**/*", guard)
            if email:
                await page.get_by_role("textbox").fill(identifier)
            else:
                await page.get_by_text("Use phone number instead", exact=True).click()
                await page.locator("main select").first.select_option(region)
                await page.get_by_role("textbox").fill(national)
            await page.get_by_role("button", name="Next", exact=True).click()
            try:
                return await asyncio.wait_for(guard.reply, timeout=45)
            except asyncio.TimeoutError:
                raise CheckError("Snapchat is waiting for CAPTCHA or did not complete its lookup") from None
        except BrowserError:
            raise CheckError("Snapchat's browser page was blocked or did not become ready") from None
        finally:
            if guard:
                if guard.reply.done() and not guard.reply.cancelled():
                    guard.reply.exception()
                elif not guard.reply.done():
                    guard.reply.cancel()
            if browser:
                with suppress(Exception):
                    await browser.close()


async def _lookup(identifier: str, *, email: bool = False) -> Answer:
    if (get_setting("SNAPCHAT_BROWSER_ENABLED") or "").strip().lower() not in ("1", "true", "yes", "on"):
        return Answer(SKIPPED, "Enable the Snapchat browser check in Phone accounts settings")
    if email:
        identifier = valid_email(identifier)
        if not identifier:
            raise CheckError("Snapchat needs a valid email address")
        identifier = identifier.lower()
    else:
        number = phonenumbers.parse(identifier, None)
        region = phonenumbers.region_code_for_number(number)
        if not region or region == "001":
            return Answer(SKIPPED, "Snapchat needs a phone number with a supported country")
    loop = asyncio.get_running_loop()
    for old in list(_locks):
        if old.is_closed():
            _locks.pop(old, None)
    if loop not in _locks:
        _locks[loop] = asyncio.Lock()
    async with _locks[loop]:
        try:
            if email:
                return await _browser_lookup(identifier, "", "", email=True)
            return await _browser_lookup(identifier, region, phonenumbers.national_significant_number(number))
        except ImportError:
            return Answer(SKIPPED, "Install the Playwright dependency to run Snapchat's browser check")


async def lookup(phone: str, http) -> Answer:
    return await _lookup(phone)


async def lookup_email(email: str, http) -> Answer:
    return await _lookup(email, email=True)
