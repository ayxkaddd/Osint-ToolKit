"""Runs the watched identifiers (services/investigations/watches.py) while the toolkit is on.

One at a time, each module's lookup as a background job like any other, asked of the app itself
in this process. One that came due while the toolkit was off runs a little after it starts.
WATCHES=false turns the schedule off (tests)."""
import asyncio
import logging
from typing import Any, Optional
from uuid import UUID

import httpx

from auth.auth_handler import AuthHandler
from services.investigation_service import investigation_service
from services.job_manager import job_manager
from services.module_registry import MODULES_BY_ID, module_status
from utils.config import get_setting

logger = logging.getLogger(__name__)
START_DELAY = 90        # seconds after the app starts
CHECK_EVERY = 60
BASE_URL = "http://127.0.0.1"

_app: Any = None
_wake: Optional[asyncio.Event] = None
running: Optional[tuple[str, str]] = None       # (investigation id, watch id) being looked up


def wake() -> None:
    """Look for due watches now (one was added, or asked to run)."""
    if _wake is not None:
        _wake.set()


async def run_watch(app: Any, investigation_id: str, watch: dict[str, Any]) -> list[dict[str, Any]]:
    """Every module of one watch; returns what is new."""
    global running
    running = (investigation_id, watch["id"])
    inv, news = UUID(investigation_id), []
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    cookie = AuthHandler().encode_token(get_setting("ROOT_EMAIL"))
    try:
        for module_id in watch["modules"]:
            module = MODULES_BY_ID.get(module_id)
            if module is None or watch["type"] not in module.accepts:
                continue
            status = await module_status(module)
            problem = None if status["ready"] else "; ".join(status["problems"]) or "not ready"
            if status["cost"] == "paid" and not watch.get("allow_paid"):
                problem = "It costs credits now, and this watch may only use free lookups"
            if problem:
                await asyncio.to_thread(investigation_service.watch_ran, inv, watch["id"], module_id, module.service, module.name, None, problem)
                continue
            job = job_manager.submit(module_id, watch["type"], watch["value"], investigation_id, BASE_URL, cookie, transport=transport)
            job = await job_manager.wait(job.id) or job
            error = None if job.status == "done" else job.error or job.status
            if job.status == "done" and not job.result_id:
                error = "Nothing was saved"
            found = await asyncio.to_thread(investigation_service.watch_ran, inv, watch["id"], module_id, module.service, module.name,
                                            job.result_id, error)
            if found:
                news.append(found)
    finally:
        running = None
        await asyncio.to_thread(investigation_service.watch_finished, inv, watch["id"])
    return news


async def run_forever(app: Any) -> None:
    global _wake
    _wake = asyncio.Event()
    if str(get_setting("WATCHES") or "true").strip().lower() in ("false", "0", "no", "off"):
        return
    await _sleep(START_DELAY)
    while True:
        try:
            for investigation_id, watch in await asyncio.to_thread(investigation_service.due_watches):
                await run_watch(app, investigation_id, watch)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Watched identifiers")
        await _sleep(CHECK_EVERY)


async def _sleep(seconds: float) -> None:
    try:
        await asyncio.wait_for(_wake.wait(), seconds)
    except asyncio.TimeoutError:
        pass
    _wake.clear()
