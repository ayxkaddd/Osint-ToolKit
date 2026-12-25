"""Share links found in any result are read on their own.

When a lookup's result is saved and it holds share links (services.entities.SHARE_LINK_RE:
a TikTok share link, a Discord invite, a Google Doc...), they are read (services.share_links)
in the background and saved as one follow-up under that result, listed with the background
lookups. A link already read in the case, or being read, is not read again. The setting
SHARE_LINKS_AUTO (on unless "false") turns this off; ``ensure_read`` still reads a result's
links when a page asks for them (Funstat always does).
"""
import asyncio
import logging
from typing import Any, Optional
from uuid import UUID

from services import share_links
from utils.browser_client import BrowserClient
from utils.config import get_setting

logger = logging.getLogger(__name__)

SERVICE = "share_link"
OWN = {SERVICE, "sharetrace"}     # their results are readings: never read again
AUTO_MAX = 25                     # links read for one result; the others stay leads
AT_ONCE = 2                       # results read at the same time
WAIT = 120                        # seconds a page waits for the readings

_loop: Optional[asyncio.AbstractEventLoop] = None
_limit: Optional[asyncio.Semaphore] = None
_runs: dict[tuple, asyncio.Task] = {}             # (case, result, part) -> the reading
_reading: dict[tuple, asyncio.Future] = {}        # (case, link) -> its reading, while it runs


def bind(loop: asyncio.AbstractEventLoop) -> None:
    """The app's event loop (a finished stream is saved from a worker thread)."""
    global _loop
    _loop = loop


def enabled() -> bool:
    return str(get_setting("SHARE_LINKS_AUTO") or "true").strip().lower() not in ("false", "0", "no", "off")


def _service():
    from services.investigation_service import investigation_service
    return investigation_service


def _identifiers(investigation_id) -> dict[str, Any]:
    return _service()._entities_snapshot(investigation_id)["raw"]


def links_of(investigation_id, result_id: str, child_id: Any = None, everything: bool = False) -> list[str]:
    """The share links a result (or one follow-up of it) found, in the order they were met."""
    out = []
    for entity in _identifiers(investigation_id).values():
        if entity.get("type") != "share_link":
            continue
        for src in entity.get("sources", []):
            if src.get("result_id") == result_id and src.get("role") == "found" \
                    and src.get("service") not in OWN and (everything or src.get("child_id") == child_id):
                out.append(entity["value"])
                break
    return out


def read_already(investigation_id) -> set[str]:
    """Links a share link lookup was run on in this case."""
    return {e["value"] for e in _identifiers(investigation_id).values()
            if e.get("type") == "share_link"
            and any(s.get("role") == "searched" and s.get("service") in OWN for s in e.get("sources", []))}


def after_save(investigation_id, result_id: str, child_id: Optional[str], service: str, partial: bool) -> None:
    """Called once a result is written: reads its share links in the background."""
    if partial or service in OWN or _loop is None or not enabled():
        return
    try:
        if not set(links_of(investigation_id, result_id, child_id)) - read_already(investigation_id):
            return
    except Exception:  # noqa: BLE001 - never let this break saving
        logger.exception("Share links of %s couldn't be listed", result_id)
        return
    key = (str(investigation_id), result_id, child_id)

    def start():
        if key not in _runs:
            _runs[key] = asyncio.ensure_future(_run(*key))
            _runs[key].add_done_callback(lambda _: _runs.pop(key, None))

    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is _loop:
        start()
    else:
        _loop.call_soon_threadsafe(start)


async def ensure_read(investigation_id, result_id: str) -> None:
    """Read the share links of a result and its follow-ups that aren't read yet (whatever
    the setting), and wait until they are."""
    key = (str(investigation_id), result_id, "*")
    waiting = [task for (case, rid, _), task in list(_runs.items()) if case == key[0] and rid == result_id]
    if key not in _runs:
        _runs[key] = asyncio.ensure_future(_run(*key))
        _runs[key].add_done_callback(lambda _: _runs.pop(key, None))
        waiting.append(_runs[key])
    await asyncio.wait_for(asyncio.gather(*waiting, return_exceptions=True), WAIT)


async def _run(case: str, result_id: str, child_id: Any) -> None:
    global _limit
    investigation_id = UUID(case)
    links = links_of(investigation_id, result_id, child_id, everything=child_id == "*")
    done = read_already(investigation_id)
    links = [link for link in links if link not in done]
    # one reading per link: a link another result is reading is waited for, not read twice
    others = [_reading[(case, link)] for link in links if (case, link) in _reading]
    mine = [link for link in links if (case, link) not in _reading][:AUTO_MAX]
    futures = {link: asyncio.get_running_loop().create_future() for link in mine}
    for link, future in futures.items():
        _reading[(case, link)] = future
    try:
        if mine:
            if _limit is None:
                _limit = asyncio.Semaphore(AT_ONCE)
            async with _limit:
                await _read_and_save(investigation_id, result_id, mine)
        if others:
            await asyncio.gather(*others, return_exceptions=True)
    finally:
        for link, future in futures.items():
            _reading.pop((case, link), None)
            if not future.done():
                future.set_result(None)


async def _read_and_save(investigation_id: UUID, result_id: str, links: list[str]) -> None:
    from services.job_manager import job_manager
    label = links[0] if len(links) == 1 else f"{len(links)} links"
    try:
        async with job_manager.tracked(SERVICE, "share_link", label, str(investigation_id), result_id) as job:
            async with BrowserClient(timeout=20, public_only=True) as client:
                readings = await share_links.lookup_many(links, client)
            found = sum(1 for r in readings if not r.get("error"))
            job.summary = f"{found} of {len(readings)} read"
            job.result_id = await asyncio.to_thread(
                _service().save_investigation_result, investigation_id, SERVICE, "auto", {"links": links},
                {"links": len(links), "results": readings}, None, result_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - a background reading; the job says it failed
        logger.exception("Share links of %s couldn't be read", result_id)


def readings(investigation_id, result_id: str) -> list[dict[str, Any]]:
    """The readings of the share links a result found: from its own follow-ups, else from
    wherever in the case the link was read."""
    service = _service()
    wanted = links_of(investigation_id, result_id, everything=True)
    found: dict[str, dict[str, Any]] = {}
    records: dict[str, Any] = {}
    identifiers = _identifiers(investigation_id)
    for link in wanted:
        entity = identifiers.get(f"share_link:{link}") or {}
        sources = sorted((s for s in entity.get("sources", []) if s.get("role") == "searched" and s.get("service") in OWN),
                         key=lambda s: (s.get("result_id") != result_id, s.get("timestamp") or ""))
        for src in sources:
            rid = src.get("result_id")
            if rid not in records:
                records[rid] = service.get_result(investigation_id, rid)
            record = records[rid] or {}
            parts = [record] + list(record.get("children") or [])
            part = next((p for p in parts if (p.get("child_id") if p is not record else None) == src.get("child_id")), None)
            row = _row_for(part.get("result") if part else None, link)
            if row:
                found[link] = row
                break
    return [found[link] for link in wanted if link in found]


def _row_for(result: Any, link: str) -> Optional[dict[str, Any]]:
    rows = result.get("results") if isinstance(result, dict) and isinstance(result.get("results"), list) else [result]
    for row in rows:
        if isinstance(row, dict) and share_links.canonical(row.get("link") or row.get("url") or "") == link:
            return row
    return None
