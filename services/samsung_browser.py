"""Free Samsung lookup using its selected native browser mode and local speech.

Three browser attempts at most, in TOTAL_SECONDS; a configured proxy stays pinned for the whole
attempt, including audio. A proxy that failed is tried after the others, never refused: with one
saved proxy, the next attempts go through it again, in a new session when its login names one.
CAPTCHA/network failures never establish absence.
Only bootstrap, reset-identifier and one CAPTCHA assessment POST are allowed.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
import importlib.util
import io
import logging
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, unquote, urlsplit
import weakref
import zipfile

import httpx

from services.mailbox_service import CheckError
from services.proxy_pool import PROXY_FILE, parse_proxy
from services.samsung_accounts import NOT_FOUND, Lookup, ORIGIN, _VerificationSent, _error_code, _sent
from utils.config import get_setting

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
ATTEMPT_SECONDS = 110
HEADED_ATTEMPT_SECONDS = 180
TOTAL_SECONDS = 285         # a lookup's own time, not counting its wait for the one before it
PROBES = 6                  # saved proxies checked at once before a lookup
NOT_NEEDED = {"image", "font", "media"}   # of Samsung's own pages: slow through a proxy
MAX_AUDIO_CLIPS = 5
MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_ROOT = Path("assets/models/samsung")
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
ACCOUNT = re.compile(r"/api/challenges/reset-password-entry/[^/]+/account")
BOOTSTRAP = {"/api/auths", "/api/v1/auths/applications", "/api/v1/devices/identifications",
             "/api/error", "/dls2/dtransf/wl", "/api/contexts/sign-in", "/api/challenges/sign-in",
             "/api/contexts/reset-password", "/api/challenges/reset-password-entry"}
CAPTCHA_HOSTS = {"www.google.com", "google.com", "www.recaptcha.net", "recaptcha.net"}
# Identifier codes (HTTP 400, CAPTCHA already passed) that mean the account does not exist.
# Shared with the paid flow: Samsung answers an unknown account with "BadRequest" here, which
# its own sign-in client treats as "No accounts found with that ID".
ABSENT = NOT_FOUND
# A proxy provider's session in the login (user-country-us-session-ab12): another name, another address
SESSION = re.compile(r"((?:^|[-_.:])sess(?:ion|id)[-_])([A-Za-z0-9]{1,64})", re.I)
_model = None


class Retryable(CheckError):
    """A different browser/proxy session may complete this lookup."""


class RateLimited(CheckError):
    """Do not retry a rate limit across proxies."""


@dataclass
class Runtime:
    serial: asyncio.Lock = field(default_factory=asyncio.Lock)
    model_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    cooldowns: dict[str, float] = field(default_factory=dict)
    last_success: str | None = None
    limited_until: float = 0
    limited_with: list[str] = field(default_factory=list)

    def limit(self):
        """Samsung said "too many": no lookups for a while, unless the saved proxies change."""
        self.limited_until, self.limited_with = time.monotonic() + 120, saved_proxies()

    def limited(self) -> bool:
        return self.limited_until > time.monotonic() and self.limited_with == saved_proxies()

    def resting(self, proxy) -> bool:
        return self.cooldowns.get(proxy, 0) > time.monotonic()


_runtimes: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _runtime() -> Runtime:
    return _runtimes.setdefault(asyncio.get_running_loop(), Runtime())


def browser_binary() -> str | None:
    override = (get_setting("SAMSUNG_BROWSER_BIN") or "").strip()
    if override:
        return override if Path(override).is_file() else None
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
        if binary := shutil.which(name):
            return binary
    # Patchright's own installation is the fallback when no system Chrome exists.
    root = Path.home() / ".cache/ms-playwright"
    cached = list(root.glob("chromium-*/chrome-linux*/chrome"))
    return str(max(cached, key=lambda p: p.stat().st_mtime)) if cached else None


def configured() -> bool:
    return (all(importlib.util.find_spec(name) is not None for name in ("patchright", "vosk"))
            and browser_binary() is not None
            and (shutil.which("ffmpeg") is not None or importlib.util.find_spec("imageio_ffmpeg") is not None))


def headed_problem() -> str | None:
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return ("Samsung's headed browser opens on the app host and needs a desktop/display; "
                "start the app on a desktop or with Xvfb, or choose free headless in Settings")
    return None


def saved_proxies() -> list[str]:
    """Samsung's explicitly saved proxies; do not fetch public lists or fall back direct."""
    try:
        lines = PROXY_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    values = []
    entries = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    for line in lines:
        try:
            value = parse_proxy(line)
        except ValueError:
            value = None
        if value and value not in values:
            values.append(value)
    if entries and not values:
        raise CheckError("Samsung's saved proxy list has no valid proxy URLs; no direct fallback was used")
    return values


def proxy_options(value: str) -> dict | None:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https", "socks5", "socks5h"} or not parsed.hostname:
        return None
    if parsed.scheme.startswith("socks5") and parsed.username:
        return None  # Chromium does not implement authenticated SOCKS5.
    scheme = "socks5" if parsed.scheme == "socks5h" else parsed.scheme
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    result = {"server": f"{scheme}://{host}:{parsed.port}"}
    if parsed.username:
        result.update(username=unquote(parsed.username), password=unquote(parsed.password or ""))
    return result


def new_session(proxy: str) -> str:
    """The same proxy under a new session name of the same shape; unchanged when its login has none."""
    login, at, server = proxy.rpartition("@")
    scheme, sep, login = login.partition("://")

    def other(match):
        letters = "0123456789" if match[2].isdigit() else "abcdefghijklmnopqrstuvwxyz0123456789"
        return match[1] + "".join(random.choices(letters, k=len(match[2])))
    return scheme + sep + SESSION.sub(other, login, count=1) + at + server


def _attempts(good: list[str], runtime: Runtime) -> list[str]:
    """Which proxy each attempt goes through: every working one, then those again in new sessions."""
    out = []
    for proxy in good:
        # its address just failed: a new one first
        if runtime.resting(proxy) and (fresh := new_session(proxy)) != proxy:
            out.append(fresh)
        out.append(proxy)
    for n in range(MAX_ATTEMPTS):
        out.append(new_session(good[n % len(good)]))
    return out[:MAX_ATTEMPTS]


async def _healthy(proxy: str) -> bool:
    try:
        async with httpx.AsyncClient(proxy=proxy, timeout=8, trust_env=False, follow_redirects=False) as client:
            home, sdk = await asyncio.gather(client.get(ORIGIN + "/"),
                                             client.get("https://www.recaptcha.net/recaptcha/enterprise.js"))
            return home.status_code in (200, 301, 302, 303, 307, 308) and sdk.status_code == 200
    except (httpx.HTTPError, ValueError):
        return False


async def candidates(runtime: Runtime) -> list[str | None]:
    saved = saved_proxies()
    if not saved:
        return [None]
    compatible = [p for p in saved if proxy_options(p) is not None]
    if not compatible:
        raise CheckError("Samsung needs an HTTP proxy or an unauthenticated SOCKS5 proxy from the saved list")
    runtime.cooldowns = {p: until for p, until in runtime.cooldowns.items() if until > time.monotonic()}
    # Those that failed lately go last, the longest ago first; the last one that worked goes first
    random.shuffle(compatible)
    usable = sorted(compatible, key=lambda p: (runtime.cooldowns.get(p, 0), p != runtime.last_success))

    async def probe(proxy):
        ok = await _healthy(proxy)
        if not ok:
            runtime.cooldowns[proxy] = time.monotonic() + 30
        return proxy if ok else None

    # All at once, and only until enough answered: a dead proxy takes its whole timeout.
    good = []
    probes = [asyncio.create_task(probe(p)) for p in usable[:PROBES]]
    try:
        for done in asyncio.as_completed(probes):
            if proxy := await done:
                good.append(proxy)
            if len(good) >= MAX_ATTEMPTS:
                break
    finally:
        for task in probes:
            task.cancel()
        await asyncio.gather(*probes, return_exceptions=True)
    if not good:
        raise Retryable("Samsung's saved proxies could not reach Samsung and reCAPTCHA; no direct fallback was used")
    return _attempts(sorted(good, key=lambda p: (runtime.resting(p), p != runtime.last_success)), runtime)


async def _speech_model(runtime: Runtime):
    global _model
    if _model is not None:
        return _model
    async with runtime.model_lock:
        if _model is not None:
            return _model
        try:
            import vosk
        except ImportError:
            raise CheckError("Samsung's local speech package is missing; install requirements.txt") from None
        directory = MODEL_ROOT / MODEL_NAME
        if not (directory / "am/final.mdl").is_file():
            try:
                async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=True) as client:
                    response = await client.get(MODEL_URL)
                    response.raise_for_status()
                if len(response.content) > 80_000_000:
                    raise ValueError("model archive too large")
                MODEL_ROOT.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix="model-", dir=MODEL_ROOT) as temporary:
                    target = Path(temporary).resolve()
                    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                        if sum(i.file_size for i in archive.infolist()) > 150_000_000:
                            raise ValueError("model contents too large")
                        if any(not (target / i.filename).resolve().is_relative_to(target) for i in archive.infolist()):
                            raise ValueError("invalid model archive")
                        archive.extractall(target)
                    extracted = target / MODEL_NAME
                    if not (extracted / "am/final.mdl").is_file():
                        raise ValueError("model files missing")
                    if directory.exists():
                        shutil.rmtree(directory)
                    shutil.move(str(extracted), str(directory))
            except (httpx.HTTPError, OSError, ValueError, zipfile.BadZipFile):
                raise CheckError("Samsung's free speech model could not be installed; try again later") from None
        vosk.SetLogLevel(-1)
        try:
            _model = await asyncio.to_thread(vosk.Model, str(directory))
        except Exception:
            raise CheckError("Samsung's local speech model could not be loaded") from None
    return _model


def _transcribe(audio: bytes, model) -> str:
    import json
    import vosk
    binary = shutil.which("ffmpeg")
    if not binary:
        from imageio_ffmpeg import get_ffmpeg_exe
        binary = get_ffmpeg_exe()
    try:
        decoded = subprocess.run([binary, "-nostdin", "-v", "error", "-i", "pipe:0", "-ar", "16000",
                                  "-ac", "1", "-f", "s16le", "-t", "45", "pipe:1"],
                                 input=audio, capture_output=True, timeout=15, check=True)
        recognizer = vosk.KaldiRecognizer(model, 16000)
        recognizer.AcceptWaveform(decoded.stdout)
        text = json.loads(recognizer.FinalResult()).get("text", "").strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Retryable("Samsung's CAPTCHA audio could not be transcribed") from None
    if not text:
        raise Retryable("Samsung's CAPTCHA audio was not recognised")
    return text


def phone_hints(data: dict) -> dict:
    phones = data.get("phones")
    if not isinstance(phones, list):
        raise CheckError("Samsung's masked phone options had an unexpected format")
    numbers = []
    for phone in phones:
        if not isinstance(phone, dict):
            continue
        number = phone.get("phoneNumber")
        if not isinstance(number, str) or "*" not in number:
            continue
        country = phone.get("countryCode")
        label = f"{number} ({country})" if isinstance(country, str) and country else number
        if label not in numbers:
            numbers.append(label)
    return {"Phone (masked)": numbers} if numbers else {}


class Flow:
    def __init__(self, account: str):
        self.account = account
        loop = asyncio.get_running_loop()
        self.reply = loop.create_future()
        self.hints = loop.create_future()
        self.assessment = loop.create_future()
        self.interactive = asyncio.Event()
        self.account_path: str | None = None
        self.account_calls = 0
        self.assessments = 0

    def fail(self, error):
        if not self.reply.done():
            self.reply.set_exception(error)
        elif not self.hints.done():
            self.hints.set_exception(error)

    async def guard(self, route):
        request = route.request
        parts = urlsplit(request.url)
        path, host = parts.path, parts.hostname or ""
        allowed = host not in {"api.anti-captcha.com", "api.capsolver.com"}
        if host == "samsung.com" or host.endswith(".samsung.com"):
            if request.resource_type in NOT_NEEDED:
                allowed = False
            elif request.method not in {"GET", "HEAD", "OPTIONS"}:
                allowed = request.method == "POST" and path in BOOTSTRAP
                if host == "account.samsung.com" and ACCOUNT.fullmatch(path) and request.method == "POST":
                    self.account_calls += 1
                    try:
                        body = request.post_data_json
                    except Exception:
                        body = None
                    allowed = (self.account_calls <= 2 and not self.reply.done()
                               and body == {"account": self.account}
                               and self.account_path in (None, path))
                    self.account_path = self.account_path or path
                    if not allowed and not self.reply.done():
                        self.fail(CheckError("Samsung's identifier request changed or exceeded its retry limit; lookup stopped"))
                    if allowed and self.account_calls == 2 and self.interactive.is_set():
                        try:
                            allowed = await asyncio.wait_for(asyncio.shield(self.assessment), timeout=5)
                        except asyncio.TimeoutError:
                            allowed = False
                elif host == "account.samsung.com" and path == "/api/captcha/assessment" and request.method == "POST":
                    allowed = self.interactive.is_set() and not self.reply.done()
                    if allowed:
                        self.assessments += 1
                        allowed = self.assessments <= 1
        if allowed:
            await route.continue_()
        else:
            await route.abort()

    async def observe(self, response):
        parts = urlsplit(response.url)
        if parts.hostname != "account.samsung.com":
            return
        if response.status == 429 and parts.path.startswith("/api/"):
            self.fail(RateLimited("Samsung is rate limiting lookups; try again later"))
            if not self.assessment.done():
                self.assessment.set_result(False)
            return
        if parts.path == "/api/captcha/assessment":
            accepted = response.status in (200, 204)
            try:
                content = await response.body()
                if content.strip():
                    data = await response.json()
                    if not isinstance(data, dict):
                        raise CheckError("Samsung returned an unexpected CAPTCHA assessment response")
                    if _sent(data):
                        raise _VerificationSent("Samsung unexpectedly reported verification being sent; lookup stopped")
                    accepted = accepted and not data.get("error") and data.get("success") is not False
                if not accepted:
                    self.fail(Retryable("Samsung did not accept the interactive CAPTCHA assessment"))
            except CheckError as error:
                accepted = False
                self.fail(error)
            except Exception:
                accepted = False
                self.fail(CheckError("Samsung returned an unreadable CAPTCHA assessment response"))
            finally:
                if not self.assessment.done():
                    self.assessment.set_result(bool(accepted))
            return
        is_account = parts.path == self.account_path
        is_phones = bool(self.account_path) and parts.path == self.account_path.removesuffix("/account") + "/phones"
        if not (is_account or is_phones):
            return
        try:
            if is_account and response.status >= 500:
                raise Retryable("Samsung is temporarily unavailable")
            data = await response.json()
            if not isinstance(data, dict):
                raise CheckError("Samsung returned an unexpected answer")
            if _sent(data):
                raise _VerificationSent("Samsung unexpectedly reported verification being sent; lookup stopped")
            if is_phones:
                if not self.hints.done():
                    if response.status == 429:
                        raise RateLimited("Samsung is rate limiting phone options")
                    if response.status == 200:
                        self.hints.set_result(phone_hints(data))
                    else:
                        self.hints.set_exception(CheckError("Samsung's masked phone options could not be read"))
                return
            code = _error_code(data)
            if response.status == 429:
                raise RateLimited("Samsung is rate limiting lookups; try again later")
            if response.status == 400 and code == "RecaptchaRequired" and self.account_calls == 1:
                self.interactive.set()
                return
            if "recaptcha" in code.lower():
                raise Retryable("Samsung did not accept this browser's CAPTCHA verification")
            if response.status == 400 and code in ABSENT:
                result = Lookup(False)
            elif response.status in (200, 201) and data.get("status") in {"in_progress", "completed"}:
                result = Lookup(True)
                if data["status"] == "completed" and not self.hints.done():
                    self.hints.set_result({})
            elif response.status >= 500:
                raise Retryable("Samsung is temporarily unavailable")
            else:
                raise CheckError("Samsung returned an unrecognised identifier response; registration is unknown")
            if not self.reply.done():
                self.reply.set_result(result)
        except CheckError as error:
            self.fail(error)
        except Exception:
            self.fail(CheckError("Samsung returned an unreadable answer; registration is unknown"))

    def close(self):
        for future in (self.reply, self.hints, self.assessment):
            if future.done() and not future.cancelled():
                future.exception()
            else:
                future.cancel()


async def _captcha_frame(page, selector, *, visible=True):
    from patchright.async_api import Error as BrowserError
    for frame in page.frames:
        parts = urlsplit(frame.url)
        if parts.hostname in CAPTCHA_HOSTS and parts.path.startswith("/recaptcha/"):
            try:
                # Score widgets and old challenge frames can remain in the DOM.
                # A visible element inside a hidden iframe is not the live UI.
                owner = await frame.frame_element()
                if not await owner.is_visible():
                    continue
                locator = frame.locator(selector)
                if await locator.count() and (not visible or await locator.is_visible()):
                    return locator
            except BrowserError:
                continue  # Native reCAPTCHA replaces frames between audio rounds.
    return None


async def _audio(page, proxy: str | None, flow: Flow, runtime: Runtime):
    model = await _speech_model(runtime)
    deadline = time.monotonic() + 90
    previous = None
    checkbox_clicked = False
    audio_opened = False
    async with httpx.AsyncClient(proxy=proxy, timeout=25, trust_env=False) as client:
        for _ in range(MAX_AUDIO_CLIPS):
            reloaded = False
            while time.monotonic() < deadline and not flow.reply.done():
                if await _captcha_frame(page, ".rc-doscaptcha-header"):
                    raise Retryable("Google blocked the CAPTCHA challenge for this proxy session")
                if await _captcha_frame(page, "#audio-response"):
                    audio_opened = checkbox_clicked = True
                # Google may visually hide the actual <a>; its parent renders
                # the download icon. Reading href does not require clicking it.
                download = await _captcha_frame(page, ".rc-audiochallenge-tdownload-link", visible=False)
                if download:
                    link = await download.get_attribute("href")
                    if audio_opened and link and link != previous:
                        break
                    reload_button = await _captcha_frame(page, "#recaptcha-reload-button")
                    if audio_opened and previous and link == previous and reload_button and not reloaded:
                        await reload_button.click()
                        reloaded = True
                if not audio_opened:
                    audio_button = await _captcha_frame(page, "#recaptcha-audio-button")
                    if audio_button:
                        await audio_button.click()
                        audio_opened = checkbox_clicked = True
                    else:
                        for frame in page.frames:
                            parts = urlsplit(frame.url)
                            if (parts.hostname in CAPTCHA_HOSTS and parts.path.endswith("/anchor")
                                    and parse_qs(parts.query).get("size") == ["normal"]):
                                checkbox = frame.locator("#recaptcha-anchor")
                                if not checkbox_clicked and await checkbox.is_visible() and await checkbox.get_attribute("aria-checked") != "true":
                                    await checkbox.click()
                                    checkbox_clicked = True
                await asyncio.sleep(0.4)
            else:
                if flow.reply.done():
                    return
                raise Retryable("Samsung's interactive CAPTCHA did not become ready")
            parts = urlsplit(link)
            if parts.scheme != "https" or parts.hostname not in CAPTCHA_HOSTS or not parts.path.startswith("/recaptcha/"):
                raise CheckError("Samsung returned an unexpected CAPTCHA audio source")
            previous = link
            response = await client.get(link)
            if response.status_code != 200 or not 256 <= len(response.content) <= 8_000_000:
                raise Retryable("Google did not provide usable CAPTCHA audio")
            text = await asyncio.to_thread(_transcribe, response.content, model)
            field = await _captcha_frame(page, "#audio-response")
            verify = await _captcha_frame(page, "#recaptcha-verify-button")
            if not field or not verify:
                if flow.reply.done():
                    return
                raise Retryable("Samsung's CAPTCHA changed before its answer could be entered")
            await field.fill(text)
            await verify.click()
            # Native callbacks submit the assessment and retry the identifier.
            # Give those callbacks time; the DOM can disappear before the HTTP result.
            for _ in range(30):
                if flow.reply.done():
                    return
                new = await _captcha_frame(page, ".rc-audiochallenge-tdownload-link", visible=False)
                if new and await new.get_attribute("href") != previous:
                    break
                await asyncio.sleep(0.3)
        if not flow.reply.done():
            raise Retryable("Samsung's local CAPTCHA attempt did not finish")


async def _attempt(account: str, proxy: str | None, runtime: Runtime, *, headed=False) -> Lookup:
    from patchright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout, async_playwright
    flow = Flow(account)
    tasks = []
    try:
        async with async_playwright() as pw:
            with tempfile.TemporaryDirectory(prefix="samsung-browser-") as profile:
                context = await pw.chromium.launch_persistent_context(
                    profile, executable_path=browser_binary(), headless=not headed, no_viewport=True,
                    locale="en-GB", service_workers="block", proxy=proxy_options(proxy) if proxy else None,
                    args=["--ozone-platform=wayland"] if headed and sys.platform.startswith("linux")
                    and os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY") else None)
                try:
                    await context.route("**/*", flow.guard)
                    page = context.pages[0] if context.pages else await context.new_page()
                    page.set_default_timeout(20000)
                    page.on("response", flow.observe)
                    await page.goto(ORIGIN + "/", wait_until="domcontentloaded", timeout=30000)
                    name = re.compile(r"^sign in$", re.I)
                    sign_in = page.get_by_role("link", name=name).or_(page.get_by_role("button", name=name))
                    await sign_in.first.wait_for(state="visible")
                    await sign_in.first.click()
                    field = page.locator("input#account")
                    try:
                        await field.wait_for(state="visible", timeout=6000)
                    except BrowserTimeout:
                        # clicked before the page's scripts were ready, or the next page is slow
                        if await sign_in.first.is_visible():
                            await sign_in.first.click()
                        await field.wait_for(state="visible")
                    current = urlsplit(page.url)
                    await page.goto(ORIGIN + "/iam/password/reset" + ("?" + current.query if current.query else ""),
                                    wait_until="domcontentloaded", timeout=30000)
                    await page.locator("input#account").fill(account)
                    await page.get_by_role("button", name=re.compile(r"^(Next|Continue|Reset password)$", re.I)).first.click()
                    interactive = asyncio.create_task(flow.interactive.wait())
                    tasks.append(interactive)
                    await asyncio.wait({flow.reply, interactive}, timeout=35, return_when=asyncio.FIRST_COMPLETED)
                    if flow.interactive.is_set() and not flow.reply.done():
                        audio = asyncio.create_task(_audio(page, proxy, flow, runtime))
                        tasks.append(audio)
                        await asyncio.wait({flow.reply, audio}, timeout=95, return_when=asyncio.FIRST_COMPLETED)
                        if (audio.done() or headed) and not flow.reply.done():
                            # Allow Samsung's callback to complete after its widget closes.
                            with suppress(asyncio.TimeoutError):
                                await asyncio.wait_for(asyncio.shield(flow.reply), timeout=60 if headed else 12)
                            if not flow.reply.done() and audio.done() and not audio.cancelled() and isinstance(audio.exception(), CheckError):
                                raise audio.exception()
                    if not flow.reply.done():
                        raise Retryable("Samsung's browser verification did not finish")
                    result = flow.reply.result()
                    if not result.registered:
                        return result
                    try:
                        # The page normally performs this GET itself. Only retry the
                        # read in the same session if its UI has not requested it.
                        try:
                            result.details = await asyncio.wait_for(asyncio.shield(flow.hints), timeout=5)
                        except (asyncio.TimeoutError, CheckError) as error:
                            if isinstance(error, (_VerificationSent, RateLimited)):
                                raise
                            if flow.hints.done():
                                flow.hints = asyncio.get_running_loop().create_future()
                            path = flow.account_path.removesuffix("/account") + "/phones"
                            await page.evaluate("""async path => {
                                const response = await fetch(path, {credentials:'include', headers:{
                                  'Accept':'application/json','x-app-id':'yj5i8j79cw','x-locale':'en-GB',
                                  'x-device-model':'Chrome','x-page-name':'/password/reset/verifications/phone-numbers'}});
                                await response.text();
                            }""", path)
                            result.details = await asyncio.wait_for(asyncio.shield(flow.hints), timeout=12)
                    except _VerificationSent:
                        raise
                    except RateLimited:
                        runtime.limit()
                        result.warning = "Account found, but Samsung is rate limiting its masked phone options"
                    except (asyncio.TimeoutError, CheckError, BrowserError):
                        result.warning = "Account found, but Samsung's masked phone options could not be read"
                    return result
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    await context.close()
    except BrowserError as error:
        logger.debug("Samsung's browser stopped: %s", error)
        if flow.reply.done() and not flow.reply.cancelled():
            if isinstance(flow.reply.exception(), CheckError):
                raise flow.reply.exception() from None
            if flow.reply.exception() is None:
                result = flow.reply.result()
                if result.registered:
                    result.warning = "Account found, but Samsung's browser closed before masked phone options could be read"
                return result
        raise Retryable("Samsung's browser page could not be reached or did not become ready") from None
    except httpx.HTTPError:
        raise Retryable("Samsung's CAPTCHA audio could not be downloaded through this proxy") from None
    finally:
        flow.close()


async def lookup(account: str, http=None, *, headed=False) -> Lookup:
    """Run the free provider. The HTTP client's paid solver/session is never used."""
    runtime = _runtime()
    if headed and (problem := headed_problem()):
        raise CheckError(problem)

    async def run():
        if runtime.limited():
            raise RateLimited("Samsung is rate limiting lookups; try again later")
        options = await candidates(runtime)
        for index, proxy in enumerate(options):
            try:
                attempt = _attempt(account, proxy, runtime, headed=True) if headed else _attempt(account, proxy, runtime)
                result = await asyncio.wait_for(attempt, timeout=HEADED_ATTEMPT_SECONDS if headed else ATTEMPT_SECONDS)
                runtime.last_success = proxy
                if proxy:
                    runtime.cooldowns.pop(proxy, None)
                logger.info("Samsung free browser check completed after %d attempt(s)", index + 1)
                return result
            except RateLimited:
                runtime.limit()
                raise
            except (Retryable, asyncio.TimeoutError) as error:
                if proxy:
                    runtime.cooldowns[proxy] = time.monotonic() + 120
                logger.info("Samsung free browser attempt %d of %d could not complete verification: %s",
                            index + 1, len(options), error if isinstance(error, Retryable) else "it took too long")
        raise CheckError(f"Samsung verification could not be completed after {len(options)} free browser attempt(s); "
                         "registration is unknown; try again later") from None

    try:
        async with runtime.serial:
            return await asyncio.wait_for(run(), timeout=TOTAL_SECONDS)
    except asyncio.TimeoutError:
        raise CheckError("Samsung's free browser check timed out; registration is unknown") from None


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Install Samsung's free local CAPTCHA speech model (no lookup)")
    parser.add_argument("action", choices=["setup"])
    parser.parse_args()
    async def setup():
        await _speech_model(_runtime())
        print("Samsung's free speech model is ready.")
    asyncio.run(setup())
