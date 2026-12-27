"""debug.log: what happened inside, for a bug report (``python main.py --debug``, the
switch in Settings, or DEBUG_LOG=true).

People attach it to public issues, so what it leaves out matters most: nothing is written that
isn't put through ``redact`` first, tracebacks included. Keys and logins from .env, what was
searched, emails, phone numbers, tokens and cookies are replaced, and web addresses are cut to
their host. Names a site wrote in its own error text can still get through, so the file says at
its top to read it before posting.

The console's log stays as it is. Nothing here does anything until ``start``, and ``stop`` undoes it.
"""
import importlib.metadata
import locale
import logging
import logging.handlers
import os
import platform
import re
import secrets
import shutil
import threading
import time
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qsl, quote, quote_plus

import httpx

from utils.config import all_settings, get_setting, owner_only
from utils.version import toolkit_version

LOG_PATH = Path("debug.log")
MAX_BYTES = 5 * 1024 * 1024
ENV_FLAG = "OSINT_DEBUG"        # set by --debug (utils/launch.py), for this run only

NOTICE = """\
OSINT toolkit debug log. Keys, logins, searched values, emails and phone numbers are taken out,
but a name in a site's own words can remain: READ THIS FILE BEFORE YOU POST IT.
"""

# Our loggers, logged in full; other libraries only say what went wrong
OURS = ("main", "auth", "routes", "services", "utils", "plugins")
# These log messages, people and accounts they read: the file gets their words without the values
WITHOUT_VALUES = ("services.vk_history_service", "services.telethon_media_service", "services.funstat_service",
                  "services.tme_service", "telethon")
PACKAGES = ("fastapi", "starlette", "uvicorn", "pydantic", "httpx", "curl_cffi", "telethon", "pillow",
            "playwright", "patchright")

# Parameters that say how to look something up, not what
OPTIONS = {"type", "page", "pagesize", "limit", "offset", "cursor", "kind", "checks", "tags", "show", "format",
           "service_name", "method_name", "note_type", "provider", "providers", "mailbox_providers", "priority_sites",
           "only_sites", "categories", "deep", "follow_clues", "max_depth", "max_followed", "extract_profile",
           "include_duckduckgo", "check_mailboxes", "fetch_replies", "context_size", "investigation",
           "investigation_id", "load_result", "result_id", "parent_result_id", "retry_of", "force", "log", "download",
           "input_type", "engines", "plugin_id", "actions", "section", "extras", "refresh", "premium", "max_messages"}
# Asked for every site a page shows; what they name isn't searched and would push out what is
QUIET_PATHS = ("/static/", "/api/oi/icon")
SEARCHED_MAX = 500

# A message is cut to this, after redacting; a traceback keeps its end
TEXT_MAX = 4000
TRACE_MAX = 12_000
RAW_MAX = 100_000

logger = logging.getLogger(__name__)
_request_id: ContextVar[str] = ContextVar("debug_request_id", default="-")
_lock = threading.Lock()
_switching = threading.Lock()
_searched: "OrderedDict[str, None]" = OrderedDict()
_searched_re: Optional[re.Pattern] = None
_secrets_for: Optional[Mapping] = None
_secrets: tuple[Optional[re.Pattern], dict[str, str]] = (None, {})
_handler: Optional["_DebugFile"] = None
_undo: list = []


# ---------------------------------------------------------------------------
# What is kept out
# ---------------------------------------------------------------------------

_URL = re.compile(r"\b([a-z][a-z0-9+.-]{1,15}://)(?:[^\s/@'\"<>]{0,300}@)?([^\s/?#'\"<>]{1,300})[^\s'\"<>]*", re.I)
_ENCODED_URL = re.compile(r"\bhttps?%3a%2f%2f[^\s'\"<>]*", re.I)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}(?:@|%40)[\w-]{1,63}(?:\.[\w-]{1,63}){1,6}")
_JWT = re.compile(r"\beyJ[\w-]{5,}(?:\.[\w-]+){0,2}")
_TOKEN = re.compile(r"(?<![\w-])(?=[\w-]{0,200}\d)[\w-]{32,}")
_COOKIE = re.compile(r"\b((?:set-)?cookies?|authorization)(['\"]?\s{0,5}[:=])[^\n]+", re.I)
_KEY_VALUE = re.compile(r"\b((?:api|access|x)?[_-]?(?:key|token|password|secret))(['\"]?\s{0,5}[:=]\s{0,5}['\"]?)"
                        r"[^\s'\",;(){}]{6,}", re.I)
_PHONE = re.compile(r"(?<![\w+])(?:\+|%2B)\d[\d ().-]{5,20}\d|(?<![\w.])\(?0\d[\d ()-]{6,14}\d", re.I)
_NUMBER = re.compile(r"(?<!\d)\d{8,}(?!\d)")
_PYDANTIC = re.compile(r"input_value=.{0,500}?, input_type=", re.S)

_ENV_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSW|COOKIE|JWT|PROXY", re.I)


def _any_of(values: Iterable[str], flags: int = 0, words: bool = False) -> Optional[re.Pattern]:
    found = "|".join(re.escape(v) for v in sorted(set(values), key=len, reverse=True))
    if not found:
        return None
    # [^\W_]: a letter or digit of any alphabet ("_" and "." are common beside a username)
    return re.compile(rf"(?<![^\W_])(?:{found})(?![^\W_])" if words else found, flags)


def _secret_values() -> tuple[Optional[re.Pattern], dict[str, str]]:
    """Every value in .env (whatever it is) and the environment's keys, by what each is called."""
    global _secrets, _secrets_for
    saved = all_settings()
    if saved is not _secrets_for:
        names: dict[str, str] = {}
        environment = {k: v for k, v in os.environ.items() if _ENV_SECRET.search(k)}
        for name, value in {**environment, **saved}.items():
            if not value or len(value) < 6:
                continue
            names.setdefault(value, name)
            # a cookie header or an exported session: its parts are secrets too
            for part in re.findall(r"[\w%.~+/-]{16,}", value):
                names.setdefault(part, name)
        _secrets, _secrets_for = (_any_of(names), names), saved
    return _secrets


def _host_only(match: re.Match) -> str:
    """An address cut to its host; the comma or colon a sentence put after it stays."""
    whole = match.group()
    end = whole[len(whole.rstrip(".,;:!)")):]
    return match[1] + match[2].rstrip(".,;:!)") + end


def redact(text: str) -> str:
    """``text`` without keys, logins, people and what was searched."""
    home = str(Path.home())
    if len(home) > 1:
        for path in {home, home.replace("\\", "\\\\")}:
            text = text.replace(path, "~")
    pattern, names = _secret_values()
    if pattern:
        text = pattern.sub(lambda m: f"[{names[m.group()]}]", text)
    text = _PYDANTIC.sub("input_value=[hidden], input_type=", text)
    text = _COOKIE.sub(r"\1\2 [hidden]", text)
    text = _KEY_VALUE.sub(r"\1\2[hidden]", text)
    if searched_re := _searched_re:
        text = searched_re.sub("[searched]", text)
    text = _URL.sub(_host_only, text)
    text = _ENCODED_URL.sub("[address]", text)
    text = _EMAIL.sub("[email]", text)
    text = _JWT.sub("[token]", text)
    text = _TOKEN.sub("[token]", text)
    text = _PHONE.sub("[phone]", text)
    return _NUMBER.sub("[number]", text)


def _forms(value: str) -> set[str]:
    """How a searched value can appear: whole, an email's name, each word of a name, in an address."""
    value = value.strip()
    found = {value}
    if "@" in value:
        found.add(value.split("@")[0])
    if value.lstrip("+").replace(" ", "").isdigit():
        found.add(re.sub(r"\D", "", value))
    found.update(word for word in value.split() if len(word) > 3)
    found.update({quote(v, safe="") for v in found} | {quote_plus(v) for v in found})
    return {v for v in found if 2 < len(v) <= 300}


def searched(value: Any) -> None:
    """``value`` (a text, or a list, mapping or model of them) was looked up: not in the file."""
    global _searched_re
    if _handler is None or value is None or isinstance(value, bool):
        return
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, Mapping):
        value = [v for k, v in value.items() if str(k).lower() not in OPTIONS]
    if isinstance(value, (list, tuple, set)):
        for item in list(value)[:SEARCHED_MAX]:
            searched(item)
        return
    if not isinstance(value, (str, int)):
        return
    with _lock:
        forms = _forms(str(value))
        new = not forms <= _searched.keys()
        for form in forms:
            _searched.pop(form, None)
            _searched[form] = None
        while len(_searched) > SEARCHED_MAX * 4:
            _searched.popitem(last=False)
        if new:
            _searched_re = _any_of(_searched, re.I, words=True)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def info() -> str:
    """What this is running on, for a report (also ``python main.py --info``)."""
    versions = []
    for name in PACKAGES:
        try:
            versions.append(f"{name} {importlib.metadata.version(name)}")
        except importlib.metadata.PackageNotFoundError:
            versions.append(f"{name} missing")
    return (f"Toolkit: {toolkit_version()}\n"
            f"System: {platform.platform()}, text encoding {locale.getpreferredencoding(False)}\n"
            f"Python: {platform.python_version()} ({platform.python_implementation()})\n"
            f"Packages: {', '.join(versions)}\n")


def _is(name: str, roots: Iterable[str]) -> bool:
    return any(name == root or name.startswith(root + ".") for root in roots)


class _DebugFile(logging.handlers.RotatingFileHandler):
    """Every new file starts with the notice and the versions, also after a rotation."""

    def _open(self):
        descriptor = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        stream = os.fdopen(descriptor, "a", encoding="utf-8", errors="backslashreplace")
        owner_only(self.baseFilename)
        if os.fstat(descriptor).st_size == 0:
            stream.write(f"{NOTICE}\nStarted: {datetime.now().astimezone().isoformat(timespec='seconds')}\n{info()}\n")
            stream.flush()
        return stream

    def filter(self, record: logging.LogRecord) -> bool:
        if _is(record.name, ("telethon",)):
            return record.levelno >= logging.ERROR
        return _is(record.name, OURS) or record.levelno >= logging.WARNING

    def format(self, record: logging.LogRecord) -> str:
        # not record.exc_text: the console's formatter shares that one
        try:
            message = str(record.msg) if _is(record.name, WITHOUT_VALUES) else record.getMessage()
        except Exception:       # noqa: BLE001 - a wrong log call is not worth losing the line
            message = str(record.msg)
        text = redact(message[:RAW_MAX])
        text = text if len(text) <= TEXT_MAX else text[:TEXT_MAX] + " [...]"
        if record.exc_info and record.exc_info[0]:
            trace = redact(logging.Formatter().formatException(record.exc_info)[-RAW_MAX:])
            text += "\n" + (trace if len(trace) <= TRACE_MAX else "[...] " + trace[-TRACE_MAX:])
        at = time.strftime("%H:%M:%S", time.localtime(record.created))
        return (f"{at}.{int(record.msecs):03d} {record.levelname:<7} {_request_id.get()} {record.name}: "
                + text.replace("\n", "\n    "))


def asked_for() -> bool:
    return any((value or "").strip().lower() in ("1", "true", "yes", "on")
               for value in (os.environ.get(ENV_FLAG), get_setting("DEBUG_LOG")))


def active() -> bool:
    return _handler is not None


def start(path: Path = LOG_PATH) -> bool:
    """Write the debug log from now on; the last run's is kept as debug.log.1."""
    global _handler
    if _handler is not None:
        return True
    try:
        handler = _DebugFile(path, maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8", delay=True)
        if path.exists() and path.stat().st_size:
            handler.doRollover()
        handler.stream = handler.stream or handler._open()
    except OSError as e:
        logger.warning("The debug log can't be written: %s", e.strerror or e)
        return False
    _handler = handler
    root = logging.getLogger()
    # our debug lines are for the file: the console keeps showing what it did
    for other in root.handlers:
        if other.level < logging.INFO:
            _undo.append(lambda h=other, level=other.level: h.setLevel(level))
            other.setLevel(logging.INFO)
    for name in OURS:
        ours = logging.getLogger(name)
        _undo.append(lambda log=ours, level=ours.level: log.setLevel(level))
        ours.setLevel(logging.DEBUG)
    # uvicorn doesn't pass its records on, and it is the one that logs a crashed request
    server = logging.getLogger("uvicorn")
    for target in [root] if server.propagate else [root, server]:
        target.addHandler(handler)
        _undo.append(lambda log=target: log.removeHandler(handler))
    _watch_httpx()
    return True


def stop() -> None:
    global _handler, _searched_re
    while _undo:
        _undo.pop()()
    if _handler:
        _handler.close()
    _handler, _searched_re = None, None
    _searched.clear()


def switch(on: bool) -> bool:
    """Turned on or off while the app runs (Settings). False when the file can't be written."""
    with _switching:
        if on == active():
            return True
        if not on:
            stop()
            return True
        if not start():
            return False
        describe_setup()
        logger.info("Writing a debug log to %s: read it before you post it", LOG_PATH.resolve())
        return True


def describe_setup() -> None:
    """How this toolkit is set up, by name only: settings, tools, proxies."""
    if _handler is None:
        return
    from services.pluginkit.constants import LOGIN_KEYS
    saved = {k: v for k, v in all_settings().items() if v and k not in LOGIN_KEYS}
    logger.debug("Settings set: %s", ", ".join(sorted(saved)) or "none")
    tools = {k: v for k, v in saved.items() if k.endswith(("_PATH", "_BIN"))}
    tools |= {name: name for name in ("google-chrome-stable", "google-chrome", "chromium", "git", "go")}
    logger.debug("Programs: %s", ", ".join(
        f"{name} {'found' if shutil.which(value) or os.path.exists(value) else 'not found'}"
        for name, value in sorted(tools.items())))


# ---------------------------------------------------------------------------
# Requests, in and out
# ---------------------------------------------------------------------------

class RequestLog:
    """A line for each request the app answered, by its route (never the address: it can name
    who was searched). What is logged while it runs carries its ID."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or _handler is None:
            await self.app(scope, receive, send)
            return
        _request_id.set(secrets.token_hex(3))
        quiet = scope["path"].startswith(QUIET_PATHS)
        if not quiet:
            query = scope.get("query_string", b"").decode("latin-1")
            searched([value for name, value in parse_qsl(query) if name.lower() not in OPTIONS])
        started, status, failed = time.monotonic(), 0, ""

        async def watched(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, watched)
        except BaseException as e:
            failed = f", failed ({type(e).__name__})"
            raise
        finally:
            if not quiet or status >= 400:
                logger.debug("%s %s %s%s, %d ms", scope["method"], _route(scope, status), status or "no answer", failed,
                             (time.monotonic() - started) * 1000)


def _route(scope, status: int) -> str:
    pattern = getattr(scope.get("route"), "path", "")
    if pattern:
        return pattern
    if scope["path"].startswith("/static/"):
        return "/static"
    # the login, setup and other-site checks answer before a route is chosen
    return "(no such page)" if status == 404 else "(answered before its route)"


@contextmanager
def outgoing(method: str, url: Any, proxied: bool):
    """Around one request to a site: ``return done(response)`` in it. Logs the host, how it
    ended and how long it took."""
    if _handler is None:
        yield lambda response: response
        return
    started, status = time.monotonic(), "no answer"

    def done(response):
        nonlocal status
        status = str(response.status_code)
        return response

    try:
        yield done
    except BaseException as e:
        status = type(e).__name__
        raise
    finally:
        logger.debug("-> %s %s %s, %d ms%s", method, url, status, (time.monotonic() - started) * 1000,
                     ", proxy" if proxied else "")


def _watch_httpx() -> None:
    """httpx has no hook that also sees failures: its two transports, which every client of the
    toolkit ends in, are wrapped while the log is on."""
    def proxied(transport) -> bool:
        return "Proxy" in type(getattr(transport, "_pool", None)).__name__

    asked, asked_async = httpx.HTTPTransport.handle_request, httpx.AsyncHTTPTransport.handle_async_request

    def handle_request(self, request):
        with outgoing(request.method, request.url, proxied(self)) as done:
            return done(asked(self, request))

    async def handle_async_request(self, request):
        with outgoing(request.method, request.url, proxied(self)) as done:
            return done(await asked_async(self, request))

    httpx.HTTPTransport.handle_request = handle_request
    httpx.AsyncHTTPTransport.handle_async_request = handle_async_request

    def undo():
        httpx.HTTPTransport.handle_request = asked
        httpx.AsyncHTTPTransport.handle_async_request = asked_async
    _undo.append(undo)

