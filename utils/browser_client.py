"""An HTTP client that looks like a real browser to bot protection, with proxy rotation.

Cloudflare and similar services block plain HTTP libraries by their TLS and HTTP/2
fingerprint, whatever the User-Agent says. curl_cffi sends exactly what a current
Chrome sends (TLS hello, HTTP/2 settings, header order and the headers themselves),
so many of those sites answer normally. Pages with a JavaScript challenge still
need a real browser.

The browser's own headers are kept on purpose: a Firefox or Safari User-Agent on
top of Chrome's fingerprint looks forged and gets blocked more, not less. Only
headers a site specifically needs should be passed in.

Requests go through the proxy pool exactly like the httpx clients
(utils.proxy_transport.send_rotating): a fast proxy, another one, then direct.
"""
import asyncio
import ipaddress
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit

from curl_cffi.const import CurlECode, CurlOpt
from curl_cffi.curl import CURL_WRITEFUNC_ERROR
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException
from curl_cffi.requests.exceptions import Timeout as CurlTimeout

from services.proxy_pool import pool
from utils import debug_log
from utils.public_hosts import NotPublic, check_public
from utils.proxy_transport import (PROXY_CONNECT_TIMEOUT, PROXY_RETRIES, REPLAYABLE_METHODS,
                                   send_rotating)

# The newest Chrome this curl_cffi version can imitate
BROWSER = "chrome"
MAX_REDIRECTS = 20  # as httpx
REDIRECTS = (301, 302, 303, 307, 308)

# Failures that happen before the request is sent: safe to resend a body elsewhere
_CONNECT_CODES = {CurlECode.COULDNT_RESOLVE_PROXY, CurlECode.COULDNT_CONNECT,
                  CurlECode.SSL_CONNECT_ERROR, CurlECode.PROXY}
_CHARSET = re.compile(r"charset=[\"']?([\w.:-]+)", re.I)
_CURL_MESSAGE = re.compile(r"curl: \(\d+\) (.*?)(?:\. See https://curl\.se\S*.*)?$", re.S)


class RequestError(Exception):
    """The request failed (no answer). The message is short and readable."""


class RequestTimeout(RequestError):
    pass


def _connect_error(error: BaseException) -> bool:
    if not isinstance(error, RequestException):
        return False
    if error.code in _CONNECT_CODES:
        return True
    return error.code == CurlECode.OPERATION_TIMEDOUT and "Connection timed out" in str(error)


def _readable(error: RequestException) -> str:
    match = _CURL_MESSAGE.search(str(error))
    return (match.group(1) if match else str(error)).strip()


# ---------------------------------------------------------------------------
# DNS: resolved here, then handed to curl
# ---------------------------------------------------------------------------
# A check that asks twenty sites at once sends twenty DNS questions at once. Some
# resolvers (a VPN's, a home router's) drop a few of a burst, and the system's own
# resolver only asks again after 5 s - the whole connect timeout. Here each try gets
# DNS_TRY_TIMEOUT, a host is asked once however many requests wait for it, and the
# address is kept for a few minutes. If this can't resolve a host, curl tries itself.

DNS_TRY_TIMEOUT = 1.0
DNS_TRIES = 3
DNS_CACHE_SECONDS = 300
DNS_PARALLEL = 32
_dns_cache: dict[str, tuple[float, str]] = {}
# Per event loop: the lookups under way (one per host) and the cap on how many at once
_dns_loops: dict[asyncio.AbstractEventLoop, tuple[dict[str, asyncio.Task], asyncio.Semaphore]] = {}


async def _lookup(host: str, limit: asyncio.Semaphore) -> Optional[str]:
    import dns.asyncresolver
    import dns.exception
    resolver = dns.asyncresolver.Resolver()
    async with limit:
        for _ in range(DNS_TRIES):
            try:
                answer = await resolver.resolve(host, "A", lifetime=DNS_TRY_TIMEOUT)
            except dns.exception.Timeout:
                continue
            except dns.exception.DNSException:
                return None  # no such host (or no IPv4): curl says so in its own words
            ttl = min(max(answer.rrset.ttl, 30), DNS_CACHE_SECONDS) if answer.rrset else DNS_CACHE_SECONDS
            address = str(answer[0])
            _dns_cache[host] = (time.monotonic() + ttl, address)
            return address
    return None


async def resolve_host(host: str) -> Optional[str]:
    """An IPv4 address for ``host``, or None (curl then resolves it the usual way)."""
    cached = _dns_cache.get(host)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    loop = asyncio.get_running_loop()
    if loop not in _dns_loops:
        for old in [old for old in _dns_loops if old.is_closed()]:
            del _dns_loops[old]
        _dns_loops[loop] = ({}, asyncio.Semaphore(DNS_PARALLEL))
    pending, limit = _dns_loops[loop]
    task = pending.get(host)
    if task is None:
        task = pending[host] = asyncio.ensure_future(_lookup(host, limit))
        task.add_done_callback(lambda _: pending.pop(host, None))
    try:
        return await asyncio.shield(task)
    except Exception:  # noqa: BLE001 - DNS here is only a shortcut
        return None


async def _refuse_redirect_home(asked: str, response: Any) -> None:
    """A site that redirects to this computer or its network gets nothing read from there
    (curl follows its redirects itself; see public_only for checking them before)."""
    final = str(response.url or "")
    if not response.history or urlsplit(final).hostname == urlsplit(asked).hostname:
        return
    try:
        await check_public(final)
    except NotPublic as e:
        raise RequestError(str(e)) from None


async def _pinned(url: str, checked: Optional[list[str]] = None) -> Optional[tuple[str, str]]:
    """("host:port", "host:port:address") for curl's RESOLVE option, so curl doesn't ask DNS itself."""
    parts = urlsplit(url)
    host = parts.hostname
    if not host or host == "localhost":
        return None
    try:
        ipaddress.ip_address(host)
        return None  # already an address
    except ValueError:
        pass
    if checked:     # IPv4 first; curl wants an IPv6 address in brackets
        address = sorted(checked, key=lambda a: ":" in a)[0]
        address = f"[{address}]" if ":" in address else address
    else:
        address = await resolve_host(host)
    if not address:
        return None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{host}:{port}", f"{host}:{port}:{address}"


@dataclass
class _Redirect:
    status_code: int


@dataclass
class BrowserResponse:
    status_code: int
    headers: Mapping[str, Any]  # case-insensitive
    content: bytes
    url: str = ""
    history: list = field(default_factory=list)

    @property
    def text(self) -> str:
        charset = _CHARSET.search(self.headers.get("content-type", ""))
        try:
            return self.content.decode(charset.group(1) if charset else "utf-8", errors="replace")
        except LookupError:  # a charset Python doesn't know
            return self.content.decode("utf-8", errors="replace")

    @classmethod
    def from_curl(cls, response: Any, body: bytes) -> "BrowserResponse":
        # curl_cffi's own (case-insensitive) headers: values can hold any characters
        # (a WordPress header has an emoji), which httpx.Headers would refuse
        headers = response.headers
        history = [_Redirect(h["status_code"] if isinstance(h, dict) else h.status_code)
                   for h in (response.history or [])]
        return cls(status_code=response.status_code, headers=headers, content=body,
                   url=str(response.url or ""), history=history)


class BrowserClient:
    """Async client with Chrome's fingerprint. ``max_body``: read at most this many
    bytes of a body (the rest is not downloaded). ``attempt_timeout``: see
    utils.proxy_transport.RotatingProxyTransport."""

    def __init__(self, *, timeout: float = 10.0, connect_timeout: float = 5.0, max_clients: int = 30,
                 verify: bool = True, follow_redirects: bool = True, max_body: Optional[int] = None,
                 retries: int = PROXY_RETRIES, attempt_timeout: Optional[float] = None,
                 impersonate: str = BROWSER, sticky: bool = False, direct: bool = False,
                 keep_cookies: bool = True, proxy: Optional[str] = None, public_only: bool = False):
        """``sticky``: every request of this client goes through the same proxy (or
        direct), for checks in several steps - a token, then the question - that a
        site ties to one address. ``direct``: never through the proxy pool (requests
        that carry the operator's own session cookies). ``keep_cookies=False``: a client
        that asks thousands of sites one request each (username search) keeps none: the
        jar would be copied into every request, slower and slower. ``proxy`` pins
        an explicitly configured proxy even when the pool is off; failure never
        falls back to a direct connection. ``public_only``: for addresses a looked-up
        site chooses; every hop must be on a public address (RequestError otherwise),
        and a direct request goes to the address that was checked."""
        if direct and proxy:
            raise ValueError("A direct client cannot use a fixed proxy")
        self._fixed_proxy = proxy
        self._public_only = public_only
        self._follow = follow_redirects
        self._timeout = timeout
        self._connect_timeout = connect_timeout
        self._max_body = max_body
        self._retries = retries
        self._attempt_timeout = attempt_timeout
        self._sticky = sticky
        self._direct = direct
        self._sticky_proxy: Optional[str] = None
        self._sticky_chosen = False
        # max_clients is curl's own concurrency cap (default 10): keep it at the caller's width
        self._session = AsyncSession(impersonate=impersonate, max_clients=max_clients, verify=verify,
                                     # public_only follows them itself, checking each
                                     allow_redirects=follow_redirects and not public_only, max_redirects=MAX_REDIRECTS,
                                     discard_cookies=not keep_cookies)
        # The addresses resolved here (see resolve_host) that this session's curl already has:
        # its requests share one DNS cache (one curl multi handle), so each host is handed over
        # once, with the request that first goes there (curl_cffi takes curl options per session
        # only; they're read before the request's first await, so they can't mix up)
        self._resolved: dict[str, str] = {}

    async def __aenter__(self) -> "BrowserClient":
        return self

    def cookie(self, name: str) -> Optional[str]:
        """A cookie a site set on this client (a sign-up page's CSRF token), whichever domain set it."""
        for item in self._session.cookies.jar:
            if item.name == name and item.value:
                return item.value
        return None

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._session.close()

    async def get(self, url: str, **kwargs) -> BrowserResponse:
        return await self.request("GET", url, **kwargs)

    async def request(self, method: str, url: str, *, headers: Optional[dict] = None, json: Any = None,
                      data: Any = None, content: Any = None) -> BrowserResponse:
        """Raises RequestTimeout or RequestError when there is no answer."""
        method = method.upper()
        body = data if data is not None else content
        if not self._public_only:
            return await self._request(method, url, headers, json, body)
        history: list = []
        while True:
            response = await self._request(method, url, headers, json, body)
            target = response.headers.get("location") if response.status_code in REDIRECTS else None
            if not (self._follow and target):
                response.history = history
                return response
            if len(history) >= MAX_REDIRECTS:
                raise RequestError("Too many redirects")
            history.append(_Redirect(response.status_code))
            url = urljoin(url, target)
            if response.status_code == 303 or (response.status_code in (301, 302) and method == "POST"):
                method, json, body = "GET", None, None

    async def _request(self, method: str, url: str, headers: Optional[dict], json: Any, body: Any) -> BrowserResponse:
        checked: Optional[list[str]] = None
        if self._public_only:
            try:
                checked = await check_public(url)
            except NotPublic as e:
                raise RequestError(str(e)) from None

        async def send(proxy: Optional[str]) -> BrowserResponse:
            with debug_log.outgoing(method, url, bool(proxy)) as done:
                return done(await self._send(method, url, headers, json, body, proxy, checked))

        try:
            if self._fixed_proxy:
                return await send(self._fixed_proxy)
            if self._direct:
                return await send(None)
            if self._sticky:
                return await self._send_sticky(send, method)
            return await send_rotating(send, replayable=method in REPLAYABLE_METHODS,
                                       connect_error=_connect_error, retries=self._retries,
                                       attempt_timeout=self._attempt_timeout)
        except CurlTimeout as e:
            raise RequestTimeout("Timeout") from e
        except RequestException as e:
            raise RequestError(_readable(e)) from e

    async def _send_sticky(self, send, method: str) -> BrowserResponse:
        if not self._sticky_chosen:
            self._sticky_chosen = True
            self._sticky_proxy = pool.pick() if pool.enabled() else None
        url = self._sticky_proxy
        if not url:
            return await send(None)
        proxy = pool.acquire(url)
        start = time.monotonic()
        try:
            response = await send(url)
        except Exception as e:  # noqa: BLE001
            pool.report(url, ok=False)
            if not (method in REPLAYABLE_METHODS or _connect_error(e)):
                raise  # the body may have been sent: don't send it twice
            self._sticky_proxy = None  # the proxy failed: the rest of the check goes direct
            return await send(None)
        finally:
            pool.release(proxy)
        pool.report(url, ok=True, latency=time.monotonic() - start)
        return response

    async def _send(self, method, url, headers, json, data, proxy, checked=None) -> BrowserResponse:
        body = bytearray()
        cut = False

        def collect(chunk: bytes):
            nonlocal cut
            body.extend(chunk)
            if self._max_body and len(body) >= self._max_body:
                cut = True
                return CURL_WRITEFUNC_ERROR  # stop downloading: we have enough
            return len(chunk)

        connect = PROXY_CONNECT_TIMEOUT if proxy and not self._fixed_proxy else self._connect_timeout
        pinned = None if proxy else await _pinned(url, checked)  # through a proxy, the proxy resolves
        if pinned and self._resolved.get(pinned[0]) != pinned[1]:
            self._resolved[pinned[0]] = pinned[1]
            self._session.curl_options = {CurlOpt.RESOLVE: [pinned[1]]}
        elif self._session.curl_options:
            self._session.curl_options = {}
        try:
            response = await self._session.request(
                method, url, headers=headers, json=json, data=data, proxy=proxy,
                timeout=(connect, self._timeout), content_callback=collect)
        except RequestException as e:
            if not (cut and e.code == CurlECode.WRITE_ERROR and e.response is not None):
                raise
            response = e.response
        await _refuse_redirect_home(url, response)
        content = bytes(body[:self._max_body]) if self._max_body else bytes(body)
        return BrowserResponse.from_curl(response, content)
