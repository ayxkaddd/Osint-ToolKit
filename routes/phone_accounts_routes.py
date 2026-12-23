"""Phone accounts: the sites a phone number is registered on (services/phone_accounts.py)."""
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from services import email_accounts, phone_accounts
from utils.errors import describe
from utils.investigation_decorator import save_investigation
from utils.stream_reducers import reduce_phone_accounts

router = APIRouter(prefix="/api/phone-accounts")
logger = logging.getLogger(__name__)


@router.get("/stream")
@save_investigation(service_name="phone_accounts", method_name="check_phone", stream_reducer=reduce_phone_accounts,
                    retryable=True)
async def check_phone(
    phone: str = Query(..., min_length=3, max_length=40),
    checks: Optional[list[str]] = Query(None, description="Only these checks (ids): a re-check"),
):
    """Server-Sent Events: each site's answer as it comes."""
    number = phone_accounts.valid_phone(phone)
    if not number:
        raise HTTPException(status_code=422, detail="Give the number with its country code, such as +380501234567")

    async def generate():
        try:
            async for event in phone_accounts.search(number, checks):
                yield email_accounts.sse(event["event_type"], event["data"])
        except Exception as e:  # the response has started: report it to the page
            logger.exception("Phone accounts check failed")
            yield email_accounts.sse("error", {"message": f"The check failed: {describe(e)}"})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/checks")
async def checks():
    """The sites checked, and what the last self-test said about each."""
    return {"checks": phone_accounts.checks_status()}


@router.post("/selftest")
async def selftest(ids: Optional[list[str]] = Query(None)):
    """Test the checks now (a made-up number and, where there is one, a known one)."""
    await phone_accounts.self_test(ids)
    return {"checks": phone_accounts.checks_status()}
