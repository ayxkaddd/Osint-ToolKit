"""Reach a Cloudflare-challenged endpoint the way a browser would.

Some sites answer whether an email is registered only from behind Cloudflare's
"Just a moment..." JS / managed challenge: plain and even Chrome-fingerprint clients
get the 403 interstitial, because the edge wants the ``cf_clearance`` cookie the
challenge only mints after running its JavaScript in a real browser.

This bridges to cloudflare-challenge-solver
(https://github.com/proofofbots/cloudflare-challenge-solver, MIT) - the ``cf-solve``
binary - which solves the challenge in a small V8 sandbox (no browser) and prints the
request headers to reuse, the ``cf_clearance`` cookie among them. The cookie is bound to
the exit address it solved from, so we solve through one proxy-pool proxy and send the
check's real request back through that same proxy, with the same user agent. Cloudflare
isn't reimplemented; the tool runs the challenge's own script.

It is **off unless the operator sets it up** (``CLOUDFLARE_SOLVER_BIN``, the built
``cf-solve`` binary), because it is a separate binary built from source, slower (a solve
is a few seconds) and an arms race the edge can break. Checks that need it report
"skipped" until it is configured, and are left out of the background self-test.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from services.proxy_pool import pool
from utils.config import get_setting

logger = logging.getLogger(__name__)

# A cf_clearance cookie lasts ~30 min; re-solve well before that, and on any refusal.
CLEARANCE_TTL = 20 * 60
SOLVE_TIMEOUT = 50.0        # one solve, including the proxy round trips
BROWSER = "chrome"


class SolverError(Exception):
    """The Cloudflare solver is set up but could not answer (solve or request failed)."""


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


@dataclass
class _Clearance:
    cookie: str                       # the whole Cookie header line, cf_clearance among it
    user_agent: str
    proxy: Optional[str]              # the exact proxy the cookie is bound to (same on replay)
    obtained: float = field(default_factory=time.monotonic)

    def stale(self) -> bool:
        return time.monotonic() - self.obtained > CLEARANCE_TTL


def _setting(key: str) -> str:
    return (get_setting(key) or "").strip()


def configured() -> bool:
    """Whether the cf-solve binary is set and present."""
    binary = _setting("CLOUDFLARE_SOLVER_BIN")
    return bool(binary and os.path.isfile(binary))


_sessions: dict[str, _Clearance] = {}
_solve_locks: dict[str, asyncio.Lock] = {}


def _parse_clearance(stdout: str) -> tuple[Optional[str], Optional[str]]:
    """The cookie line and the user agent from cf-solve --clearance output (``name: value``
    headers in Chrome's order)."""
    cookie = user_agent = None
    for line in stdout.splitlines():
        name, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = name.strip().lower(), value.strip()
        if key == "cookie":
            cookie = value
        elif key == "user-agent":
            user_agent = value
    return cookie, user_agent


SOLVE_PROXY_TRIES = 3          # free/residential proxies vary; try a few before giving up


async def _solve_once(binary: str, page_url: str, proxy: Optional[str]) -> _Clearance:
    argv = [binary, page_url, "--clearance", "--wait", "25"]
    if proxy:
        argv += ["--proxy", proxy]
    try:
        process = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(process.communicate(), timeout=SOLVE_TIMEOUT)
    except asyncio.TimeoutError as e:
        raise SolverError(f"the Cloudflare solve of {page_url} timed out") from e
    except OSError as e:
        raise SolverError(f"the Cloudflare solver ({binary}) couldn't run: {e}") from e
    cookie, user_agent = _parse_clearance(out.decode("utf-8", "replace"))
    if process.returncode != 0 or not cookie or "cf_clearance" not in cookie:
        tail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no cf_clearance returned"]
        raise SolverError(f"the Cloudflare solve of {page_url} failed: {tail[0][:200]}")
    return _Clearance(cookie=cookie, user_agent=user_agent or "", proxy=proxy)


async def _solve(page_url: str) -> _Clearance:
    """Run cf-solve on the page and keep the cf_clearance it prints. Through the proxy pool
    it retries on a different proxy when one is slow or dead; a direct solve is tried once."""
    binary = _setting("CLOUDFLARE_SOLVER_BIN")
    if not pool.enabled():
        return await _solve_once(binary, page_url, None)
    last: SolverError = SolverError(f"no proxy could solve {page_url}")
    for _ in range(SOLVE_PROXY_TRIES):
        try:
            return await _solve_once(binary, page_url, pool.pick())
        except SolverError as e:
            last = e
    raise last


async def _clearance(page_url: str) -> _Clearance:
    existing = _sessions.get(page_url)
    if existing is not None and not existing.stale():
        return existing
    lock = _solve_locks.setdefault(page_url, asyncio.Lock())
    async with lock:
        existing = _sessions.get(page_url)
        if existing is not None and not existing.stale():
            return existing
        clearance = await _solve(page_url)
        _sessions[page_url] = clearance
        return clearance


def _refused(response_text: str, status: int) -> bool:
    """A Cloudflare block or a re-served challenge (an aged-out clearance)."""
    head = response_text[:1500].lower()
    return status in (403, 429, 503) and ("just a moment" in head or "cf-mitigated" in head
                                           or "challenge-platform" in head or "attention required" in head)


async def _send(clearance: _Clearance, method: str, url: str, headers: Optional[dict],
                json_body: Any, form_body: Optional[dict]) -> SolverResponse:
    merged = {"User-Agent": clearance.user_agent, **{str(k): str(v) for k, v in (headers or {}).items()}}
    # keep any Cookie the check sets, with cf_clearance appended
    merged["Cookie"] = (merged["Cookie"] + "; " + clearance.cookie) if merged.get("Cookie") else clearance.cookie
    async with AsyncSession(impersonate=BROWSER, verify=True) as session:
        try:
            response = await session.request(
                method, url, headers=merged, json=json_body,
                data=form_body if json_body is None else None,
                proxy=clearance.proxy, timeout=25, allow_redirects=True)
        except RequestException as e:
            raise SolverError(f"the Cloudflare-cleared request to {url} failed: {str(e)[:200]}") from e
    body = response.content or b""
    return SolverResponse(status_code=response.status_code, content=body,
                          headers={str(k): str(v) for k, v in dict(response.headers).items()},
                          refused=_refused(body.decode("utf-8", "replace"), response.status_code))


async def fetch(page_url: str, method: str, url: str, *, headers: Optional[dict] = None,
                json_body: Any = None, form_body: Optional[dict] = None) -> SolverResponse:
    """Send a request to ``url`` with a Cloudflare clearance solved on ``page_url``.

    Raises SolverError when the solver isn't set up or the solve/request fails; the caller
    turns that into the check's "couldn't tell"."""
    if not configured():
        raise SolverError("the Cloudflare solver isn't set up")
    clearance = await _clearance(page_url)
    response = await _send(clearance, method, url, headers, json_body, form_body)
    if response.refused:                       # clearance aged out or was rejected: re-solve once
        _sessions.pop(page_url, None)
        clearance = await _clearance(page_url)
        response = await _send(clearance, method, url, headers, json_body, form_body)
    return response


async def clearance(page_url: str) -> _Clearance:
    """A solved Cloudflare clearance for ``page_url`` (its ``cookie``, ``user_agent`` and the
    ``proxy`` it is bound to), cached and re-solved when stale. For a check that must drive
    several requests of its own on one session (sends them through ``proxy`` with ``cookie``)."""
    if not configured():
        raise SolverError("the Cloudflare solver isn't set up")
    return await _clearance(page_url)


def drop(page_url: str) -> None:
    """Forget a cached clearance (e.g. after the edge refused it), so the next call re-solves."""
    _sessions.pop(page_url, None)


async def aclose() -> None:
    """Nothing persistent to close (each solve is its own short-lived process)."""
    _sessions.clear()
