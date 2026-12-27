"""Apple account existence and masked trusted phone numbers, from iforgot.apple.com.

The web "forgot password" flow is the only unauthenticated source of an Apple
Account's masked recovery phone numbers. It is read-only here: the account is
validated (Apple ID + CAPTCHA) and Apple then LISTS the masked trusted phone
numbers to confirm (``GET /password/verify/phone`` -> ``trustedPhones``). Sending a
code happens only when the full number is submitted (a POST this check never
makes). Confirmed silent against a known account (no notification, no code).

Why a browser: iforgot is behind Apple's "shield" (``/iforgot/shld/v2/verify.js``, a
canvas/WebGL fingerprint) that rejects plain HTTP and headless browsers, so a real
Chrome is driven with patchright under a display. The CAPTCHA (4-5 distorted
characters) is read locally with rapidocr-onnxruntime and retried on rejection;
Apple's audio CAPTCHA resists vosk/whisper, so the image is used. Apple answers 503 to
datacenter addresses, and to any address after a visit or two for a while: the lookup then
goes on through the saved proxies, each in a new session.

A request guard allows only the shield assets, the CAPTCHA image, the single
account-validation POST and the masked-phone GET; every other request is blocked,
so no code or reset can be sent.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
import weakref

from services.mailbox_service import CheckError
from services.proxy_pool import other_addresses, pool
from utils.config import get_setting

logger = logging.getLogger(__name__)

ORIGIN = "https://iforgot.apple.com"
VERIFY = "/password/verify/appleid"
PHONE = "/password/verify/phone"
# Apple counts visits: an address gets one or two, then 503 for a while. So each attempt has a new one, and
# none is asked beforehand whether it gets in (that is a visit too). A refusal costs about 3 s.
MAX_BROWSER_ATTEMPTS = 6
TOTAL_SECONDS = 150         # no new attempt after this
MAX_CAPTCHA_TRIES = 14
ATTEMPT_SECONDS = 60
READ_SIDE = 128             # px: the reader's own 736 makes a small CAPTCHA huge first, 1 s a look instead of 0.05
SETTLE = 8                  # s from the form to the first answer, and between answers: sooner ones mostly get a 503
BETWEEN = 3                 # s before asking for another CAPTCHA
_ocr = None
_ocr_lock: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()
# the one state-changing call we allow (account validation); everything else that
# could send a code/notification is blocked by the guard
_ALLOWED_POST = re.compile(r"^/password/verify/appleid/?$")


FEDERATE = "https://idmsa.apple.com/appleauth/auth/federate"
# appleid.apple.com's public sign-in widget key; federate needs it but nothing account-specific
WIDGET_KEY = "d39ba9916b7251055b22c7f910e2ea796ee65e98b2ddecea8f5dddd3d1d35385"


class Retryable(CheckError):
    """A fresh browser/proxy session may still complete this lookup."""


async def federate_exists(email: str, http) -> bool:
    """Whether an Apple Account exists, from the sign-in identifier step (idmsa federate).

    Browser-free, fast, and silent: it is the first step of Sign in with Apple, before any
    password or 2FA, so nothing is sent. A real account answers with its auth options
    (``hasSWP`` / ``primaryAuthOptions``) or a federated-IdP request; an unknown address gets a
    bare ``{"federated": false}``.
    """
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/javascript",
               "X-Apple-Widget-Key": WIDGET_KEY, "X-Requested-With": "XMLHttpRequest",
               "Origin": "https://idmsa.apple.com", "Referer": "https://idmsa.apple.com/",
               "X-Apple-I-FD-Client-Info": '{"U":"Mozilla/5.0","L":"en-US","Z":"GMT+00:00","V":"1.1","F":""}'}
    response = await http.request("POST", FEDERATE, json={"accountName": email, "rememberMe": False},
                                  headers=headers)
    if response.status_code != 200:
        raise CheckError(f"Apple's sign-in lookup answered HTTP {response.status_code}")
    try:
        data = json.loads(response.content)
    except ValueError:
        raise CheckError("Apple's sign-in lookup gave a non-JSON answer") from None
    if not isinstance(data, dict):
        raise CheckError("Apple's sign-in lookup gave an unexpected answer")
    if data.get("hasSWP") or data.get("primaryAuthOptions") or data.get("federatedIdpRequest"):
        return True
    if "federated" in data:                 # bare {showFederatedIdpConfirmation, federated:false} = no account
        return False
    raise CheckError("Apple's sign-in lookup gave an unexpected answer")


# why an attempt ended without an answer
ENDED = {"busy": "Apple is turning this address down for now (503)", "shield": "Apple's shield refused the browser",
         "noform": "the form did not load", "nocaptcha": "no CAPTCHA was read right", "browser": "the browser stopped"}


@dataclass
class AppleResult:
    registered: bool
    phones: list[str] = field(default_factory=list)
    name: str | None = None


def browser_binary() -> str | None:
    override = (get_setting("APPLE_BROWSER_BIN") or get_setting("SAMSUNG_BROWSER_BIN") or "").strip()
    if override:
        return override if os.path.isfile(override) else None
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
        if binary := shutil.which(name):
            return binary
    return None


def configured() -> bool:
    """All local pieces present: the stealth browser, a Chrome, and the OCR engine."""
    return (all(importlib.util.find_spec(n) is not None for n in ("patchright", "rapidocr_onnxruntime"))
            and browser_binary() is not None)





async def _ocr_engine():
    global _ocr
    if _ocr is not None:
        return _ocr
    lock = _ocr_lock.setdefault(asyncio.get_running_loop(), asyncio.Lock())
    async with lock:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = await asyncio.to_thread(RapidOCR)
            for step in getattr(getattr(_ocr, "text_detector", None), "preprocess_op", None) or []:
                if hasattr(step, "limit_side_len"):
                    step.limit_side_len = READ_SIDE
    return _ocr


def _read_captcha(datauri: str, engine) -> str:
    """The CAPTCHA characters from the image's data URI (its base64 carries whitespace): what most
    looks at it, enlarged and cleaned in different ways, agree on."""
    import numpy as np
    from PIL import Image, ImageFilter
    try:
        raw = base64.b64decode(re.sub(r"\s", "", datauri.split(",", 1)[1]))
        img = Image.open(io.BytesIO(raw)).convert("L")
    except (ValueError, OSError, IndexError):
        return ""
    best: dict[str, float] = {}
    for variant in (img, img.resize((img.width * 4, img.height * 4)).filter(ImageFilter.SHARPEN),
                    img.resize((img.width * 3, img.height * 3)), img.filter(ImageFilter.MedianFilter(3))):
        result, _ = engine(np.array(variant.convert("RGB")))
        if not result:
            continue
        # found in pieces, in any order: left to right
        pieces = sorted(result, key=lambda row: min(point[0] for point in row[0]))
        text = re.sub(r"[^A-Za-z0-9]", "", "".join(row[1] for row in pieces)).upper()
        if 4 <= len(text) <= 6:
            best[text] = best.get(text, 0.0) + sum(float(row[2]) for row in result) / len(result)
    return max(best, key=lambda k: best[k]) if best else ""


def _proxy_options(value: str) -> dict | None:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    opts = {"server": f"{parts.scheme}://{parts.hostname}:{parts.port}" if parts.port else f"{parts.scheme}://{parts.hostname}"}
    if parts.username:
        opts["username"] = parts.username
        opts["password"] = parts.password or ""
    return opts


async def _nonsearch_inputs(page):
    """Visible text inputs that are not Apple's global site search, in DOM order: [appleID, captcha]."""
    loc = page.locator("input[type=text]:visible")
    out = []
    for i in range(await loc.count()):
        placeholder = ((await loc.nth(i).get_attribute("placeholder")) or "").lower()
        if "apple.com" in placeholder or "search" in placeholder:
            continue
        out.append(loc.nth(i))
    return out


async def _ensure_appleid(page, appleid: str):
    """Type the Apple ID and confirm it stuck; the shield reload can wipe an early entry."""
    for _ in range(6):
        fields = await _nonsearch_inputs(page)
        if not fields:
            await page.wait_for_timeout(1000)
            continue
        field = fields[0]
        if (await field.input_value()) == appleid:
            return field
        with contextlib.suppress(Exception):
            await field.click()
            await field.press("ControlOrMeta+a")
            await field.press("Delete")
            await field.press_sequentially(appleid, delay=25)
            await page.wait_for_timeout(200)
        if (await field.input_value()) == appleid:
            return field
    return None


def _guard_factory():
    async def guard(route):
        request = route.request
        parts = urlsplit(request.url)
        host, path, method = (parts.hostname or ""), parts.path, request.method
        allowed = True
        apple = host == "iforgot.apple.com" or host.endswith(".apple.com")
        if apple and method not in ("GET", "HEAD", "OPTIONS"):
            # Allow the account-validation POST and the shield's own POSTs (its anti-bot
            # token exchange, not under /password/). Block every other /password/ POST -
            # confirming a number, sending a code, a password reset - so nothing is ever
            # sent to the account owner. The flow never triggers those anyway; this is the
            # safety net.
            allowed = bool(_ALLOWED_POST.match(path)) or not path.startswith("/password/")
        if allowed:
            await route.continue_()
        else:
            await route.abort()
    return guard


async def _attempt(appleid: str, proxy: str | None) -> AppleResult | str:
    from patchright.async_api import async_playwright
    engine = await _ocr_engine()
    captured: dict = {}
    deadline = time.monotonic() + ATTEMPT_SECONDS
    async with async_playwright() as pw:
        with tempfile.TemporaryDirectory(prefix="apple-iforgot-") as profile:
            # Headless works if Chrome uses the real GPU - Apple's shield checks the WebGL
            # renderer and rejects SwiftShader (software GL). These flags expose the host GPU,
            # so no visible window or Xvfb is needed.
            context = await pw.chromium.launch_persistent_context(
                profile, executable_path=browser_binary(), headless=True, no_viewport=True,
                locale="en-US", proxy=_proxy_options(proxy) if proxy else None,
                args=["--enable-gpu", "--ignore-gpu-blocklist", "--use-gl=angle", "--use-angle=gl-egl"])
            try:
                await context.route("**/*", _guard_factory())

                async def on_response(response):
                    try:
                        if "iforgot.apple.com" not in response.url:
                            return
                        path = urlsplit(response.url).path
                        if path == PHONE and response.request.method == "GET":
                            with contextlib.suppress(Exception):
                                captured["phone"] = json.loads(await response.text())
                        elif path == VERIFY and response.request.method == "POST":
                            with contextlib.suppress(Exception):
                                captured["verify"] = await response.text()
                    except Exception:   # noqa: BLE001 - capture is best-effort
                        pass
                context.on("response", lambda r: asyncio.create_task(on_response(r)))

                page = context.pages[0] if context.pages else await context.new_page()
                first = await page.goto(ORIGIN + VERIFY, wait_until="domcontentloaded", timeout=40000)
                if first and first.status == 503:
                    return "busy"
                # the shield navigates/reloads before the form is real; wait for it to settle,
                # then make sure the Apple ID is actually in the box
                for _ in range(120):
                    await page.wait_for_timeout(250)
                    body = ""
                    with contextlib.suppress(Exception):     # the shield's reload is under way
                        if await _nonsearch_inputs(page):
                            break
                        body = (await page.inner_text("body")).lower()
                    if "can't be displayed" in body or "not authorized" in body:
                        return "shield"
                    if "503 service" in body:
                        return "busy"
                if not await _ensure_appleid(page, appleid):
                    return "noform"

                prev_src = None
                missing = 0
                not_before = time.monotonic() + SETTLE
                for _ in range(MAX_CAPTCHA_TRIES):
                    if time.monotonic() > deadline:
                        break
                    if not await _ensure_appleid(page, appleid):     # re-confirm after any reload
                        continue
                    fields = await _nonsearch_inputs(page)
                    # only the fully-loaded challenge image (alt="Image challenge", 160x70), and
                    # only once it differs from the last one we tried (a New Code reload)
                    src = None
                    for look in range(50):
                        src = await page.evaluate(
                            "()=>{for(const e of document.querySelectorAll('img')){"
                            "if(e.alt==='Image challenge'&&e.complete&&e.naturalWidth===160&&e.naturalHeight===70)return e.src;}return null;}")
                        if src and src != prev_src:
                            break
                        if src and look == 25:       # the page didn't bring another by itself
                            await _new_code(page)
                        await page.wait_for_timeout(150)
                    if len(fields) < 2 or not src or src == prev_src:
                        missing += 1
                        if missing >= 2:         # Apple stopped giving this address CAPTCHAs
                            return "busy"
                        continue
                    prev_src = src
                    code = await asyncio.to_thread(_read_captcha, src, engine)
                    if not code:
                        await asyncio.sleep(BETWEEN)
                        await _new_code(page)
                        continue
                    captcha = fields[1]
                    with contextlib.suppress(Exception):
                        await captcha.click()
                        await captcha.press("ControlOrMeta+a")
                        await captcha.press("Delete")
                        await captcha.press_sequentially(code, delay=25)
                    button = page.locator("button:has-text('Continue')").last
                    enabled = False
                    for _ in range(10):
                        if await button.is_enabled():
                            enabled = True
                            break
                        await page.wait_for_timeout(100)
                    if not enabled:
                        await _new_code(page)
                        continue
                    captured.pop("verify", None)
                    captured.pop("phone", None)
                    await asyncio.sleep(max(0.0, not_before - time.monotonic()))
                    not_before = time.monotonic() + SETTLE
                    await button.click()
                    # a refusal comes as the POST's own answer, an accepted one leads on to the phones
                    for _ in range(80):
                        await page.wait_for_timeout(100)
                        if captured.get("verify") or "phone" in captured:
                            break
                    verify = captured.get("verify", "")
                    if "503 service" in verify.lower():
                        return "busy"
                    if "appleidnotsupported" in verify.lower() or "not valid or not supported" in verify.lower():
                        return AppleResult(registered=False)
                    if "captchaanswer.invalid" in verify.lower():
                        continue       # the page loads the next one itself; asking for more at once gets a 503
                    phone = captured.get("phone")
                    if phone is None:        # give the phone GET a moment to arrive
                        for _ in range(12):
                            await page.wait_for_timeout(500)
                            if captured.get("phone") is not None:
                                break
                        phone = captured.get("phone")
                    if isinstance(phone, dict):
                        return _result_from_phone(phone)
                    # validated (302) but the phone list did not arrive: still registered
                    if verify == "" and captured.get("verify_status_ok", True) and await _looks_past_captcha(page):
                        return AppleResult(registered=True)
                return "nocaptcha"
            finally:
                with contextlib.suppress(Exception):
                    await context.close()


async def _looks_past_captcha(page) -> bool:
    with contextlib.suppress(Exception):
        body = (await page.inner_text("body")).lower()
        return any(k in body for k in ("confirm phone", "trusted", "reset your password using", "verify your identity"))
    return False


async def _new_code(page):
    with contextlib.suppress(Exception):
        nc = page.locator("text=New Code")
        if await nc.count():
            await nc.first.click()
    await page.wait_for_timeout(150)


def _result_from_phone(phone: dict) -> AppleResult:
    numbers = []
    for entry in phone.get("trustedPhones") or []:
        if isinstance(entry, dict) and isinstance(entry.get("number"), str) and entry["number"].strip():
            if entry["number"].strip() not in numbers:
                numbers.append(entry["number"].strip())
    name = phone.get("name") if isinstance(phone.get("name"), str) else None
    return AppleResult(registered=True, phones=numbers, name=name)


async def lookup(appleid: str) -> AppleResult:
    """Validate an Apple ID and read its masked trusted phones: from this computer's address
    first (only when the proxy pool is off), then through the saved proxies."""
    tried: list[str | None] = [] if pool.enabled() else [None]
    tried += [p for p in other_addresses(MAX_BROWSER_ATTEMPTS) if _proxy_options(p)]
    begun = time.monotonic()
    last = None
    for number, proxy in enumerate(tried[:MAX_BROWSER_ATTEMPTS], 1):
        started = time.monotonic()
        if started - begun > TOTAL_SECONDS:
            break
        try:
            result = await _attempt(appleid, proxy)
        except Exception as error:   # noqa: BLE001 - a crashed attempt may still retry
            logger.debug("Apple's browser stopped: %s", error)
            last, result = error, "browser"
        took = time.monotonic() - started
        if isinstance(result, AppleResult):
            logger.info("Apple's recovery page answered at attempt %d, %.0f s", number, took)
            return result
        logger.info("Apple's recovery page, attempt %d %s: %s, %.0f s", number,
                    "through a proxy" if proxy else "direct", ENDED.get(result, result), took)
        last = Retryable(f"Apple's recovery page could not be driven ({ENDED.get(result, result)})")
    if isinstance(last, CheckError):
        raise last
    raise CheckError("Apple's recovery lookup could not be completed (shield or CAPTCHA)")
