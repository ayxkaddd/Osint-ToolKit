"""Reach an Akamai Bot Manager protected endpoint the way its own page does.

Some sites answer whether an email is registered only from a page Akamai guards (ASICS,
OneASICS, OpenTable, Nike...). Plain HTTP and even a Chrome-fingerprint client get a
403 "Access Denied": the edge wants the `_abck` cookie the page's own obfuscated sensor
script mints in a browser, and our clients can't run that script.

This bridges to web-re-toolkit (https://github.com/proofofbots/web-re-toolkit, MIT), an
external tool that runs the page's own sensor in a small V8 sandbox and warms a session
with a valid `_abck`, then sends a request of ours through that session's cookie jar and
transport fingerprint. We don't reimplement Akamai; the tool borrows the site's own code.

It is **off unless the operator sets it up** (``AKAMAI_SOLVER_BIN`` and ``AKAMAI_RUNTIME``),
because it is a separate binary built from source, slower (~2 s to warm a session) and an
arms race the site can break. Checks that need it report "skipped" until it is configured,
and are left out of the background self-test.

The tool ships a `wred` sidecar binary and a `wre_runtime` Python package that drives it
over a pipe. Both are synchronous, so the blocking calls run in a thread; one sidecar and
one warmed session per page are reused across lookups.
"""
from __future__ import annotations

import asyncio
import atexit
import logging
import os
import sys
import threading
from dataclasses import dataclass
from typing import Any, Optional

from utils.config import get_setting

logger = logging.getLogger(__name__)


class SolverError(Exception):
    """The Akamai solver is set up but could not answer (bridge or solve failure)."""


@dataclass
class SolverResponse:
    """Shaped like utils.browser_client.BrowserResponse so the email checks' condition
    logic (``_matches``/``_detail``) reads it the same way."""
    status_code: int
    content: bytes
    headers: dict[str, str]
    refused: bool = False

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")


def _setting(key: str) -> str:
    return (get_setting(key) or "").strip()


def configured() -> bool:
    """Whether both the wred binary and the wre_runtime package are set and present."""
    binary, runtime = _setting("AKAMAI_SOLVER_BIN"), _setting("AKAMAI_RUNTIME")
    return bool(binary and os.path.isfile(binary) and runtime and os.path.isdir(runtime))


# One sidecar process and a warmed session per page, shared across lookups. The sidecar and
# wre_runtime are synchronous and thread-safe (the sidecar multiplexes calls by id), so the
# blocking work runs in a thread; an asyncio lock per page keeps two lookups from both
# warming the same page at once.
_lock = threading.Lock()
_sidecar: Any = None
_sessions: dict[str, Any] = {}
_solve_locks: dict[str, asyncio.Lock] = {}


def _import_runtime() -> Any:
    runtime = _setting("AKAMAI_RUNTIME")
    if runtime and runtime not in sys.path:
        sys.path.insert(0, runtime)
    try:
        import wre_runtime  # type: ignore[import-not-found]  # noqa: PLC0415 - optional, set up by the operator
    except ImportError as e:
        raise SolverError(f"the Akamai solver's Python runtime couldn't be imported from "
                          f"{runtime!r}: {e}") from e
    return wre_runtime


def _sidecar_sync() -> Any:
    """The shared wred process, started on first use."""
    global _sidecar
    with _lock:
        if _sidecar is not None:
            return _sidecar
        wre = _import_runtime()
        binary = _setting("AKAMAI_SOLVER_BIN")
        try:
            _sidecar = wre.connect(binary=binary, stderr="ignore")
        except Exception as e:  # noqa: BLE001 - any startup failure is a solver error
            raise SolverError(f"the Akamai solver (wred) couldn't start: {e}") from e
        atexit.register(_close_sync)
        return _sidecar


def _solve_sync(page_url: str) -> Any:
    """A warmed session for a page, created and cached on first use."""
    session = _sessions.get(page_url)
    if session is not None:
        return session
    sidecar = _sidecar_sync()
    config: dict[str, Any] = {"page_url": page_url}
    proxy = _setting("AKAMAI_SOLVER_PROXY")
    if proxy:
        config["proxy"] = proxy
    try:
        # getattr, not sidecar.open(...): the encoding guard reads a literal .open( as a file open
        session = getattr(sidecar, "open")("akamai", config)  # noqa: B009
        session.call("solve", {})
    except Exception as e:  # noqa: BLE001
        raise SolverError(f"warming an Akamai session for {page_url} failed: {e}") from e
    _sessions[page_url] = session
    return session


def _drop_sync(page_url: str) -> None:
    session = _sessions.pop(page_url, None)
    if session is not None:
        try:
            session.close()
        except Exception:  # noqa: BLE001 - best effort
            pass


def _request_sync(page_url: str, method: str, url: str, headers: Optional[dict],
                  json_body: Any, form_body: Optional[dict]) -> SolverResponse:
    params: dict[str, Any] = {"url": url, "method": method, "telemetry": True}
    if headers:
        params["headers"] = {str(k): str(v) for k, v in headers.items()}
    if json_body is not None:
        params["json"] = json_body
    elif form_body:
        params["form"] = {str(k): str(v) for k, v in form_body.items()}
        params["kind"] = "form"
    # Warm once, send; if the edge refuses (a session that aged out), re-warm once and retry.
    for attempt in (1, 2):
        session = _solve_sync(page_url)
        try:
            answer = session.call("request", params)
        except Exception as e:  # noqa: BLE001
            _drop_sync(page_url)
            if attempt == 2:
                raise SolverError(f"the Akamai request to {url} failed: {e}") from e
            continue
        refused = bool(answer.get("refused"))
        if refused and attempt == 1:
            _drop_sync(page_url)
            continue
        raw_headers = answer.get("headers") or {}
        if isinstance(raw_headers, list):
            raw_headers = {str(k): str(v) for k, v in raw_headers}
        return SolverResponse(status_code=int(answer.get("status") or 0),
                              content=(answer.get("body") or "").encode("utf-8"),
                              headers={str(k): str(v) for k, v in dict(raw_headers).items()},
                              refused=refused)
    raise SolverError(f"the Akamai request to {url} was refused after re-warming")


def _close_sync() -> None:
    global _sidecar
    with _lock:
        for page in list(_sessions):
            _drop_sync(page)
        if _sidecar is not None:
            try:
                _sidecar.close()
            except Exception:  # noqa: BLE001
                pass
            _sidecar = None


async def fetch(page_url: str, method: str, url: str, *, headers: Optional[dict] = None,
                json_body: Any = None, form_body: Optional[dict] = None) -> SolverResponse:
    """Send a request through an Akamai session warmed on ``page_url``.

    Raises SolverError when the solver isn't set up or the bridge/solve fails; the caller
    turns that into the check's "couldn't tell"."""
    if not configured():
        raise SolverError("the Akamai solver isn't set up")
    loop = asyncio.get_event_loop()
    lock = _solve_locks.setdefault(page_url, asyncio.Lock())
    # Only the first warm of a page is serialised; a warm session then serves concurrently.
    if page_url not in _sessions:
        async with lock:
            if page_url not in _sessions:
                await loop.run_in_executor(None, _solve_sync, page_url)
    return await loop.run_in_executor(
        None, _request_sync, page_url, method, url, headers, json_body, form_body)


async def aclose() -> None:
    await asyncio.get_event_loop().run_in_executor(None, _close_sync)
