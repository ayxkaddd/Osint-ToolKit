"""Checks each case's originals and files against their hashes once a week while the toolkit is
on (services/investigations/custody.py): a file that changed or went missing is found while
another copy of it may still exist."""
import asyncio
import logging

from services.investigation_service import investigation_service

logger = logging.getLogger(__name__)
START_DELAY = 300       # seconds after the app starts
CHECK_EVERY = 3600
BETWEEN = 2             # a pause between two cases: nobody is waiting for it


async def run_forever() -> None:
    await asyncio.sleep(START_DELAY)
    while True:
        try:
            for investigation_id in await asyncio.to_thread(investigation_service.cases_to_check):
                await asyncio.to_thread(investigation_service.check_case, investigation_id)
                await asyncio.sleep(BETWEEN)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Checking the originals")
        await asyncio.sleep(CHECK_EVERY)
