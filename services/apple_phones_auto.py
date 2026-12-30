"""Apple's masked trusted phone numbers, fetched after an Email accounts search is saved.

services.email_accounts.shops.apple() only confirms an Apple Account exists (fast,
browser-free) and, with APPLE_PHONES on, leaves a placeholder in its "Phone (masked)"
detail. Once that search is saved, this reads the slow iForgot flow
(services.apple_iforgot: a real browser, Apple's shield, a local CAPTCHA solve - minutes,
not seconds) in the background and merges the phones (or why there weren't any) into the
saved result in place, the same way a retry does. Modeled on services.share_link_auto.
"""
import asyncio
import logging
from typing import Any, Optional
from uuid import UUID

from utils.config import get_setting

logger = logging.getLogger(__name__)

# The page hides this and says so in its corner box instead (static/js/services/email_accounts.js)
PENDING = "Fetching phone hints"

_loop: Optional[asyncio.AbstractEventLoop] = None
_runs: dict[tuple, asyncio.Task] = {}      # (case, result_id) -> the fetch, while it runs


def bind(loop: asyncio.AbstractEventLoop) -> None:
    """The app's event loop (a finished stream is saved from a worker thread)."""
    global _loop
    _loop = loop


def _service():
    from services.investigation_service import investigation_service
    return investigation_service


def _pending_apple(result: Any) -> Optional[dict[str, Any]]:
    """The "apple" account of an email_accounts result, if its phone detail is still the
    placeholder apple() left (never fetched, or a fetch that hasn't finished yet)."""
    if not isinstance(result, dict):
        return None
    for account in result.get("accounts") or []:
        if isinstance(account, dict) and account.get("id") == "apple" \
                and (account.get("details") or {}).get("Phone (masked)") == PENDING:
            return account
    return None


def enabled() -> bool:
    return str(get_setting("APPLE_PHONES") or "false").strip().lower() in ("1", "true", "yes", "on")


def status(investigation_id, result_id: str) -> dict[str, Any]:
    """For the page waiting for the phones: whether they are being fetched, and what was saved
    once they were (None while there is nothing yet)."""
    if (str(investigation_id), result_id) in _runs:
        return {"running": True, "phones": None}
    record = _service().get_result(investigation_id, result_id) or {}
    result = record.get("result")
    accounts = result.get("accounts") if isinstance(result, dict) else None
    apple = next((a for a in accounts or [] if a.get("id") == "apple"), {})
    phones = (apple.get("details") or {}).get("Phone (masked)")
    return {"running": False, "phones": None if phones == PENDING else phones}


def after_save(investigation_id, result_id: str, child_id: Optional[str], service_name: str,
               partial: bool, result: Any) -> None:
    """Called once a result is written: fetches Apple's masked phones in the background when
    this Email accounts search found an Apple account and is still showing the placeholder."""
    if partial or child_id or service_name != "email_accounts" or _loop is None or not enabled():
        return
    try:
        if not _pending_apple(result):
            return
    except Exception:  # noqa: BLE001 - never let this break saving
        logger.exception("Apple's phone hint couldn't be checked for %s", result_id)
        return
    email = str(result.get("email") or "").strip()
    if not email:
        return
    key = (str(investigation_id), result_id)

    def start():
        if key not in _runs:
            _runs[key] = asyncio.ensure_future(_run(*key, email))
            _runs[key].add_done_callback(lambda _: _runs.pop(key, None))

    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is _loop:
        start()
    else:
        _loop.call_soon_threadsafe(start)


async def _run(case: str, result_id: str, email: str) -> None:
    from services import apple_iforgot
    from services.mailbox_service import CheckError

    investigation_id = UUID(case)
    details: dict[str, Any] = {}
    try:
        found = await apple_iforgot.lookup(email)
        details["Phone (masked)"] = found.phones if found.phones else "None found"
    except CheckError as error:
        details["Phone (masked)"] = f"Couldn't be found: {error}"
    except Exception as error:  # noqa: BLE001 - never let this crash the loop
        logger.exception("Apple's phone hint failed for %s", result_id)
        details["Phone (masked)"] = f"Couldn't be found: {error}"
    merged = {"email": email, "accounts": [{"id": "apple", "name": "Apple", "site": "apple.com",
                                            "category": "tech", "method": "recovery_options",
                                            "status": "registered", "details": details}]}
    try:
        _service().save_retry(investigation_id, result_id, "email_accounts", "check_email",
                              {"email": email}, merged, partial=False)
    except Exception:  # noqa: BLE001 - the case may be gone by the time this finishes
        logger.exception("Apple's phone hint for %s couldn't be saved", result_id)
