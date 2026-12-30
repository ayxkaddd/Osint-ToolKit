"""Email accounts: the sites an email address is registered on (services/email_accounts/)."""
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from services import apple_phones_auto, email_accounts
from utils.errors import describe
from utils.investigation_decorator import save_investigation
from utils.stream_reducers import reduce_email_accounts

router = APIRouter(prefix="/api/email-accounts")
logger = logging.getLogger(__name__)


@router.get("/stream")
@save_investigation(service_name="email_accounts", method_name="check_email", stream_reducer=reduce_email_accounts,
                    retryable=True)
async def check_email(
    email: str = Query(..., min_length=3, max_length=254),
    checks: Optional[list[str]] = Query(None, description="Only these checks (ids): a re-check"),
):
    """Server-Sent Events: each site's answer as it comes."""
    address = email_accounts.valid_email(email)
    if not address:
        raise HTTPException(status_code=422, detail="Give an email address, such as jdoe@example.com")

    async def generate():
        try:
            async for event in email_accounts.search(address, checks):
                yield email_accounts.sse(event["event_type"], event["data"])
        except Exception as e:  # the response has started: report it to the page
            logger.exception("Email accounts check failed")
            yield email_accounts.sse("error", {"message": f"The check failed: {describe(e)}"})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/phone-hints")
def phone_hints(investigation_id: UUID, result_id: str = Query(..., max_length=64)):
    """Apple's masked phones for a saved search (services/apple_phones_auto.py)."""
    return apple_phones_auto.status(investigation_id, result_id)


@router.get("/checks")
async def checks():
    """The sites checked, and what the last self-test said about each."""
    return {"checks": email_accounts.checks_status()}


@router.post("/selftest")
async def selftest(ids: Optional[list[str]] = Query(None)):
    """Test the checks now (an address registered on each site and a made-up one)."""
    await email_accounts.self_test(ids)
    return {"checks": email_accounts.checks_status()}
