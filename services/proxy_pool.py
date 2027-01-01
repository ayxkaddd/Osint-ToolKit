"""A pool of outbound proxies for the scraping modules.

Proxies come from two places: a list the operator pastes in Settings
(``assets/proxies.txt``) and, when that is empty or thin, free proxies fetched
from public lists. Public proxies are slow and mostly dead, so the pool only
ever hands out ones that passed a recent, fast health check. All fetching and
checking happens in the background (primed in the app lifespan, then refreshed
on a timer) so it never runs inside a user's lookup.

``utils.proxy_transport`` turns the pool into an httpx transport (and CLI env)
that rotates across the healthy proxies and falls back to a direct connection
whenever the pool is empty or a proxy fails - which keeps a lookup's runtime
from regressing when proxies are poor.
"""
import asyncio
import logging
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx

from utils.config import get_setting

logger = logging.getLogger(__name__)

PROXY_FILE = Path("assets/proxies.txt")
# A proxy provider's session in the login (user-country-us-session-ab12): another name, another address
SESSION = re.compile(r"((?:^|[-_.:])sess(?:ion|id)[-_])([A-Za-z0-9]{1,64})", re.I)

VALID_SCHEMES = ("http", "https", "socks4", "socks5", "socks5h")
CLI_SCHEMES = ("http", "https", "socks5", "socks5h")

# (url, default scheme for bare ip:port lines). monosans/proxy-list is re-checked
# and updated often; all.txt (~40 KB) has every proxy with its scheme
# (http://, socks4://, socks5://) - the JSON version is ~25x bigger and only adds
# geolocation. Overridable with the PROXY_SOURCES setting (comma-separated URLs).
DEFAULT_SOURCES = [
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/all.txt", "http"),
]

# Off unless the operator turns it on: free proxies make lookups slower and some
# sites block them, so fewer accounts are found than with a direct connection.
ENABLED_BY_DEFAULT = False


def _flag(key: str, default: bool) -> bool:
    value = (get_setting(key) or ("true" if default else "false")).strip().lower()
    return value in ("1", "true", "yes", "on")


def parse_proxy(raw: str, default_scheme: str = "http") -> Optional[str]:
    """Normalise one line to ``scheme://[user:pass@]host:port`` or return None."""
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    if "://" not in raw:
        raw = f"{default_scheme}://{raw}"
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    if parsed.scheme not in VALID_SCHEMES or not parsed.hostname or not parsed.port:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def new_session(proxy: str) -> str:
    """The same proxy under a new session name of the same shape; unchanged when its login has none."""
    login, at, server = proxy.rpartition("@")
    scheme, sep, login = login.partition("://")

    def other(match):
        letters = "0123456789" if match[2].isdigit() else "abcdefghijklmnopqrstuvwxyz0123456789"
        return match[1] + "".join(random.choices(letters, k=len(match[2])))
    return scheme + sep + SESSION.sub(other, login, count=1) + at + server


def other_addresses(count: int) -> list[str]:
    """Proxies to ask a site through once it refused this computer's address: the operator's own
    list, each in a new session, else the pool's when it is on. Empty when there are none."""
    try:
        lines = PROXY_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    saved = [url for line in lines if (url := parse_proxy(line))]
    if saved:
        random.shuffle(saved)
        return [new_session(saved[i % len(saved)]) for i in range(count)]
    return [url for _ in range(count) if (url := pool.pick())] if pool.enabled() else []


@dataclass
class Proxy:
    url: str
    latency: float = 0.0   # running estimate from the probe and real requests
    fails: int = 0         # consecutive failures
    last_ok: float = 0.0
    inflight: int = 0      # requests going through it right now


class ProxyPool:
    MAX_FAILS = 3               # drop a proxy after this many consecutive failures
    HEALTHY_FLOOR = 10          # fetch public proxies to top the pool up to here
    MAX_PUBLIC_CANDIDATES = 2000  # cap how many public proxies we health-check per refresh
    VALIDATE_CONCURRENCY = 200
    # https, like nearly every site the modules check: an HTTP proxy has to support
    # CONNECT tunnels to pass, which many free ones don't
    VALIDATE_URL = "https://www.gstatic.com/generate_204"
    VALIDATE_TIMEOUT = httpx.Timeout(6.0, connect=3.0)
    PROBE_DEADLINE = 6.0        # whole probe, all phases together
    MAX_LATENCY = 3.0           # only keep proxies that answered the probe this fast
    REFRESH_INTERVAL = 15 * 60
    CHECK_INTERVAL = 30         # how often the background loop looks at the pool
    # Free proxies die fast under real use: refill once this share of the last
    # refresh is gone, so the next search doesn't crowd onto a few survivors
    REFILL_FRACTION = 0.4
    PICK_CHOICES = 3            # pick the best of this many random healthy proxies
    LATENCY_WEIGHT = 0.3        # how fast a new measurement moves the latency estimate

    def __init__(self):
        self._healthy: list[Proxy] = []
        self._by_url: dict[str, Proxy] = {}
        self._user_urls: list[str] = []
        self._user_mtime: Optional[float] = None
        self._refreshing = asyncio.Lock()
        self._again = False     # settings were saved while a refresh was running
        self._last_refresh = 0.0
        self._last_size = 0     # healthy proxies right after the last refresh
        self._counts = {"user": 0, "public": 0, "healthy": 0}

    # -- read side (sync, called per request) -------------------------------

    def enabled(self) -> bool:
        """Whether a lookup should route through a proxy right now."""
        return _flag("PROXY_ENABLED", ENABLED_BY_DEFAULT) and bool(self._healthy)

    @staticmethod
    def _score(proxy: Proxy) -> float:
        # lower is better: a fast proxy that's already busy loses to an idle one
        return (proxy.latency or 1.0) * (1 + proxy.inflight)

    def pick(self, exclude=(), schemes=None) -> Optional[str]:
        """A fast, lightly loaded healthy proxy: the best of a few random ones.

        Free proxies vary a lot in speed and choke when given many requests at
        once, so work goes to the ones that are answering quickly and are least
        busy; picking from a random few still spreads it over the whole pool."""
        candidates = [p for p in self._healthy if p.url not in exclude
                      and (schemes is None or p.url.split("://", 1)[0] in schemes)]
        if not candidates:
            return None
        sample = random.sample(candidates, min(self.PICK_CHOICES, len(candidates)))
        return min(sample, key=self._score).url

    def pick_for_cli(self) -> Optional[str]:
        """A healthy proxy an external tool can use (http/socks5 only)."""
        return self.pick(schemes=CLI_SCHEMES)

    def acquire(self, url: str) -> Optional[Proxy]:
        """Count a request going through this proxy (pair with release)."""
        proxy = self._by_url.get(url)
        if proxy:
            proxy.inflight += 1
        return proxy

    @staticmethod
    def release(proxy: Optional[Proxy]) -> None:
        if proxy:
            proxy.inflight = max(0, proxy.inflight - 1)

    def report(self, url: str, ok: bool, latency: float = 0.0) -> None:
        proxy = self._by_url.get(url)
        if not proxy:
            return
        if ok:
            proxy.fails = 0
            proxy.last_ok = time.monotonic()
            if latency:
                proxy.latency = latency if not proxy.latency else (
                    (1 - self.LATENCY_WEIGHT) * proxy.latency + self.LATENCY_WEIGHT * latency)
        else:
            proxy.fails += 1
            # Looks slower right away, so it gets less work even before it's dropped
            proxy.latency = (proxy.latency or 1.0) * 2
            if proxy.fails >= self.MAX_FAILS:
                self._by_url.pop(url, None)
                self._healthy = [p for p in self._healthy if p.url != url]

    def status(self) -> dict:
        return {
            "enabled": _flag("PROXY_ENABLED", ENABLED_BY_DEFAULT),
            "fetch_public": _flag("PROXY_FETCH_PUBLIC", True),
            "user_count": len(self._user_urls),
            "healthy": len(self._healthy),
            "public": self._counts.get("public", 0),
            "last_refresh": self._last_refresh or None,
        }

    def proxy_health(self, url: str) -> dict:
        """Display an existing probe result without exposing credentials or making requests."""
        proxy = self._by_url.get(url)
        return {"healthy": proxy is not None,
                "latency_ms": round(proxy.latency * 1000) if proxy and proxy.latency else None}

    # -- write side (background) --------------------------------------------

    def _load_user(self) -> None:
        """Reload the operator's list from disk when the file changed."""
        try:
            mtime = PROXY_FILE.stat().st_mtime
        except FileNotFoundError:
            self._user_urls = []
            self._user_mtime = None
            return
        if mtime == self._user_mtime:
            return
        seen: set[str] = set()
        urls: list[str] = []
        for line in PROXY_FILE.read_text(encoding="utf-8").splitlines():
            url = parse_proxy(line, "http")
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
        self._user_urls = urls
        self._user_mtime = mtime

    def _sources(self) -> list[tuple[str, str]]:
        raw = get_setting("PROXY_SOURCES")
        if raw:
            return [(u.strip(), "http") for u in raw.split(",") if u.strip()]
        return DEFAULT_SOURCES

    async def _fetch_one(self, client: httpx.AsyncClient, url: str, scheme: str) -> list[str]:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - any network/HTTP error means skip this source
            logger.info("proxy source failed (%s): %s", url, exc)
            return []
        out = []
        for line in resp.text.splitlines():
            parsed = parse_proxy(line, scheme)
            if parsed:
                out.append(parsed)
        return out

    async def _fetch_public(self) -> list[str]:
        sources = self._sources()
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            results = await asyncio.gather(
                *[self._fetch_one(client, url, scheme) for url, scheme in sources],
                return_exceptions=True,
            )
        seen: set[str] = set()
        out: list[str] = []
        for result in results:
            if isinstance(result, list):
                for url in result:
                    if url not in seen:
                        seen.add(url)
                        out.append(url)
        return out

    async def _validate(self, urls: list[str]) -> list[Proxy]:
        """Keep only proxies that answer the probe quickly (concurrent, background)."""
        semaphore = asyncio.Semaphore(self.VALIDATE_CONCURRENCY)

        async def probe(url: str) -> httpx.Response:
            async with httpx.AsyncClient(proxy=url, timeout=self.VALIDATE_TIMEOUT, verify=False) as client:
                return await client.get(self.VALIDATE_URL)

        async def check(url: str) -> Optional[Proxy]:
            async with semaphore:
                start = time.monotonic()
                try:
                    # One overall deadline: httpx's timeouts apply per phase, and a proxy
                    # that stalls the TLS handshake through it could hold on for several
                    resp = await asyncio.wait_for(probe(url), self.PROBE_DEADLINE)
                except Exception:  # noqa: BLE001 - a dead/slow proxy just doesn't make the cut
                    return None
                latency = time.monotonic() - start
                if resp.status_code < 500 and latency <= self.MAX_LATENCY:
                    return Proxy(url=url, latency=latency, last_ok=time.monotonic())
                return None

        results = await asyncio.gather(*[check(url) for url in urls], return_exceptions=True)
        good = [r for r in results if isinstance(r, Proxy)]
        good.sort(key=lambda p: p.latency)
        return good

    async def refresh(self, force: bool = False) -> None:
        """Rebuild the healthy set. Safe to call often: while one is running it is skipped, or,
        with ``force`` (new settings), run again afterwards so they are not lost."""
        if self._refreshing.locked():
            self._again = self._again or force
            return
        await self._refresh(force)
        while self._again:
            self._again = False
            await self._refresh(True)

    async def _refresh(self, force: bool) -> None:
        async with self._refreshing:
            if not force and not _flag("PROXY_ENABLED", ENABLED_BY_DEFAULT):
                self._healthy = []
                self._by_url = {}
                self._counts = {"user": len(self._user_urls), "public": 0, "healthy": 0}
                return

            self._load_user()
            user = await self._validate(self._user_urls) if self._user_urls else []

            need_public = _flag("PROXY_FETCH_PUBLIC", True) and len(user) < self.HEALTHY_FLOOR
            public: list[Proxy] = []
            if need_public:
                have = {p.url for p in user}
                candidates = [u for u in await self._fetch_public() if u not in have]
                random.shuffle(candidates)
                public = await self._validate(candidates[: self.MAX_PUBLIC_CANDIDATES])

            healthy = user + public
            self._healthy = healthy
            self._by_url = {p.url: p for p in healthy}
            self._last_size = len(healthy)
            self._counts = {"user": len(self._user_urls), "public": len(public), "healthy": len(healthy)}
            self._last_refresh = time.time()
            logger.info("proxy pool: %d healthy (%d user, %d public)",
                        len(healthy), len(user), len(public))

    def needs_refresh(self) -> bool:
        due = time.time() - self._last_refresh >= self.REFRESH_INTERVAL
        thin = len(self._healthy) < max(self.HEALTHY_FLOOR, self.REFILL_FRACTION * self._last_size)
        return due or thin

    def trigger_refresh(self) -> None:
        """Schedule a refresh on the running loop (for the Settings 'refresh now')."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.refresh(force=True))

    async def run_forever(self) -> None:
        """Prime once, then refresh on the timer or when the pool runs thin."""
        if _flag("PROXY_ENABLED", ENABLED_BY_DEFAULT):
            try:
                await self.refresh()
            except Exception:  # noqa: BLE001
                logger.exception("initial proxy refresh failed")
        while True:
            await asyncio.sleep(self.CHECK_INTERVAL)
            if not _flag("PROXY_ENABLED", ENABLED_BY_DEFAULT):
                continue
            if self.needs_refresh():
                try:
                    await self.refresh()
                except Exception:  # noqa: BLE001
                    logger.exception("proxy refresh failed")


pool = ProxyPool()
