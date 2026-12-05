"""Email finder: the email addresses a username has at the providers (someuser@gmail.com,
@outlook.com, @yandex.ru...), and the Yandex profile when there is one.

The checks are services/mailbox_service.py's, the same as username search's "Also check
email providers"; this asks only the providers, with no site search. Events (SSE):
started, mailbox_result (one address), yandex_profile, completed.
"""
import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any, Optional

from services import mailbox_service, yandex_profile
from utils.browser_client import BrowserClient


def sse(event_type: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'event_type': event_type, 'data': data})}\n\n"


async def find(username: str, providers: Optional[list[str]] = None,
               yandex_session: bool = False) -> AsyncIterator[dict[str, Any]]:
    """Events as the providers answer. ``providers``: only these (ids or names, a re-check
    of the ones that couldn't tell); None for all. ``yandex_session``: read the Yandex
    profile with the operator's Yandex session too."""
    local = username.strip().lstrip("@").lower()
    chosen = mailbox_service.PROVIDERS if providers is None else mailbox_service.find_providers(providers)
    started = time.monotonic()
    yield {"event_type": "started", "data": {"username": local, "providers": [p.name for p in chosen],
                                             "yandex_session": yandex_session}}
    counts = {"found": 0, "not_found": 0, "error": 0, "skipped": 0}
    profile_task: Optional[asyncio.Task] = None
    async with BrowserClient(timeout=15) as http:
        try:
            async for result in mailbox_service.check_mailboxes(local, [p.id for p in chosen]):
                counts[result.status] = counts.get(result.status, 0) + 1
                yield {"event_type": "mailbox_result", "data": result.to_dict()}
                if result.provider == "Yandex" and result.status == mailbox_service.FOUND and profile_task is None:
                    profile_task = asyncio.create_task(yandex_profile.lookup(local, http, yandex_session))
            if profile_task is not None:
                yield {"event_type": "yandex_profile", "data": await profile_task}
        finally:
            if profile_task is not None and not profile_task.done():
                profile_task.cancel()
    yield {"event_type": "completed", "data": {**counts, "username": local,
                                               "duration": round(time.monotonic() - started, 1)}}
