"""The investigation page's own views (overview, table, map, people), watched identifiers, pages
kept as proof, recipes and pasted lists."""
import asyncio
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from routes.lookup_routes import _browser_regions, _require_investigation, _service_names, loopback
from services import page_capture, photo_compare, recipes, watches
from services.bulk_input import read_list
from services.entities import make_entity, type_label
from services.investigation_service import investigation_service
from services.job_manager import job_manager
from services.module_registry import MODULES_BY_ID, module_status, modules_for
from utils.json_codec import JSONResponse

router = APIRouter()
PHOTOS_AT_ONCE = 200
CASE = "/api/investigations/{investigation_id}"


def _watches(investigation_id: UUID) -> list[dict]:
    now = watches.running
    return [{**w, "running": now == (str(investigation_id), w["id"])} for w in investigation_service.get_watches(investigation_id)]


# ==================== OVERVIEW, TABLE, MAP ====================

@router.get(CASE + "/overview")
def overview(investigation_id: UUID):
    _require_investigation(investigation_id)
    found = investigation_service.case_overview(investigation_id, _service_names())
    return JSONResponse({**found, "watches": _watches(investigation_id)})


@router.get(CASE + "/table")
def case_table(investigation_id: UUID, format: Literal["json", "csv"] = "json"):
    info = _require_investigation(investigation_id)
    rows = investigation_service.case_table(investigation_id, _service_names())
    if format == "json":
        return JSONResponse({"rows": rows})
    name = "".join(c for c in str(info.get("name") or "") if c.isascii() and (c.isalnum() or c in " -_")).strip() or "case"
    return Response(investigation_service.case_table_csv(rows), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name[:80]} - records.csv"'})


@router.get(CASE + "/places")
def case_places(investigation_id: UUID):
    _require_investigation(investigation_id)
    return JSONResponse(investigation_service.case_places(investigation_id))


# ==================== PEOPLE ====================

class PeopleMark(BaseModel):
    cards: list[str] = Field(min_length=1, max_length=500)
    person: str = Field(max_length=500)
    verdict: Optional[Literal["same", "apart"]] = None


@router.get(CASE + "/people")
def case_people(investigation_id: UUID):
    _require_investigation(investigation_id)
    return JSONResponse(investigation_service.people(investigation_id))


@router.put(CASE + "/people")
def mark_people(investigation_id: UUID, body: PeopleMark):
    _require_investigation(investigation_id)
    try:
        investigation_service.mark_people(investigation_id, body.cards, body.person, body.verdict)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return JSONResponse(investigation_service.people(investigation_id))


@router.post(CASE + "/people/photos")
async def compare_photos(investigation_id: UUID):
    """Fetches the profile photos not compared yet and keeps their prints."""
    _require_investigation(investigation_id)
    waiting = (await asyncio.to_thread(investigation_service.photos_to_compare, investigation_id))[:PHOTOS_AT_ONCE]
    own = f"/api/investigations/{investigation_id}/files/"
    found = {}
    for url in [u for u in waiting if u.startswith(own)]:
        path = investigation_service.get_file_path(investigation_id, url[len(own):])
        found[url] = await asyncio.to_thread(photo_compare.photo_print, await asyncio.to_thread(path.read_bytes)) if path else None
    outside = [u for u in waiting if u.lower().startswith(("http://", "https://"))]
    found |= await photo_compare.prints(outside)
    found |= {u: None for u in waiting if u not in outside and u not in found}      # one of the app's own addresses
    failed = len(waiting) - len(found)
    await asyncio.to_thread(investigation_service.save_photo_hashes, investigation_id, found)
    people = await asyncio.to_thread(investigation_service.people, investigation_id)
    return JSONResponse({**people, "compared": sum(1 for p in found.values() if p), "failed": failed})


# ==================== WATCHED IDENTIFIERS ====================

class WatchRequest(BaseModel):
    type: str = Field(max_length=40)
    value: str = Field(max_length=500)
    modules: list[str] = Field(max_length=30)
    every: str
    allow_paid: bool = False


class WatchChange(BaseModel):
    every: Optional[str] = None
    paused: Optional[bool] = None
    seen: Optional[bool] = None
    run_now: Optional[bool] = None


@router.get(CASE + "/watches")
def list_watches(investigation_id: UUID):
    _require_investigation(investigation_id)
    return {"watches": _watches(investigation_id)}


@router.post(CASE + "/watches", status_code=201)
async def add_watch(investigation_id: UUID, body: WatchRequest):
    _require_investigation(investigation_id)
    paid = []
    for module_id in body.modules:
        module = MODULES_BY_ID.get(module_id)
        if module is None or body.type not in module.accepts:
            raise HTTPException(status_code=400, detail=f"{module.name if module else 'That module'} doesn't look up a {type_label(body.type).lower()}")
        if (await module_status(module))["cost"] == "paid":
            paid.append(module.name)
    if paid and not body.allow_paid:
        raise HTTPException(status_code=409, detail=f"{', '.join(paid)} would spend credits each time")
    try:
        watch = await asyncio.to_thread(investigation_service.add_watch, investigation_id, body.type, body.value, body.modules,
                                        body.every, body.allow_paid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    watches.wake()
    return {"watch": watch}


@router.patch(CASE + "/watches/{watch_id}")
async def change_watch(investigation_id: UUID, watch_id: str, body: WatchChange):
    _require_investigation(investigation_id)
    try:
        watch = await asyncio.to_thread(investigation_service.update_watch, investigation_id, watch_id, every=body.every, paused=body.paused,
                                        seen=body.seen, due=body.run_now)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if watch is None:
        raise HTTPException(status_code=404, detail="No longer watched")
    if body.run_now:
        watches.wake()
    return {"watch": watch}


@router.delete(CASE + "/watches/{watch_id}")
def delete_watch(investigation_id: UUID, watch_id: str):
    _require_investigation(investigation_id)
    if not investigation_service.delete_watch(investigation_id, watch_id):
        raise HTTPException(status_code=404, detail="No longer watched")
    return {"status": "deleted"}


# ==================== A PAGE AS PROOF ====================

class CaptureRequest(BaseModel):
    url: str = Field(min_length=4, max_length=4000)
    title: str = Field("", max_length=200)
    parent_result_id: Optional[str] = Field(None, max_length=100)
    again: bool = False         # save it although the case has it: the page may have changed


_capturing: set[tuple[str, str]] = set()       # (investigation, page) being saved now


def _saved_pages(investigation_id: UUID) -> list[dict]:
    """The pages the case has, the newest capture of each last."""
    return [{"url": item["url"], "result_id": item["result_id"], "saved_at": item.get("timestamp")}
            for item in investigation_service.manual_items(investigation_id)
            if item.get("source") == page_capture.SOURCE and item.get("url") and item.get("files")]


@router.get(CASE + "/captures")
def saved_pages(investigation_id: UUID):
    _require_investigation(investigation_id)
    return {"pages": _saved_pages(investigation_id)}


@router.post(CASE + "/capture", status_code=201)
async def capture_page(investigation_id: UUID, body: CaptureRequest):
    """Opens a public page and saves its picture, HTML and archive in the case, with their SHA-256.
    One the case has already is not saved again without ``again``: ``already`` and where it is."""
    _require_investigation(investigation_id)
    key = page_capture.page_key(body.url)
    if (str(investigation_id), key) in _capturing:
        raise HTTPException(status_code=409, detail="This page is being saved already")
    _capturing.add((str(investigation_id), key))
    try:
        for page in reversed([] if body.again else await asyncio.to_thread(_saved_pages, investigation_id)):
            if page_capture.page_key(page["url"]) == key:
                return JSONResponse({**page, "already": True})
        return await _capture(investigation_id, body)
    finally:
        _capturing.discard((str(investigation_id), key))


async def _capture(investigation_id: UUID, body: CaptureRequest) -> dict:
    parent = body.parent_result_id
    if parent and await asyncio.to_thread(investigation_service.get_result, investigation_id, parent) is None:
        parent = None
    try:
        page = await page_capture.capture(body.url.strip())
    except page_capture.CaptureError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    moved = page["url"] != page["asked"]
    lines = [f"Opened {page['at']:%Y-%m-%d %H:%M:%S} UTC with {page['browser']}, not signed in anywhere.",
             f"Page title: {page['title']}" if page["title"] else "",
             f"The site answered {page['status']}." if page["status"] else "The page was still loading after 35 seconds.",
             f"It led to {page['url']}" if moved else "",
             "Only the top of the page is in the picture; the HTML has all of it." if page["cut"] else "",
             "source.html is what the server sent, page.html the page after its scripts ran, capture.json how it was collected."
             if any(name == "capture.json" for name, _ in page["files"]) else "",
             f"Not kept: {', '.join(page['left_out'])}." if page.get("left_out") else ""]
    title = body.title.strip() or page["title"] or page["url"]
    try:
        saved = await asyncio.to_thread(
            investigation_service.add_manual_result, investigation_id, title=f"Page saved: {title}"[:200], source=page_capture.SOURCE,
            url=body.url.strip(), date=f"{page['at']:%Y-%m-%d}", text="\n".join(line for line in lines if line), files=page["files"],
            parent_result_id=parent, read_files=False)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"result_id": saved["result_id"], "title": page["title"], "status": page["status"], "url": page["url"],
            "saved_at": datetime.now().isoformat(), "already": False}


# ==================== RECIPES ====================

class RecipeRequest(BaseModel):
    recipe: str = Field(max_length=40)
    type: str = Field(max_length=40)
    value: str = Field(max_length=500)
    depth: int = Field(3, ge=1, le=6)


class RecipeAnswer(BaseModel):
    run: list[int] = Field(default_factory=list, max_length=500)


@router.get("/api/recipes")
def list_recipes(type: str):
    return {"recipes": recipes.recipes_for(type)}


@router.post("/api/recipes/run", status_code=201)
async def run_recipe(body: RecipeRequest, request: Request):
    current = investigation_service.get_current_investigation()
    if not current:
        raise HTTPException(status_code=409, detail="Select or create an investigation first - results are saved there")
    entity = make_entity(body.type, body.value, typed=True)
    if entity is None:
        raise HTTPException(status_code=400, detail=f"Not a valid {type_label(body.type).lower()}")
    try:
        run = recipes.start(body.recipe, entity.type, entity.value, str(current), body.depth, loopback(request),
                            request.cookies.get("access_token", ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"run": run.public()}


@router.get("/api/recipes/runs")
async def recipe_runs(investigation_id: Optional[str] = None):
    return {"runs": [r.public() for r in reversed(recipes.runs.values()) if not investigation_id or r.investigation_id == investigation_id]}


@router.post("/api/recipes/runs/{run_id}/answer")
async def answer_recipe(run_id: str, body: RecipeAnswer):
    """Which of the paid lookups it asks about to run (none: go on without them)."""
    if not recipes.answer(run_id, body.run):
        raise HTTPException(status_code=409, detail="It isn't waiting for an answer")
    return {"status": "going on"}


@router.delete("/api/recipes/runs/{run_id}")
async def stop_recipe(run_id: str):
    if not recipes.stop(run_id):
        raise HTTPException(status_code=404, detail="Not running")
    return {"status": "stopping"}


# ==================== A PASTED LIST ====================

class ListText(BaseModel):
    text: str = Field(max_length=2_000_000)


class ListLookup(BaseModel):
    module: str = Field(max_length=60)
    type: str = Field(max_length=40)
    value: str = Field(max_length=500)


class ListRequest(BaseModel):
    lookups: list[ListLookup] = Field(min_length=1, max_length=1000)
    batch: Optional[str] = Field(None, max_length=40)


@router.post("/api/lookup/list")
async def read_pasted_list(body: ListText, request: Request):
    """What is in a pasted list or CSV, and the modules for each type in it."""
    current = investigation_service.get_current_investigation()
    found = await asyncio.to_thread(read_list, body.text, _browser_regions(request))
    modules = {}
    for kind in dict.fromkeys(item["type"] for item in found["items"]):
        modules[kind] = [await module_status(m) for m in modules_for(kind)]
    return {**found, "modules": modules, "investigation_id": str(current) if current else None}


@router.post("/api/jobs/list", status_code=201)
async def start_jobs(body: ListRequest, request: Request):
    """Starts many lookups at once; GET /api/jobs?batch= follows them."""
    current = investigation_service.get_current_investigation()
    if not current:
        raise HTTPException(status_code=409, detail="Select or create an investigation first - results are saved there")
    ready = {}
    for module_id in {lookup.module for lookup in body.lookups}:
        module = MODULES_BY_ID.get(module_id)
        ready[module_id] = module is not None and (await module_status(module))["ready"]
    batch = body.batch or uuid4().hex[:12]
    started, skipped = 0, 0
    for lookup in body.lookups:
        entity = make_entity(lookup.type, lookup.value, typed=True)
        if entity is None or not ready[lookup.module] or entity.type not in MODULES_BY_ID[lookup.module].accepts:
            skipped += 1
            continue
        job_manager.submit(lookup.module, entity.type, entity.value, str(current), loopback(request),
                           request.cookies.get("access_token", ""), batch=batch)
        started += 1
    return {"batch": batch, "started": started, "skipped": skipped}


@router.delete("/api/jobs/list/{batch}")
async def stop_jobs(batch: str):
    stopped = sum(job_manager.cancel(j["id"]) for j in job_manager.list(limit=5000, batch=batch) if j["status"] in ("queued", "running"))
    return {"stopped": stopped}
