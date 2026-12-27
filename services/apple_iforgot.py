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
Apple's audio CAPTCHA resists vosk/whisper, so the image is used. Datacenter IPs
get 503, so a residential/mobile proxy from the pool is required.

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
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
import weakref

from services.mailbox_service import CheckError
from services.proxy_pool import pool
from utils.config import get_setting

logger = logging.getLogger(__name__)

ORIGIN = "https://iforgot.apple.com"
VERIFY = "/password/verify/appleid"
PHONE = "/password/verify/phone"
MAX_BROWSER_ATTEMPTS = 3
MAX_CAPTCHA_TRIES = 14
ATTEMPT_SECONDS = 150
_ocr = None
_ocr_lock: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()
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


def _display_problem() -> str | None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return None
    if shutil.which("Xvfb") or shutil.which("xvfb-run"):
        return None
    return ("Apple's lookup drives a real browser and needs a display; run the app on a desktop "
            "or install Xvfb (the shield rejects a headless browser)")


@contextlib.contextmanager
def _display():
    """A virtual X display when the host has none (the shield needs a headful browser)."""
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or not shutil.which("Xvfb"):
        yield
        return
    num = f":{98 + int(time.time()) % 20}"
    proc = subprocess.Popen(["Xvfb", num, "-screen", "0", "1280x1024x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    old = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = num
    try:
        time.sleep(1.2)
        yield
    finally:
        if old is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = old
        proc.terminate()
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)


async def _ocr_engine():
    global _ocr
    if _ocr is not None:
        return _ocr
    lock = _ocr_lock.setdefault(asyncio.get_running_loop(), asyncio.Lock())
    async with lock:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = await asyncio.to_thread(RapidOCR)
    return _ocr


def _read_captcha(datauri: str, engine) -> str:
    """The CAPTCHA characters from the image's data URI (its base64 carries whitespace)."""
    import numpy as np
    from PIL import Image, ImageFilter
    try:
        raw = base64.b64decode(re.sub(r"\s", "", datauri.split(",", 1)[1]))
        img = Image.open(io.BytesIO(raw)).convert("L")
    except (ValueError, OSError, IndexError):
        return ""
    best: dict[str, float] = {}
    for variant in (img, img.resize((img.width * 4, img.height * 4)).filter(ImageFilter.SHARPEN),
                    img.resize((img.width * 3, img.height * 3))):
        result, _ = engine(np.array(variant.convert("RGB")))
        if not result:
            continue
        text = re.sub(r"[^A-Za-z0-9]", "", "".join(row[1] for row in result)).upper()
        if 4 <= len(text) <= 6:
            best[text] = max(best.get(text, 0.0), sum(float(row[2]) for row in result) / len(result))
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
            await field.press_sequentially(appleid, delay=45)
            await page.wait_for_timeout(600)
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
            context = await pw.chromium.launch_persistent_context(
                profile, executable_path=browser_binary(), headless=False, no_viewport=True,
                locale="en-US", proxy=_proxy_options(proxy) if proxy else None)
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
                await page.goto(ORIGIN + VERIFY, wait_until="domcontentloaded", timeout=40000)
                # the shield navigates/reloads before the form is real; wait for it to settle,
                # then make sure the Apple ID is actually in the box
                for _ in range(30):
                    await page.wait_for_timeout(1000)
                    if await _nonsearch_inputs(page):
                        break
                    body = ""
                    with contextlib.suppress(Exception):
                        body = (await page.inner_text("body")).lower()
                    if "can't be displayed" in body or "not authorized" in body:
                        await context.close()
                        return "shield"
                if not await _ensure_appleid(page, appleid):
                    await context.close()
                    return "noform"

                prev_src = None
                for _ in range(MAX_CAPTCHA_TRIES):
                    if time.monotonic() > deadline:
                        break
                    if not await _ensure_appleid(page, appleid):     # re-confirm after any reload
                        continue
                    fields = await _nonsearch_inputs(page)
                    # only the fully-loaded challenge image (alt="Image challenge", 160x70), and
                    # only once it differs from the last one we tried (a New Code reload)
                    src = None
                    for _ in range(12):
                        src = await page.evaluate(
                            "()=>{for(const e of document.querySelectorAll('img')){"
                            "if(e.alt==='Image challenge'&&e.complete&&e.naturalWidth===160&&e.naturalHeight===70)return e.src;}return null;}")
                        if src and src != prev_src:
                            break
                        await page.wait_for_timeout(500)
                    if len(fields) < 2 or not src:
                        await page.wait_for_timeout(800)
                        continue
                    prev_src = src
                    code = await asyncio.to_thread(_read_captcha, src, engine)
                    if not code:
                        await _new_code(page)
                        continue
                    captcha = fields[1]
                    with contextlib.suppress(Exception):
                        await captcha.click()
                        await captcha.press("ControlOrMeta+a")
                        await captcha.press("Delete")
                        await captcha.press_sequentially(code, delay=45)
                        await page.wait_for_timeout(400)
                    button = page.locator("button:has-text('Continue')").last
                    enabled = False
                    for _ in range(10):
                        if await button.is_enabled():
                            enabled = True
                            break
                        await page.wait_for_timeout(300)
                    if not enabled:
                        continue
                    captured.pop("verify", None)
                    captured.pop("phone", None)
                    await button.click()
                    await page.wait_for_timeout(6500)
                    verify = captured.get("verify", "")
                    if "appleidnotsupported" in verify.lower() or "not valid or not supported" in verify.lower():
                        await context.close()
                        return AppleResult(registered=False)
                    if "captchaanswer.invalid" in verify.lower():
                        await _new_code(page)
                        continue
                    phone = captured.get("phone")
                    if phone is None:        # give the phone GET a moment to arrive
                        for _ in range(12):
                            await page.wait_for_timeout(500)
                            if captured.get("phone") is not None:
                                break
                        phone = captured.get("phone")
                    if isinstance(phone, dict):
                        await context.close()
                        return _result_from_phone(phone)
                    # validated (302) but the phone list did not arrive: still registered
                    if verify == "" and captured.get("verify_status_ok", True) and await _looks_past_captcha(page):
                        await context.close()
                        return AppleResult(registered=True)
                await context.close()
                return "nocaptcha"
            except Exception:
                with contextlib.suppress(Exception):
                    await context.close()
                raise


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
    await page.wait_for_timeout(1600)


def _result_from_phone(phone: dict) -> AppleResult:
    numbers = []
    for entry in phone.get("trustedPhones") or []:
        if isinstance(entry, dict) and isinstance(entry.get("number"), str) and entry["number"].strip():
            if entry["number"].strip() not in numbers:
                numbers.append(entry["number"].strip())
    name = phone.get("name") if isinstance(phone.get("name"), str) else None
    return AppleResult(registered=True, phones=numbers, name=name)


async def lookup(appleid: str) -> AppleResult:
    """Validate an Apple ID and read its masked trusted phones, through the proxy pool."""
    problem = _display_problem()
    if problem:
        raise CheckError(problem)
    proxies = []
    if pool.enabled():
        with contextlib.suppress(Exception):
            proxies = [p for p in (pool.pick() for _ in range(MAX_BROWSER_ATTEMPTS)) if p]
    tried = list(dict.fromkeys(proxies)) or [None]
    last = None
    with _display():
        for proxy in tried[:MAX_BROWSER_ATTEMPTS]:
            try:
                result = await _attempt(appleid, proxy)
            except Exception as error:   # noqa: BLE001 - a crashed attempt may still retry
                last = error
                continue
            if isinstance(result, AppleResult):
                return result
            last = Retryable(f"Apple's recovery page could not be driven ({result})")
    if isinstance(last, CheckError):
        raise last
    raise CheckError("Apple's recovery lookup could not be completed (shield or CAPTCHA)")
