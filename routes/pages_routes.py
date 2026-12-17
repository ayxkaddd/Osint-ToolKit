from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pathlib import Path

from services.investigation_service import investigation_service
from utils.static_assets import make_templates

router = APIRouter()
templates = make_templates()

@router.get('/')
def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")

@router.post("/")
def index_post(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")

# Browsers and other tools ask for /favicon.ico; the pages link /static/favicon.svg
@router.get('/favicon.ico', include_in_schema=False)
def favicon():
    return FileResponse("static/favicon.ico", media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})

@router.get('/dashboard')
def dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="dashboard.html")

@router.get('/gitfive')
def gitfive_page(request: Request):
    return templates.TemplateResponse(request=request, name="gitfive.html")

@router.get('/ns')
def ns_lookup_page(request: Request):
    return templates.TemplateResponse(request=request, name="ns_lookup.html")

@router.get('/oi')
def oi_page(request: Request):
    return templates.TemplateResponse(request=request, name="oi.html")

@router.get('/cavalier')
def cavalier_page(request: Request):
    return templates.TemplateResponse(request=request, name="cavalier.html")

@router.get('/email-accounts')
def email_accounts_page(request: Request):
    return templates.TemplateResponse(request=request, name="email_accounts.html")

@router.get('/phone-accounts')
def phone_accounts_page(request: Request):
    return templates.TemplateResponse(request=request, name="phone_accounts.html")

@router.get('/oathnet')
def oathnet_page(request: Request):
    return templates.TemplateResponse(request=request, name="oathnet.html")

@router.get('/website')
def website_page(request: Request):
    return templates.TemplateResponse(request=request, name="website.html")

@router.get('/email-finder')
def email_finder_page(request: Request):
    return templates.TemplateResponse(request=request, name="email_finder.html")

@router.get('/payment')
def payment_page(request: Request):
    return templates.TemplateResponse(request=request, name="payment.html")

@router.get('/share-link')
def share_link_page(request: Request):
    return templates.TemplateResponse(request=request, name="share_link.html")

@router.get('/whois')
def whois_page(request: Request):
    return templates.TemplateResponse(request=request, name="whois_history.html")

@router.get('/phone')
def phone_page(request: Request):
    return templates.TemplateResponse(request=request, name="phone.html")

@router.get('/telegram_auth')
def telegram_auth_page(request: Request):
    return templates.TemplateResponse(request=request, name="telegram_auth.html")

@router.get('/vk')
def vk_page(request: Request):
    return templates.TemplateResponse(request=request, name="vk_history.html")

@router.get('/dnsrecon')
def dnsrecon_page(request: Request):
    return templates.TemplateResponse(request=request, name="dnsrecon.html")

@router.get('/username')
def username_page(request: Request):
    return templates.TemplateResponse(request=request, name="username.html")
    

@router.get('/investigations')
def investigations_page(request: Request):
    return templates.TemplateResponse(request=request, name="investigations_dash.html")

@router.get('/investigations/{investigation_id}/graph')
def investigation_graph_page(request: Request, investigation_id: UUID):
    """The investigation's graph on the whole screen."""
    info = investigation_service.get_investigation_info(investigation_id)
    if info is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return templates.TemplateResponse(request, "investigation_graph.html", {
        "investigation_id": str(investigation_id), "investigation_name": info.get("name") or "Untitled"})

@router.get('/ghunt')
def ghunt_page(request: Request):
    return templates.TemplateResponse(request=request, name="ghunt.html")

@router.get('/face-search')
def face_search_page(request: Request):
    return templates.TemplateResponse(request=request, name="face_search.html")

@router.get("/reports/{filename}")
def get_report(filename: str):
    REPORTS_DIR = Path("reports").resolve()

    try:
        requested_path = (REPORTS_DIR / filename).resolve()
        if not requested_path.is_relative_to(REPORTS_DIR):
            return HTMLResponse("Access denied", status_code=403)
        if not requested_path.is_file():
            return HTMLResponse("File not found", status_code=404)
        return FileResponse(str(requested_path))
    except (ValueError, OSError):
        return HTMLResponse("Invalid file path", status_code=400)


@router.get("/notes/")
def notes_page(request: Request):
    current = investigation_service.get_current_investigation()
    if not current:
        return RedirectResponse(url="/investigations")
    return templates.TemplateResponse(
        request=request,
        name="notes.html",
        context={"investigation_id": str(current)}
    )

@router.get("/funstat")
def funstat_page(request: Request):
    return templates.TemplateResponse(request=request, name="funstat.html")


@router.get("/websearch")
def websearch_page(request: Request):
    return templates.TemplateResponse(request=request, name="web_search.html")


@router.get("/lookup")
def lookup_page(request: Request):
    return templates.TemplateResponse(request=request, name="lookup.html")


@router.get("/ip")
def ip_page(request: Request):
    return templates.TemplateResponse(request=request, name="ip.html")


@router.get("/settings")
def settings_page(request: Request):
    return templates.TemplateResponse(request=request, name="settings.html")


# Pages renamed with their modules; old links and bookmarks keep working
_OLD_PAGES = {"/git": "/gitfive", "/api": "/oi", "/hlr": "/phone"}


def _redirect_old_page(request: Request):
    target = _OLD_PAGES[request.url.path]
    return RedirectResponse(f"{target}?{request.url.query}" if request.url.query else target, status_code=301)


for _old in _OLD_PAGES:
    router.add_api_route(_old, _redirect_old_page, methods=["GET"], include_in_schema=False)
