"""OathNet: breach records, stealer-log credentials and infected computers for an email,
username, phone, IP, domain, name, Discord or Steam ID (services/oathnet_service.py)."""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse

from services import oathnet_service
from services.oathnet_service import OathNetError
from utils.investigation_decorator import save_investigation

router = APIRouter(prefix="/api/oathnet")


def _refused(e: OathNetError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=str(e))


@router.get("/search")
@save_investigation(service_name="oathnet", method_name="search")
async def search(query: str = Query(..., min_length=2, max_length=300),
                 kind: Optional[str] = Query(None, max_length=20),
                 extras: bool = True) -> dict:
    """Breach records, stealer-log credentials and infected computers, plus OathNet's
    other lookups for the kind of query (one search session: one lookup)."""
    try:
        return await oathnet_service.lookup(query, kind, extras)
    except OathNetError as e:
        raise _refused(e) from None


@router.get("/more")
@save_investigation(service_name="oathnet", method_name="more")
async def more(section: str = Query(..., pattern="^(breaches|credentials|victims)$"),
               query: str = Query(..., min_length=2, max_length=300),
               cursor: str = Query(..., min_length=1, max_length=4000),
               search_id: Optional[str] = Query(None, max_length=200),
               kind: Optional[str] = Query(None, max_length=20)) -> dict:
    """The next page of one section (saved under the lookup it continues)."""
    try:
        return await oathnet_service.more(section, query, cursor, search_id, kind)
    except OathNetError as e:
        raise _refused(e) from None


@router.get("/victims/{log_id}")
async def victim_files(log_id: str, search_id: Optional[str] = Query(None, max_length=200)) -> dict:
    """The files in one infected computer's stealer log."""
    try:
        return await oathnet_service.victim_files(log_id, search_id)
    except OathNetError as e:
        raise _refused(e) from None


@router.get("/victims/{log_id}/files/{file_id}")
async def victim_file(log_id: str, file_id: str, search_id: Optional[str] = Query(None, max_length=200)):
    """One file of a stealer log, as text."""
    try:
        text = await oathnet_service.victim_file(log_id, file_id, search_id)
    except OathNetError as e:
        raise _refused(e) from None
    return PlainTextResponse(text, headers={"Cache-Control": "no-store"})
