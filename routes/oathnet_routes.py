"""OathNet: breach records, stealer-log credentials and infected computers for an email,
username, phone, IP, domain, name, Discord or Steam ID (services/oathnet_service.py)."""
import re
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse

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


def _attachment(name: str) -> str:
    """Content-Disposition for a file named by an infected computer: its last part, no
    quotes or line breaks, with an ASCII stand-in for browsers that need one."""
    name = re.split(r"[\\/]", name or "")[-1]
    name = re.sub(r"[\x00-\x1f\x7f\"]", "", name).strip(" .") or "file"
    ascii_name = re.sub(r"[^\w.() -]", "_", name, flags=re.ASCII)[:150] or "file"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name[:200], safe='')}"


async def _download(path: str, search_id: Optional[str], filename: str, media_type: str) -> StreamingResponse:
    try:
        response, http = await oathnet_service.open_stream(path, search_id)
    except OathNetError as e:
        raise _refused(e) from None

    async def body():
        try:
            async for chunk in response.aiter_bytes():
                yield chunk
        finally:
            await oathnet_service.close_stream(response, http)

    headers = {"Content-Disposition": _attachment(filename), "Cache-Control": "no-store"}
    if response.headers.get("content-length", "").isdigit() and not response.headers.get("content-encoding"):
        headers["Content-Length"] = response.headers["content-length"]
    return StreamingResponse(body(), media_type=media_type, headers=headers)


@router.get("/victims/{log_id}/archive")
async def victim_archive(log_id: str, search_id: Optional[str] = Query(None, max_length=200)):
    """The whole stealer log as a zip."""
    try:
        path = oathnet_service.archive_path(log_id)
    except OathNetError as e:
        raise _refused(e) from None
    return await _download(path, search_id, f"oathnet-log-{log_id[:40]}.zip", "application/zip")


@router.get("/victims/{log_id}/files/{file_id}")
async def victim_file(log_id: str, file_id: str, search_id: Optional[str] = Query(None, max_length=200),
                      download: bool = False, name: Optional[str] = Query(None, max_length=500)):
    """One file of a stealer log: an image (a screenshot) as itself, text as text, and for
    anything else {"binary": true}, to be downloaded (download=true: any file as it is)."""
    try:
        if download:
            return await _download(oathnet_service.file_path(log_id, file_id), search_id, name or file_id,
                                   "application/octet-stream")
        kind, content, cut = await oathnet_service.victim_file(log_id, file_id, search_id)
    except OathNetError as e:
        raise _refused(e) from None
    if kind == "binary":
        return JSONResponse({"binary": True}, headers={"Cache-Control": "no-store"})
    if kind.startswith("image/"):
        return Response(content, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})
    text = oathnet_service.as_text(content) + ("\n… (cut at 2 MB: download the file for all of it)" if cut else "")
    return PlainTextResponse(text, headers={"Cache-Control": "no-store"})
