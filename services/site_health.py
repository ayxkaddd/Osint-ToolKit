"""Which sites' username checks can be trusted, found by testing them.

Each site lists an account that exists on it (WhatsMyName's ``known``, Maigret's
``usernameClaimed``). A site passes when that account is found and two made-up names
of different shapes (letters only; letters, "_" and digits) are not. What the test
says about each site is kept in assets/site-health.json:

- ok: the check works.
- yes_to_anything: a made-up name was "found" - every result there would be false.
- stale: the site answers, but neither as a profile nor as its not-found page: the
  entry no longer fits the site.
- blocked: blocked or not answering from here (Cloudflare, timeouts...).
- misses: the known account wasn't found (gone, or the check no longer works).

A search leaves out WhatsMyName's sites that are stale or say yes to anything, and
uses Maigret's only once they passed. Sites are tested again after RETEST_DAYS, in the
background while the app runs (SITE_SELF_TEST=false turns it off), and at once when a
search catches one saying yes to a made-up name (see the canary in username_service).
"""
import asyncio
import json
import logging
import os
import random
import string
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from services import site_lists
from utils.config import get_setting

logger = logging.getLogger(__name__)

HEALTH_FILE = Path("assets") / "site-health.json"
# Bump when the way Maigret's answers are read changes (site_lists.decide): their results
# from before are tested again, and not used until they pass again
HEALTH_VERSION = 2
OK, YES_TO_ANYTHING, STALE, BLOCKED, MISSES = "ok", "yes_to_anything", "stale", "blocked", "misses"
RETEST_DAYS = 7
RETRY_BAD_DAYS = 2           # blocked and stale ones: sooner (a block can lift, an entry be fixed)
MAIGRET_TRUST_DAYS = 30      # a Maigret site not seen passing for this long isn't used
CONCURRENCY = 80            # sites at a time (each on its own host, mostly; 5 at most per host)
TEST_TIMEOUT = 6            # seconds: a site slower than this is no use in a search either
TEST_CONNECT_TIMEOUT = 3
# A site that timed out is tested once more at the end, fewer at a time and given longer:
# one slow moment (or a busy line) must not drop a working site for days
RETRY_CONCURRENCY = 30
RETRY_TIMEOUT = 12
START_DELAY = 90             # seconds after the app starts
ROUND_EVERY = 3600


def key(site: dict[str, Any]) -> str:
    return f"{site.get('source') or 'wmn'}:{site['name']}"


def enabled() -> bool:
    return (get_setting("SITE_SELF_TEST") or "true").strip().lower() not in ("0", "false", "no", "off")


class SiteHealth:
    def __init__(self, path: Path = HEALTH_FILE):
        self.path = path
        self._data: Optional[dict[str, dict[str, Any]]] = None
        self.running = False
        self.progress = {"done": 0, "total": 0}
        self.last_round: Optional[float] = None

    @property
    def data(self) -> dict[str, dict[str, Any]]:
        if self._data is None:
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                self._data = {}
        return self._data

    def save(self) -> None:
        self.path.parent.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".json.part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)

    def get(self, site: dict[str, Any]) -> Optional[dict[str, Any]]:
        return self.data.get(key(site))

    def record(self, site: dict[str, Any], status: str, reason: str = "") -> None:
        self.data[key(site)] = {"status": status, "checked": int(time.time()), "v": HEALTH_VERSION,
                                **({"reason": reason} if reason else {})}

    @staticmethod
    def current(site: dict[str, Any], entry: dict[str, Any]) -> bool:
        """Whether a result was decided the way answers are read now (WhatsMyName's: always)."""
        return site.get("source") != "maigret" or entry.get("v") == HEALTH_VERSION

    def usable(self, site: dict[str, Any]) -> bool:
        entry = self.get(site)
        if site.get("source") == "maigret":
            return bool(entry) and entry["status"] == OK and self.current(site, entry) and \
                time.time() - entry.get("checked", 0) < MAIGRET_TRUST_DAYS * 86400
        return not entry or entry["status"] not in (STALE, YES_TO_ANYTHING)

    def due(self, sites: list[dict[str, Any]], now: Optional[float] = None) -> list[dict[str, Any]]:
        now = now or time.time()

        def age_limit(entry):
            return (RETRY_BAD_DAYS if entry["status"] in (BLOCKED, STALE) else RETEST_DAYS) * 86400
        return [s for s in sites if not (entry := self.get(s)) or not self.current(s, entry)
                or now - entry.get("checked", 0) > age_limit(entry)]


health = SiteHealth()


def made_up_names(site: dict[str, Any]) -> list[str]:
    """Two names nobody has, of different shapes, that the site allows (Maigret's regexCheck)."""
    shapes = [lambda: "".join(random.choices(string.ascii_lowercase, k=12)),
              lambda: "".join(random.choices(string.ascii_lowercase, k=7)) + "_" + "".join(random.choices(string.digits, k=3)),
              lambda: "".join(random.choices(string.ascii_lowercase, k=8)) + "".join(random.choices(string.digits, k=3))]
    names = []
    for shape in shapes:
        for _ in range(5):
            name = shape()
            if site_lists.username_fits(site, name):
                names.append(name)
                break
        if len(names) == 2:
            break
    return names


def classify(known: Optional[str], known_status: Optional[str], fakes: list[tuple[str, str]],
             known_reason: str = "") -> tuple[str, str]:
    """(health, why) from what the known account and the made-up names came back as
    ("found", "not_found", "error", "rate_limited"); ``fakes`` are (status, reason)."""
    if any(status == "found" for status, _ in fakes):
        return YES_TO_ANYTHING, "A made-up name came back as found"
    reasons = [known_reason] + [r for _, r in fakes]
    statuses = [known_status] + [s for s, _ in fakes]
    if any(s in ("error", "rate_limited") for s in statuses if s):
        unexpected = [r for r in reasons if r and r.startswith("Unexpected answer")]
        if unexpected and len(unexpected) == sum(1 for s in statuses if s in ("error", "rate_limited")):
            return STALE, "Neither the profile nor the not-found page: the site changed"
        return BLOCKED, next((r for r in reasons if r), "Couldn't be checked")
    if not known:
        return MISSES, "No known account to test with"
    if known_status == "found":
        return OK, ""
    return MISSES, f"The known account ({known}) wasn't found"


async def test_site(service, client, site: dict[str, Any]) -> tuple[str, str]:
    """Test one site with the search's own check (username_service.check_single_site).
    Maigret's sites are asked for the known account first, and the made-up names only when
    it was found (otherwise they can't pass anyway): a dead or blocked site costs one request.
    WhatsMyName's get all three at once, since they're used unless shown bad."""
    async def ask(names):
        outcomes = await asyncio.gather(*(service.check_single_site(client, site, str(n)) for n in names))
        return [(o.result.status.value, o.result.error_message or "") for o in outcomes]

    known = next((k for k in site.get("known") or [] if site_lists.username_fits(site, str(k))), None)
    fakes = made_up_names(site)
    if site.get("source") == "maigret":
        if not known:
            return MISSES, "No known account to test with"
        [known_result] = await ask([known])
        if known_result[0] != "found":
            return classify(known, known_result[0], [], known_result[1])
        return classify(known, known_result[0], await ask(fakes), known_result[1])
    results = await ask(([known] if known else []) + fakes)
    known_result = results.pop(0) if known else (None, "")
    return classify(known, known_result[0], results, known_result[1])


async def _test_all(service, sites: list[dict[str, Any]], concurrency: int, timeout: float, connect: float,
                    count: bool = False) -> list[dict[str, Any]]:
    """Test ``sites`` and record each; returns the ones that timed out."""
    from utils.browser_client import BrowserClient, resolve_host
    semaphore = asyncio.Semaphore(concurrency)
    # Its own checker: the search's request limit (30 at a time) and its 10 s wait don't apply
    tester = type(service)(max_concurrent_requests=concurrency * 3, timeout_seconds=timeout,
                           connect_timeout_seconds=connect)
    timed_out = []
    async with BrowserClient(timeout=timeout, connect_timeout=connect, max_clients=concurrency * 3,
                             verify=False, max_body=1024 * 1024, keep_cookies=False) as client:
        async def one(site):
            async with semaphore:
                # The address first, off the site's clock: waiting for DNS isn't the site being slow
                host = urlsplit(site["uri_check"].replace("{account}", "x")).hostname
                if host:
                    await resolve_host(host)
                try:
                    status, reason = await test_site(tester, client, site)
                except Exception as e:  # noqa: BLE001 - one site never stops the round
                    status, reason = BLOCKED, f"Test failed: {type(e).__name__}"
            health.record(site, status, reason)
            if status == BLOCKED and reason == "Timeout":
                timed_out.append(site)
            if count:
                health.progress["done"] += 1
                if health.progress["done"] % 100 == 0:
                    health.save()
        await asyncio.gather(*(one(s) for s in sites))
    return timed_out


async def run_round(service, sites: list[dict[str, Any]], limit: Optional[int] = None) -> int:
    """Test the sites that are due (all of them at first); returns how many were tested."""
    if health.running:
        return 0
    # The sites a search asks by default first (WhatsMyName's, Maigret's top ones), the long tail last
    due = sorted(health.due(sites), key=lambda s: {"deep": 2, "top": 1}.get(s.get("tier") or "", 0))
    todo = due[:limit] if limit else due
    if not todo:
        return 0
    health.running, health.progress = True, {"done": 0, "total": len(todo)}
    try:
        timed_out = await _test_all(service, todo, CONCURRENCY, TEST_TIMEOUT, TEST_CONNECT_TIMEOUT, count=True)
        if timed_out:
            await _test_all(service, timed_out, RETRY_CONCURRENCY, RETRY_TIMEOUT, TEST_CONNECT_TIMEOUT * 2)
    finally:
        health.save()
        health.running = False
        health.last_round = time.time()
    logger.info("Username sites self-test: %d tested", len(todo))
    return len(todo)


async def run_forever(service) -> None:
    """In the app's background: test what's due now and then (nothing when turned off)."""
    await asyncio.sleep(START_DELAY)
    while True:
        if enabled():
            try:
                await run_round(service, await asyncio.to_thread(service.all_sites))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning("Username sites self-test failed: %s", e)
        await asyncio.sleep(ROUND_EVERY)
