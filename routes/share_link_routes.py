"""Share links: who shared a link or owns what it points to (services/share_links.py), and
the readings of the share links a saved result found (services/share_link_auto.py)."""
import asyncio
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Query, Request

from services import share_link_auto, share_links
from services.entities import extract_entities
from services.investigation_service import investigation_service
from services.investigations.storage import _valid_id
from utils.browser_client import BrowserClient
from utils.investigation_decorator import save_investigation

router = APIRouter(prefix="/api/share-link")

MAX_LINKS = 100
MAX_TEXT = 1_000_000


@router.get("/lookup")
@save_investigation(service_name="share_link", method_name="lookup")
async def lookup_link(link: str = Query(..., min_length=6, max_length=3000)) -> dict:
    """Who shared one link, or owns what it points to."""
    if not share_links.site_of(link):
        raise HTTPException(status_code=422, detail="Not a link this can read: see the list on the Share link page")
    async with BrowserClient(timeout=20, public_only=True) as client:
        try:
            return await share_links.lookup(link, client)
        except share_links.ShareLinkError as e:
            raise HTTPException(status_code=422, detail=str(e)) from None


@router.post("/lookup")
@save_investigation(service_name="share_link", method_name="lookup_links")
async def lookup_links(links: list[str] = Body(..., embed=True, max_length=MAX_LINKS)) -> dict:
    """Several links at once: each one's reading, or why it couldn't be read."""
    links = list(dict.fromkeys(share_links.canonical(link) for link in links if link and link.strip()))
    readable = [link for link in links if share_links.site_of(link)]
    if not readable:
        raise HTTPException(status_code=422, detail="None of these is a link this can read")
    async with BrowserClient(timeout=20, public_only=True) as client:
        results = await share_links.lookup_many(readable, client)
    return {"links": len(results), "results": results,
            **({"not_read": [link for link in links if link not in readable]} if len(readable) < len(links) else {})}


@router.post("/find")
async def find_links(text: str = Body(..., embed=True, max_length=MAX_TEXT)) -> dict:
    """The share links in a text (messages), as the investigation finds them."""
    found = [entity.value for entity, _ in extract_entities({"text": text}) if entity.type == "share_link"]
    return {"links": list(dict.fromkeys(found))[:MAX_LINKS]}


@router.get("/for-result/{result_id}")
async def for_result(request: Request, result_id: str, investigation_id: Optional[str] = None) -> dict:
    """The readings of the share links a saved result found: read now if they weren't
    (whatever the setting), waiting for readings already running."""
    if not _valid_id(result_id):
        raise HTTPException(status_code=400, detail="Bad result id")
    case = _case(investigation_id or request.headers.get("X-Investigation-ID"))
    if case is None or investigation_service.get_result(case, result_id) is None:
        raise HTTPException(status_code=404, detail="No such result in this investigation")
    try:
        await share_link_auto.ensure_read(case, result_id)
    except asyncio.TimeoutError:
        pass   # what is read so far
    return {"results": share_link_auto.readings(case, result_id)}


def _case(value: Optional[str]) -> Optional[UUID]:
    try:
        case = UUID(str(value)) if value else investigation_service.get_current_investigation()
    except ValueError:
        return None
    return case if case and investigation_service.get_investigation_info(case) else None
