# routes/investigation_routes.py
from typing import Literal, Optional
from uuid import UUID
from fastapi import APIRouter, HTTPException, Query, Form, File, UploadFile, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.concurrency import run_in_threadpool
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field, ValidationError
from starlette.datastructures import FormData, UploadFile as FormUpload
from utils.investigation_decorator import live_result
from utils.json_codec import JSONResponse   # orjson when installed: large results and graphs
from utils.static_assets import make_templates
from services.entities import browser_regions, extract_entities, phone_suggestions
from services.investigations.constants import PICTURE_MAX_UPLOAD, TRASH_DAYS
from services.investigations.notes import NoteConflict
from services.investigations.transfer import CaseImportError, CaseImportMismatch
from services.investigations.graph import GraphConflict, GraphState
from services.investigation_service import (
    MANUAL_FILE_MAX_UPLOAD, MANUAL_FILES_MAX, MANUAL_SERVICE, MANUAL_TEXT_MAX, NOTE_IMAGE_MAX_UPLOAD, find_target,
    investigation_service,
)

router = APIRouter(prefix="/api/investigations")
templates = make_templates()

VALID_STATUSES = {"active", "completed", "archived"}

# The graph's saved view (5000 positions and the rest fit well under it)
GRAPH_STATE_MAX_BYTES = 2 * 1024 * 1024

# One "add manually" request: several files together
MANUAL_UPLOAD_MAX = 200 * 1024 * 1024
# Room in an upload for the text fields and the multipart wrapping around the files
FORM_ROOM = 1024 * 1024
IMPORT_UPLOAD_MAX = 4 * 1024 * 1024 * 1024
# Files added by hand that the browser may show; anything else is only downloaded
INLINE_FILE_TYPES = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "bmp": "image/bmp", "pdf": "application/pdf",
    **{ext: "text/plain; charset=utf-8" for ext in ("txt", "csv", "tsv", "log", "md", "json")},
}


class NoteCreate(BaseModel):
    title: str
    content: str
    note_type: str = "manual"
    related_result_id: Optional[str] = None
    tags: Optional[list[str]] = None


class SnapshotCreate(BaseModel):
    result_id: str


class BulkResultsRequest(BaseModel):
    action: Literal["delete", "move", "triage"]
    result_ids: list[str] = Field(min_length=1)
    target_investigation_id: Optional[UUID] = None
    status: Optional[str] = None


class NoteUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    tags: Optional[list[str]] = None
    # the version the editor loaded: a note saved since (another tab) is not written over
    base_updated_at: Optional[str] = None


def _require_investigation(investigation_id: UUID) -> dict:
    info = investigation_service.get_investigation_info(investigation_id)
    if info is None:
        raise HTTPException(status_code=404, detail=f"Investigation with ID {investigation_id} not found")
    return info


async def _limited_form(request: Request, limit: int, too_large: str, **limits) -> FormData:
    """The request's form, refused (413) once more than ``limit`` bytes of it came in.
    Counted on the stream: Content-Length can be missing, and by the time a route reads
    an uploaded file, the parser has already written all of it to a temporary file."""
    refusal = HTTPException(status_code=413, detail=too_large)
    if int(request.headers.get("content-length") or 0) > limit:
        raise refusal
    received = 0

    async def receive():
        nonlocal received
        message = await request.receive()
        received += len(message.get("body", b""))
        if received > limit:
            raise refusal
        return message

    return await Request(request.scope, receive).form(**limits)


PICTURE_TOO_LARGE = "Picture is too large (max 10 MB)"


async def _picture_form(request: Request) -> tuple[dict[str, str], Optional[bytes]]:
    """A case's form: its text fields, and its ``picture`` when one was chosen."""
    form = await _limited_form(request, PICTURE_MAX_UPLOAD + FORM_ROOM, PICTURE_TOO_LARGE)
    picture = form.get("picture")
    data = None
    if isinstance(picture, FormUpload) and picture.filename:
        data = await picture.read(PICTURE_MAX_UPLOAD + 1)
        if len(data) > PICTURE_MAX_UPLOAD:
            raise HTTPException(status_code=413, detail=PICTURE_TOO_LARGE)
    return {k: v for k, v in form.items() if isinstance(v, str)}, data or None


# ==================== INVESTIGATION ENDPOINTS ====================

@router.post("/create")
async def create_investigation(request: Request) -> JSONResponse:
    """Create a new investigation. Form fields: ``name``, ``description``,
    ``investigation_id`` and a ``picture`` file (all but the name optional)."""
    # Read here, not as Form() parameters: those are parsed before any limit applies
    fields, picture = await _picture_form(request)
    name, investigation_id = fields.get("name", ""), fields.get("investigation_id")
    if not name.strip():
        raise HTTPException(status_code=400, detail="Name is required")
    inv_id = None
    if investigation_id:
        try:
            inv_id = UUID(investigation_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid investigation_id format") from None

    try:
        created_id = investigation_service.create_investigation(
            name=name.strip(),
            description=fields.get("description", "").strip(),
            picture=picture,
            investigation_id=inv_id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    return JSONResponse(content={
        "status": "success",
        "message": "Investigation created successfully",
        "investigation_id": str(created_id),
        "investigation": investigation_service.get_investigation_info(created_id)
    })


@router.post("/set")
def set_current_investigation(investigation_id: UUID = Form(...)) -> JSONResponse:
    """Set the current active investigation"""
    if not investigation_service.set_current_investigation(investigation_id):
        raise HTTPException(status_code=404, detail=f"Investigation with ID {investigation_id} not found")
    return JSONResponse(content={
        "status": "success",
        "message": f"Current investigation set to {investigation_id}",
        "investigation": investigation_service.get_investigation_info(investigation_id)
    })


@router.get("/current")
def get_current_investigation() -> JSONResponse:
    """Get the current active investigation with details"""
    current_id = investigation_service.get_current_investigation()
    return JSONResponse(content={
        "status": "success",
        "investigation_id": str(current_id) if current_id else None,
        "investigation": investigation_service.get_investigation_info(current_id) if current_id else None
    })


@router.delete("/clear")
def clear_investigation() -> JSONResponse:
    """Clear the current investigation"""
    if not investigation_service.clear_investigation():
        raise HTTPException(status_code=500, detail="Failed to clear investigation")
    return JSONResponse(content={"status": "success"})


@router.get("/")
def list_all_investigations() -> JSONResponse:
    """List all investigations"""
    investigations = investigation_service.list_all_investigations()
    return JSONResponse(content={
        "status": "success",
        "count": len(investigations),
        "investigations": investigations
    })


@router.post("/import", status_code=201)
def import_investigation(request: Request, file: UploadFile = File(...), force: bool = False) -> JSONResponse:
    """A new investigation from an export of this toolkit (.zip, or its .json). One whose files
    changed since it was made answers 409 with what did; ``force`` imports it all the same."""
    if int(request.headers.get("content-length") or 0) > IMPORT_UPLOAD_MAX:
        raise HTTPException(status_code=413, detail="The file is larger than 4 GB")
    try:
        investigation_id = investigation_service.import_case(file.file, force)
    except CaseImportMismatch as e:
        return JSONResponse(status_code=409, content={"detail": str(e), "problems": e.problems[:50]})
    except CaseImportError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(status_code=201, content={
        "investigation": investigation_service.get_investigation_info(investigation_id)})


@router.get("/trash")
def list_trash() -> JSONResponse:
    """Deleted investigations, results and notes that can still be restored, newest first."""
    items = [{"kind": "case", **i} for i in investigation_service.list_trash()] + investigation_service.list_deleted()
    items.sort(key=lambda i: i["deleted_at"], reverse=True)
    return JSONResponse(content={"items": items, "days": TRASH_DAYS})


@router.delete("/trash/{trash_id}")
def purge_from_trash(trash_id: str) -> JSONResponse:
    """Delete it for good."""
    if not (investigation_service.purge_deleted(trash_id) or investigation_service.purge_case(trash_id)):
        raise HTTPException(status_code=404, detail="Not in the trash")
    return JSONResponse(content={"status": "success"})


@router.post("/trash/{trash_id}/restore")
def restore_from_trash(trash_id: str) -> JSONResponse:
    try:
        restored = investigation_service.restore_deleted(trash_id)
        if restored:
            return JSONResponse(content={"restored": restored, "investigation":
                                         investigation_service.get_investigation_info(restored["investigation_id"])})
        investigation_id = investigation_service.restore_investigation(trash_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    if investigation_id is None:
        raise HTTPException(status_code=404, detail="Not in the trash (deleted for good after "
                                                    f"{TRASH_DAYS} days)")
    return JSONResponse(content={"investigation": investigation_service.get_investigation_info(investigation_id)})


@router.get("/results/legacy")
def list_module_history(
    service_name: Optional[str] = Query(None, description="Filter by service name"),
    method_name: Optional[str] = Query(None, description="Filter by method name"),
    limit: int = Query(50, ge=1, le=500)
) -> JSONResponse:
    """Result summaries of the current investigation for one module (module history panel).

    Payloads are not included; fetch one with GET /{investigation_id}/results/{result_id}.
    """
    results = investigation_service.list_investigations(
        service_name=service_name,
        method_name=method_name,
        limit=limit
    )
    return JSONResponse(content={
        "status": "success",
        "count": len(results),
        "results": results
    })


@router.get("/{investigation_id}")
def get_investigation(investigation_id: UUID) -> JSONResponse:
    """Investigation info + result summaries"""
    result = investigation_service.get_investigation_result(investigation_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Investigation with ID {investigation_id} not found")
    return JSONResponse(content={"status": "success", **result})


@router.get("/{investigation_id}/info")
def get_investigation_info(investigation_id: UUID) -> JSONResponse:
    """Get investigation metadata only"""
    return JSONResponse(content={
        "status": "success",
        "investigation": _require_investigation(investigation_id)
    })


@router.get("/{investigation_id}/picture")
def get_investigation_picture(investigation_id: UUID):
    """Case picture (resized WebP). The URL carries a version, so it can be cached."""
    path = investigation_service.get_picture_path(investigation_id)
    if path is None:
        raise HTTPException(status_code=404, detail="No picture")
    return FileResponse(path, media_type="image/webp",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/{investigation_id}/results")
def get_investigation_results(investigation_id: UUID) -> JSONResponse:
    """Summaries of every result (newest first). Fetch payloads per result."""
    _require_investigation(investigation_id)
    results = investigation_service.get_investigation_results(investigation_id)
    return JSONResponse(content={
        "status": "success",
        "investigation_id": str(investigation_id),
        "results_count": len(results),
        "results": results
    })


@router.get("/{investigation_id}/results/{result_id}")
def get_investigation_result_detail(investigation_id: UUID, result_id: str, request: Request) -> JSONResponse:
    """Full record for one result, including grouped follow-up lookups (children).
    A lookup still streaming in the background comes back with ``running: true``
    and what it has found so far."""
    _require_investigation(investigation_id)
    record = investigation_service.get_result(investigation_id, result_id) or live_result(investigation_id, result_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Result not found")
    # what was looked up, as listings show it (module pages show it with a loaded result)
    record["target"] = find_target(record.get("parameters") or {})
    _describe_manual(record, browser_regions(request.headers.get("accept-language")))
    return JSONResponse(content={"status": "success", "result": record})


def _describe_manual(record: dict, regions: list[str]) -> None:
    """Things added by hand come with the identifiers found in them (so their text can show
    them in place) and the phone numbers written without a country code, with the full
    numbers each could be. Computed on reading: older ones get the current extraction."""
    for part in [record, *record.get("children", [])]:
        result = part.get("result")
        if part.get("service_name") != MANUAL_SERVICE or not isinstance(result, dict):
            continue
        no_code: list[str] = []
        written: dict[str, list[str]] = {}
        found = extract_entities(result, MANUAL_SERVICE, no_code, written)
        part["result"] = {
            **result,
            "found": [{"type": e.type, "value": e.value, "display": e.display, "path": path,
                       "written": written.get(e.key, [])} for e, path in found],
            "no_country_code": [{"typed": raw, "suggestions": phone_suggestions(raw, regions)} for raw in no_code],
        }


@router.get("/{investigation_id}/results/{result_id}/references")
def get_result_references(investigation_id: UUID, result_id: str) -> JSONResponse:
    """Notes that link to this result or hold a snapshot of it (asked before deleting it)."""
    _require_investigation(investigation_id)
    return JSONResponse(content={"status": "success",
                                 "notes": investigation_service.result_references(investigation_id, result_id)})


@router.delete("/{investigation_id}/results/{result_id}")
def delete_investigation_result(investigation_id: UUID, result_id: str) -> JSONResponse:
    _require_investigation(investigation_id)
    if not investigation_service.delete_result(investigation_id, result_id):
        raise HTTPException(status_code=404, detail="Result not found")
    return JSONResponse(content={"status": "success"})


@router.post("/{investigation_id}/results/bulk")
def bulk_update_results(investigation_id: UUID, body: BulkResultsRequest) -> JSONResponse:
    """Delete, move or set the assessment of several results at once."""
    _require_investigation(investigation_id)
    if body.action == "delete":
        done = investigation_service.delete_results(investigation_id, body.result_ids)
        return JSONResponse(content={"status": "success", "done": done})
    if body.action == "move":
        target = body.target_investigation_id
        if target is None or target == investigation_id:
            raise HTTPException(status_code=400, detail="Choose a different investigation to move to")
        _require_investigation(target)
        done = investigation_service.move_results(investigation_id, target, body.result_ids)
        return JSONResponse(content={"status": "success", "done": done})
    try:
        triage = investigation_service.set_results_triage(investigation_id, body.result_ids, body.status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(content={"status": "success", "done": list(triage), "triage": triage})


@router.get("/{investigation_id}/view", response_class=HTMLResponse)
def view_investigation_results(request: Request, investigation_id: UUID):
    """Render investigation results page"""
    _require_investigation(investigation_id)
    return templates.TemplateResponse(
        request,
        "investigation_results.html",
        {"investigation_id": str(investigation_id)}
    )


@router.get("/{investigation_id}/results/{result_id}/changes")
def get_result_changes(investigation_id: UUID, result_id: str) -> JSONResponse:
    """What changed since the previous run of the same lookup (null when it's the first)."""
    _require_investigation(investigation_id)
    if investigation_service.get_result(investigation_id, result_id) is None:
        raise HTTPException(status_code=404, detail="Result not found")
    return JSONResponse(content={"status": "success",
                                 "changes": investigation_service.result_changes(investigation_id, result_id)})


@router.get("/{investigation_id}/graph")
def get_investigation_graph(investigation_id: UUID, noise: Optional[bool] = None) -> JSONResponse:
    """The graph's first view: identifiers, the cards (accounts, breaches...) between them, big
    sets folded into groups (opened with /graph/expand). ``noise``: boilerplate and false positives too."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.get_graph(investigation_id, noise=noise))


@router.get("/{investigation_id}/graph/state")
def get_graph_state(investigation_id: UUID) -> JSONResponse:
    """The saved view: positions, opened and folded nodes, hidden and removed ones,
    what the analyst added, zoom and filters."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.get_graph_state(investigation_id))


@router.put("/{investigation_id}/graph/state")
async def put_graph_state(investigation_id: UUID, request: Request) -> JSONResponse:
    """Replace the saved view (the browser sends it whole, a moment after each change)."""
    _require_investigation(investigation_id)
    if int(request.headers.get("content-length") or 0) > GRAPH_STATE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="The graph view is too large")
    body = await request.body()
    if len(body) > GRAPH_STATE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="The graph view is too large")
    try:
        state = GraphState.model_validate_json(body)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors(include_url=False, include_input=False, include_context=False)) from e
    try:
        saved = await run_in_threadpool(investigation_service.save_graph_state, investigation_id, state,
                                        request.headers.get("x-graph-revision"))
    except GraphConflict as exc:
        raise HTTPException(status_code=409, detail="A newer graph view was saved in another tab") from exc
    return JSONResponse(content={"status": "success", "updated_at": saved["updated_at"]})


@router.get("/{investigation_id}/graph/search")
def search_graph(investigation_id: UUID, q: str = Query(..., min_length=1, max_length=200),
                 noise: bool = False, offset: int = Query(0, ge=0)) -> JSONResponse:
    """Identifiers matching ``q``, with what to open to reach the ones that are folded."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.search_graph(investigation_id, q, noise=noise, offset=offset))


@router.get("/{investigation_id}/graph/export")
def export_graph(investigation_id: UUID, format: Literal["json", "gexf"] = "json", noise: bool = False):
    """The whole graph to download: JSON, or GEXF for Gephi."""
    info = _require_investigation(investigation_id)
    name = "".join(c if c.isalnum() or c in "-_" else "-" for c in (info.get("name") or "investigation"))[:60]
    if format == "gexf":
        body = investigation_service.export_graph_gexf(investigation_id, noise=noise)
        return Response(body, media_type="application/gexf+xml",
                        headers={"Content-Disposition": f'attachment; filename="{name}-graph.gexf"'})
    return JSONResponse(content=investigation_service.export_graph(investigation_id, noise=noise),
                        headers={"Content-Disposition": f'attachment; filename="{name}-graph.json"'})


@router.put("/{investigation_id}/graph/image")
async def put_graph_image(investigation_id: UUID, request: Request) -> JSONResponse:
    """A picture of the graph as it was left, put in the case report."""
    _require_investigation(investigation_id)
    if int(request.headers.get("content-length") or 0) > NOTE_IMAGE_MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="The picture is too large")
    data = await request.body()
    if len(data) > NOTE_IMAGE_MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="The picture is too large")
    try:
        await run_in_threadpool(investigation_service.save_graph_image, investigation_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(content={"status": "success"})


@router.get("/{investigation_id}/graph/image")
def get_graph_image(investigation_id: UUID):
    _require_investigation(investigation_id)
    image = investigation_service.graph_image(investigation_id)
    if image is None:
        raise HTTPException(status_code=404, detail="No picture of the graph yet")
    return Response(image, media_type="image/webp", headers={"Cache-Control": "no-store"})


@router.get("/{investigation_id}/graph/node")
def get_graph_node(investigation_id: UUID, node: str = Query(..., max_length=2000), noise: bool = False) -> JSONResponse:
    """One node for the side panel: its facts, what it holds and the lookups that found it."""
    _require_investigation(investigation_id)
    details = investigation_service.graph_node_details(investigation_id, node, noise=noise)
    if details is None:
        raise HTTPException(status_code=404, detail="Not in the graph")
    return JSONResponse(content=details)


@router.get("/{investigation_id}/graph/expand")
def expand_graph_node(investigation_id: UUID, node: str = Query(..., max_length=2000),
                      offset: int = Query(0, ge=0), limit: int = Query(40, ge=1, le=200),
                      noise: bool = False) -> JSONResponse:
    """The children of one identifier, card or group, a page at a time."""
    _require_investigation(investigation_id)
    expanded = investigation_service.expand_graph_node(investigation_id, node, offset, limit, noise=noise)
    if expanded is None:
        raise HTTPException(status_code=404, detail="Not in the graph")
    return JSONResponse(content=expanded)


@router.get("/{investigation_id}/export")
def export_investigation(investigation_id: UUID, format: Literal["json", "zip"] = "json"):
    """Export the investigation: its data and results as JSON, or (``format=zip``) a .zip
    with that JSON as investigation.json plus the originals and the log, the files added
    manually, note images and the picture, and the SHA-256 of each (manifest.sha256)."""
    info = _require_investigation(investigation_id)
    export_data = investigation_service.export_data(investigation_id)
    clean_name = "".join(c for c in info.get("name", "investigation") if c.isalnum() or c in (" ", "-", "_")).strip().replace(" ", "_")
    if format == "zip":
        archive = investigation_service.export_archive(investigation_id, export_data)
        return FileResponse(archive, media_type="application/zip",
                            filename=f"{clean_name or 'investigation'}_{investigation_id}.zip",
                            background=BackgroundTask(archive.unlink, missing_ok=True))
    investigation_service.log_export(investigation_id)
    filename = f"{clean_name or 'investigation'}_{investigation_id}.json"
    return JSONResponse(
        content=export_data,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.put("/{investigation_id}")
async def update_investigation(investigation_id: UUID, request: Request) -> JSONResponse:
    """Update investigation metadata. Accepts multipart/form data (with optional
    ``picture`` file and ``remove_picture``) or a JSON body."""
    content_type = request.headers.get("content-type", "")
    picture = None
    if content_type.startswith("application/json"):
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from None
    else:
        data, picture = await _picture_form(request)

    status = data.get("status")
    if status is not None and status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Status must be one of {sorted(VALID_STATUSES)}")
    name = data.get("name")
    if name is not None and not str(name).strip():
        raise HTTPException(status_code=400, detail="Name cannot be empty")

    try:
        success = investigation_service.update_investigation(
            investigation_id=investigation_id,
            name=str(name).strip() if name is not None else None,
            description=data.get("description"),
            picture=picture,
            status=status,
            remove_picture=str(data.get("remove_picture", "")).lower() in ("1", "true", "yes", "on")
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not success:
        raise HTTPException(status_code=404, detail=f"Investigation with ID {investigation_id} not found")
    return JSONResponse(content={
        "status": "success",
        "message": "Investigation updated successfully",
        "investigation": investigation_service.get_investigation_info(investigation_id)
    })


@router.delete("/{investigation_id}")
def delete_investigation(investigation_id: UUID) -> JSONResponse:
    """Move an investigation and all its results to the trash (restorable for TRASH_DAYS)."""
    if not investigation_service.delete_investigation(investigation_id):
        raise HTTPException(status_code=404, detail=f"Investigation with ID {investigation_id} not found")
    return JSONResponse(content={
        "status": "success",
        "message": f"Moved to the trash: it can be restored for {TRASH_DAYS} days"
    })


# ==================== NOTES ENDPOINTS ====================

@router.post("/{investigation_id}/notes")
def create_note(investigation_id: UUID, note: NoteCreate) -> JSONResponse:
    """Create a new note for an investigation"""
    try:
        note_id = investigation_service.create_note(
            investigation_id=investigation_id,
            title=note.title,
            content=note.content,
            note_type=note.note_type,
            related_result_id=note.related_result_id,
            tags=note.tags
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(content={
        "status": "success",
        "message": "Note created successfully",
        "note_id": str(note_id),
        "updated_at": (investigation_service.get_note(investigation_id, note_id) or {}).get("updated_at"),
    }, status_code=201)


@router.get("/{investigation_id}/notes")
def get_investigation_notes(
    investigation_id: UUID,
    note_type: Optional[str] = Query(None, description="Filter by note type"),
    tags: Optional[str] = Query(None, description="Comma-separated list of tags to filter by")
) -> JSONResponse:
    """Get all notes for an investigation with optional filtering"""
    _require_investigation(investigation_id)
    tags_list = [tag.strip() for tag in tags.split(",")] if tags else None
    notes = investigation_service.get_investigation_notes(
        investigation_id=investigation_id,
        note_type=note_type,
        tags=tags_list
    )
    return JSONResponse(content={
        "status": "success",
        "investigation_id": str(investigation_id),
        "notes_count": len(notes),
        "notes": notes
    })


@router.post("/{investigation_id}/note-images", status_code=201)
async def upload_note_image(investigation_id: UUID, request: Request) -> JSONResponse:
    """Add an image for notes. The form field is ``image``; its filename is not used."""
    _require_investigation(investigation_id)
    too_large = "Image is too large (max 20 MB)"
    form = await _limited_form(request, NOTE_IMAGE_MAX_UPLOAD + FORM_ROOM, too_large)
    upload = form.get("image")
    if not isinstance(upload, FormUpload):
        raise HTTPException(status_code=400, detail="No image in the request")
    data = await upload.read(NOTE_IMAGE_MAX_UPLOAD + 1)
    if len(data) > NOTE_IMAGE_MAX_UPLOAD:
        raise HTTPException(status_code=413, detail=too_large)
    try:
        name = await run_in_threadpool(investigation_service.save_note_image, investigation_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(content={"status": "success",
                                 "url": f"/api/investigations/{investigation_id}/note-images/{name}"}, status_code=201)


@router.get("/{investigation_id}/note-images/{name}")
def get_note_image(investigation_id: UUID, name: str):
    path = investigation_service.get_note_image_path(investigation_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(path, media_type="image/webp", headers={
        "Cache-Control": "private, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
    })


@router.post("/{investigation_id}/manual", status_code=201)
async def add_manual_result(investigation_id: UUID, request: Request) -> JSONResponse:
    """Save data found outside the toolkit: text, identifiers, a link, a date and files.
    With ``parent_result_id`` it is grouped under that result."""
    _require_investigation(investigation_id)
    form = await _limited_form(request, MANUAL_UPLOAD_MAX + FORM_ROOM,
                               "Too much at once (max 200 MB) - add the files in several steps",
                               max_files=MANUAL_FILES_MAX, max_fields=20, max_part_size=MANUAL_TEXT_MAX + 64 * 1024)
    fields = {key: form.get(key) if isinstance(form.get(key), str) else ""
              for key in ("title", "source", "url", "date", "text", "identifiers", "parent_result_id", "type")}
    files = []
    for upload in form.getlist("files"):
        if not isinstance(upload, FormUpload) or not upload.filename:
            continue   # the browser sends an empty part when no file was chosen
        data = await upload.read(MANUAL_FILE_MAX_UPLOAD + 1)
        if len(data) > MANUAL_FILE_MAX_UPLOAD:
            raise HTTPException(status_code=413, detail=f"{upload.filename} is too large (max 50 MB)")
        files.append((upload.filename, data))
    parent = fields.pop("parent_result_id") or None
    try:
        saved = await run_in_threadpool(investigation_service.add_manual_result, investigation_id,
                                        files=files, parent_result_id=parent, **fields)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    regions = browser_regions(request.headers.get("accept-language"))
    saved["no_country_code"] = [{"typed": raw, "suggestions": phone_suggestions(raw, regions)}
                                for raw in saved.get("no_country_code", [])]
    return JSONResponse(content={"status": "success", **saved}, status_code=201)


class ManualIdentifier(BaseModel):
    type: str = Field(..., max_length=40)
    value: str = Field(..., min_length=1, max_length=500)
    child_id: Optional[str] = Field(None, max_length=64)


@router.post("/{investigation_id}/results/{result_id}/identifiers", status_code=201)
def add_manual_identifier(investigation_id: UUID, result_id: str, body: ManualIdentifier) -> JSONResponse:
    """Add an identifier to something added by hand (e.g. the full number picked for a
    phone number written without its country code)."""
    _require_investigation(investigation_id)
    try:
        entity = investigation_service.add_manual_identifier(investigation_id, result_id, body.child_id,
                                                             body.type, body.value)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if entity is None:
        raise HTTPException(status_code=404, detail="Not something added by hand")
    return JSONResponse(content={"status": "success", "type": entity.type, "value": entity.value}, status_code=201)


# ==================== ORIGINALS AND THE LOG (services/investigations/custody.py) ====================

LOG_SHOWN = 500


@router.get("/{investigation_id}/custody")
def get_custody(investigation_id: UUID, log: bool = False) -> JSONResponse:
    """The last check of the case's originals; with ``log`` also its last lines, newest first."""
    _require_investigation(investigation_id)
    found = {"check": investigation_service.last_check(investigation_id)}
    if log:
        lines, _ = investigation_service.read_case_log(investigation_id)
        found.update(total=len(lines), lines=[{k: v for k, v in line.items() if k not in ("files", "gone", "prev", "hash")}
                                              for line in reversed(lines[-LOG_SHOWN:])])
    return JSONResponse(content=found)


@router.post("/{investigation_id}/custody/check")
def check_custody(investigation_id: UUID) -> JSONResponse:
    _require_investigation(investigation_id)
    return JSONResponse(content={"check": investigation_service.check_case(investigation_id)})


@router.get("/{investigation_id}/results/{result_id}/custody")
def get_result_custody(investigation_id: UUID, result_id: str) -> JSONResponse:
    """A result's originals, and what happened to it since it was collected."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.result_custody(investigation_id, result_id))


@router.get("/{investigation_id}/originals/{name}")
def get_original(investigation_id: UUID, name: str):
    path = investigation_service.get_original_path(investigation_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="Original not found")
    # the file itself, not unpacked on the way: its SHA-256 is the one in the log
    return FileResponse(path, media_type="application/octet-stream", filename=name, content_disposition_type="attachment")


@router.get("/{investigation_id}/files/{name}")
def get_manual_file(investigation_id: UUID, name: str, download: bool = False, filename: str = ""):
    """A file added by hand. Images, PDFs and plain text open in the browser; the rest
    (and anything with ``download=1``) is downloaded under ``filename``."""
    path = investigation_service.get_file_path(investigation_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    media_type = INLINE_FILE_TYPES.get(name.rsplit(".", 1)[-1])
    headers = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
    if media_type != "application/pdf":
        # Chrome won't show PDFs in a sandbox; everything else gets no scripts or plugins
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    if download or media_type is None:
        clean = "".join(c for c in filename if c.isprintable() and c not in '\\/"').strip()[:200]
        return FileResponse(path, media_type="application/octet-stream", headers=headers,
                            filename=clean or name, content_disposition_type="attachment")
    return FileResponse(path, media_type=media_type, headers=headers, content_disposition_type="inline")


@router.get("/{investigation_id}/notes/view", response_class=HTMLResponse)
def view_investigation_notes(request: Request, investigation_id: UUID):
    """Render investigation notes page (registered before /{note_id} so "view"
    is not captured as a note id)."""
    _require_investigation(investigation_id)
    return templates.TemplateResponse(
        request,
        "notes.html",
        {"investigation_id": str(investigation_id)}
    )


@router.post("/{investigation_id}/snapshots")
def create_snapshot(investigation_id: UUID, body: SnapshotCreate) -> JSONResponse:
    """Copy a result for a note, so the note keeps it even if the result is deleted."""
    _require_investigation(investigation_id)
    snapshot = investigation_service.create_snapshot(investigation_id, body.result_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Result not found")
    return JSONResponse(content={"status": "success", "snapshot": snapshot}, status_code=201)


@router.get("/{investigation_id}/snapshots/{snapshot_id}")
def get_snapshot(investigation_id: UUID, snapshot_id: str) -> JSONResponse:
    _require_investigation(investigation_id)
    snapshot = investigation_service.get_snapshot(investigation_id, snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return JSONResponse(content={"status": "success", "snapshot": snapshot})


@router.get("/{investigation_id}/notes/{note_id}")
def get_note(investigation_id: UUID, note_id: UUID) -> JSONResponse:
    note = investigation_service.get_note(investigation_id, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail=f"Note with ID {note_id} not found")
    return JSONResponse(content={"status": "success", "note": note})


@router.put("/{investigation_id}/notes/{note_id}")
def update_note(investigation_id: UUID, note_id: UUID, note: NoteUpdate) -> JSONResponse:
    try:
        saved = investigation_service.update_note(
            investigation_id=investigation_id,
            note_id=note_id,
            title=note.title,
            content=note.content,
            tags=note.tags,
            base_updated_at=note.base_updated_at,
        )
    except NoteConflict as e:
        return JSONResponse(status_code=409, content={
            "detail": "This note was changed in another tab or window", "note": e.note})
    if not saved:
        raise HTTPException(status_code=404, detail=f"Note with ID {note_id} not found")
    return JSONResponse(content={"status": "success", "message": "Note updated successfully",
                                 "updated_at": saved["updated_at"]})


@router.delete("/{investigation_id}/notes/{note_id}")
def delete_note(investigation_id: UUID, note_id: UUID) -> JSONResponse:
    if not investigation_service.delete_note(investigation_id, note_id):
        raise HTTPException(status_code=404, detail=f"Note with ID {note_id} not found")
    return JSONResponse(content={"status": "success", "message": f"Note {note_id} deleted successfully"})


@router.get("/{investigation_id}/graph/reveal")
def reveal_graph_node(investigation_id: UUID, node: str = Query(..., max_length=2000),
                      noise: bool = False) -> JSONResponse:
    """What to open, from the top, to reach a node wherever it is folded."""
    _require_investigation(investigation_id)
    revealed = investigation_service.reveal_graph_node(investigation_id, node, noise=noise)
    if revealed is None:
        raise HTTPException(status_code=404, detail="Not in the graph")
    return JSONResponse(content=revealed)


@router.get("/{investigation_id}/graph/times")
def graph_times(investigation_id: UUID, noise: bool = False) -> JSONResponse:
    """Every record with a date, for the time bar."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.graph_times(investigation_id, noise=noise))


@router.get("/{investigation_id}/graph/summary")
def graph_summary(investigation_id: UUID, noise: bool = False) -> JSONResponse:
    """What we know: names, photos, places, contacts, accounts and breaches, counted."""
    _require_investigation(investigation_id)
    return JSONResponse(content=investigation_service.graph_summary(investigation_id, noise=noise))
