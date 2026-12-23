from collections import defaultdict
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from services import mailbox_service as mailboxes
from services import site_health, site_lists
from services.username_service import (FOLLOW_MAX_DEPTH, FOLLOW_MAX_USERNAMES, EventType, StreamEvent,
                                       StreamingUsernameSearchService)
import asyncio
import contextlib
import logging
from typing import Optional

from utils.config import update_env
from utils.investigation_decorator import save_investigation
from utils.stream_reducers import reduce_username_search
from utils.errors import describe, fail

router = APIRouter(prefix="/api/username")
search_service = StreamingUsernameSearchService()

logger = logging.getLogger("username_routes")

@router.get("/search/stream")
@save_investigation(
    service_name="username",
    method_name="lookup_username",
    stream_reducer=reduce_username_search,
    retryable=True,
)
async def stream_search_sse(
    username: str = Query(..., min_length=1, max_length=100, description="Username to search"),
    include_duckduckgo: bool = Query(False, description="Include DuckDuckGo results"),
    extract_profile: bool = Query(False, description="Extract profile data"),
    categories: Optional[list[str]] = Query(None, description="Filter by categories"),
    priority_sites: Optional[list[str]] = Query(None, description="Priority sites to check first"),
    only_sites: Optional[list[str]] = Query(None, description="Check only these sites (retry errors)"),
    check_mailboxes: bool = Query(False, description="Also check whether the username is a mailbox at email providers"),
    mailbox_providers: Optional[list[str]] = Query(None, description="Check only these email providers again "
                                                                     "(ids or names); no sites unless only_sites"),
    follow_clues: bool = Query(False, description="Also search the usernames that found profiles link to or name "
                                                  "(needs extract_profile)"),
    max_depth: int = Query(FOLLOW_MAX_DEPTH, ge=1, le=3, description="Steps from the typed username when following"),
    max_followed: int = Query(FOLLOW_MAX_USERNAMES, ge=1, le=10, description="How many more usernames to follow"),
    deep: bool = Query(False, description="Also Maigret's long tail of small sites and forums (slower)"),
):
    """
    Server-Sent Events endpoint for streaming search results.

    Events reach the client as they happen; the investigation decorator keeps a
    copy and saves the found profiles when the search finishes (or a partial
    result if the client stops early).
    """
    async def generate():
        # The response has started by the time the search runs, so an exception
        # raised here can't become an HTTP error page any more (Starlette answers
        # "Caught handled exception, but response already started" and drops the
        # connection). Report it to the page as an error event instead.
        # aclosing: when this stream is closed (Stop, the page closed), the search is
        # closed with it at once, which stops its site checks
        try:
            async with contextlib.aclosing(search_service.stream_search(
                username=username,
                include_duckduckgo=include_duckduckgo,
                extract_profile=extract_profile,
                categories=categories,
                priority_sites=priority_sites,
                only_sites=only_sites,
                check_mailboxes=check_mailboxes,
                mailbox_providers=mailbox_providers,
                follow_clues=follow_clues,
                max_depth=max_depth,
                max_followed=max_followed,
                deep=deep,
            )) as events:
                async for event in events:
                    yield event.to_sse()
        except HTTPException as e:
            yield StreamEvent(event_type=EventType.ERROR, data={"message": str(e.detail)}).to_sse()
        except Exception as e:
            logger.exception("Username search failed")
            yield StreamEvent(event_type=EventType.ERROR,
                              data={"message": f"The search failed: {describe(e)}"}).to_sse()

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


class GooglePermission(BaseModel):
    allow: bool


@router.get("/mailboxes/status")
async def mailbox_status():
    """The email providers checked, and whether Gmail may use the GHunt session."""
    return {
        "providers": [{"id": p.id, "name": p.name, "domains": p.domains, "note": p.note}
                      for p in mailboxes.PROVIDERS],
        "gmail_permission": mailboxes.gmail_permission(),
        "ghunt_session": mailboxes.ghunt_creds_path().is_file(),
    }


@router.post("/mailboxes/google-permission")
async def set_google_permission(body: GooglePermission):
    """The operator allows (or stops) the Gmail check with their Google session."""
    update_env({mailboxes.GMAIL_PERMISSION_KEY: "true" if body.allow else None})
    return {"gmail_permission": mailboxes.gmail_permission()}


@router.get("/mailboxes/check")
async def check_mailbox_provider(
    username: str = Query(..., min_length=1, max_length=100),
    provider: str = Query(..., description="Provider id, e.g. gmail"),
):
    """One provider again (e.g. Gmail right after it was allowed)."""
    if provider not in mailboxes.PROVIDERS_BY_ID:
        raise HTTPException(status_code=404, detail="Unknown email provider")
    return {"results": [r.to_dict() async for r in mailboxes.check_mailboxes(username, [provider])]}


@router.get("/sites")
async def sites_status():
    """How many sites a search asks (WhatsMyName's, Maigret's that passed the self-test,
    the Deep search ones), what was left out and why, and the self-test's progress."""
    sites = await asyncio.to_thread(search_service.all_sites)
    health = site_health.health
    counts = defaultdict(int)
    for site in sites:
        source = site.get("source") or "wmn"
        entry = health.get(site)
        state = entry["status"] if entry and health.current(site, entry) else "untested"
        usable = health.usable(site)
        if source == "wmn":
            counts["wmn" if usable else f"wmn_{state}"] += 1
        else:
            counts[f"maigret_{site.get('tier')}_{'ok' if usable else state}"] += 1
    checked = [e.get("checked", 0) for e in health.data.values()]
    return {
        "counts": dict(counts),
        "maigret": site_lists.enabled(), "maigret_list": site_lists.loaded_at() is not None,
        "self_test": {"enabled": site_health.enabled(), "running": health.running, "progress": health.progress,
                      "last_checked": max(checked) if checked else None},
    }


@router.post("/sites/self-test")
async def run_self_test():
    """Test the sites that are due now (in the background)."""
    if site_health.health.running:
        return {"started": False, "running": True}
    sites = await asyncio.to_thread(search_service.all_sites)
    due = len(site_health.health.due(sites))
    if due:
        task = asyncio.create_task(site_health.run_round(search_service, sites))
        _background.add(task)
        task.add_done_callback(_background.discard)
    return {"started": bool(due), "due": due}


_background: set = set()


@router.get("/metadata")
async def get_metadata():
    """Get available sites metadata"""
    try:
        metadata = await asyncio.to_thread(search_service.get_metadata)
        sites = metadata.get("sites", [])

        categories = defaultdict(int)
        for site in sites:
            categories[site.get("cat", "unknown")] += 1

        return {
            "total_sites": len(sites),
            "categories": dict(categories),
            "sites": [
                {
                    "name": site.get("name"),
                    "category": site.get("cat"),
                    "url": site.get("uri_check")
                }
                for site in sites[:10]  # Return sample
            ]
        }
    except HTTPException:
        raise
    except Exception as e:
        fail("Loading the site list failed", e)
