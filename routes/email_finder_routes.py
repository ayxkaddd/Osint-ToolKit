"""Email finder: the email addresses a username has at the providers, and the Yandex
profile when there is one (services/email_finder.py)."""
import logging
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from services import email_finder, mailbox_service, yandex_profile
from utils.errors import describe
from utils.investigation_decorator import save_investigation
from utils.stream_reducers import reduce_email_finder

router = APIRouter(prefix="/api/email-finder")
logger = logging.getLogger(__name__)


@router.get("/stream")
@save_investigation(service_name="email_finder", method_name="find_emails", stream_reducer=reduce_email_finder,
                    retryable=True)
async def find_emails(
    username: str = Query(..., min_length=1, max_length=100, description="The name before the @"),
    providers: Optional[list[str]] = Query(None, description="Only these providers (ids or names): a re-check"),
    yandex_session: bool = Query(False, description="Read the Yandex profile with your Yandex session too"),
):
    """Server-Sent Events: each provider's answer as it comes, then the Yandex profile."""
    async def generate():
        try:
            async for event in email_finder.find(username, providers, yandex_session):
                yield email_finder.sse(event["event_type"], event["data"])
        except Exception as e:  # the response has started: report it to the page
            logger.exception("Email finder failed")
            yield email_finder.sse("error", {"message": f"The check failed: {describe(e)}"})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/status")
async def status():
    """The providers asked, and what the page needs for its Gmail and Yandex options."""
    return {
        "providers": [{"id": p.id, "name": p.name, "domains": p.domains, "note": p.note}
                      for p in mailbox_service.PROVIDERS],
        "gmail_permission": mailbox_service.gmail_permission(),
        "ghunt_session": mailbox_service.ghunt_creds_path().is_file(),
        "yandex_session": bool(yandex_profile.session_cookies()),
    }
