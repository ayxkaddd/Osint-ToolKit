"""First start: create the one login. Everything else is in Settings, for when it is needed."""
import hmac
import ipaddress
import logging
import secrets
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import bcrypt
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import EmailStr, TypeAdapter, ValidationError

from services.tool_setup import gitfive_settings
from utils.config import update_env
from utils.static_assets import make_templates

logger = logging.getLogger(__name__)
router = APIRouter()
templates = make_templates()

CONFIG_PATH = Path(".env")
SETUP_COMPLETE_FLAG = Path(".setup_complete")
PASSWORD_MIN = 10
# bcrypt reads no further: longer passwords that start the same would all be one password
PASSWORD_MAX_BYTES = 72

# Until setup is done, anyone who can reach the port could create the admin account.
# Requests from this computer are trusted; from anywhere else the setup pages need
# this token, printed in the server console (setup_link_message).
SETUP_TOKEN = secrets.token_urlsafe(24)
SETUP_TOKEN_COOKIE = "setup_token"


def check_setup_complete() -> bool:
    """Check if setup has been completed"""
    return SETUP_COMPLETE_FLAG.exists() and CONFIG_PATH.exists()


def setup_link_message() -> str:
    return ("Setup is not complete. Open /setup in a browser on this computer, or from "
            f"another computer open /setup?token={SETUP_TOKEN} on this server's address.")


def _loopback_name(host: Optional[str]) -> bool:
    if host in ("localhost", "0.0.0.0"):
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


# Headers a reverse proxy adds for the visitor it passes on
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "via")


def is_local_request(request: Request) -> bool:
    """A browser on this computer. A reverse proxy here connects from this computer too,
    so it is told apart by what it sends: its headers, nginx's default HTTP/1.0, or a
    name other than this computer's (which also covers DNS rebinding)."""
    if not _loopback_name(request.client.host if request.client else ""):
        return False
    if request.scope.get("http_version") == "1.0" or any(h in request.headers for h in PROXY_HEADERS):
        return False
    try:
        names = [urlsplit("//" + request.headers.get("host", "")).hostname]
        names += [urlsplit(request.headers[h]).hostname for h in ("origin",) if h in request.headers]
    except ValueError:
        return False
    return all(_loopback_name(name) for name in names)


def valid_setup_token(token: Optional[str]) -> bool:
    return bool(token) and hmac.compare_digest(token, SETUP_TOKEN)


def setup_locked_response(request: Request, json_response: bool):
    message = ("Setup can only be done from the computer the server runs on, or with the "
               "setup link printed in the server console.")
    if json_response:
        return JSONResponse({"detail": message}, status_code=403)
    return templates.TemplateResponse(request, "setup_locked.html", {"message": message},
                                      status_code=403)


def save_env_config(config: dict[str, str]) -> None:
    """Into .env, keeping its other keys and comments."""
    update_env(config)


@router.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    if check_setup_complete():
        return RedirectResponse(url="/")
    return templates.TemplateResponse(request, "setup.html", {"password_min": PASSWORD_MIN,
                                                                       "password_max": PASSWORD_MAX_BYTES})


@router.post("/setup/admin")
def setup_admin(email: str = Form(...), password: str = Form(...)):
    """Create the login and finish setup; the page then signs in with it."""
    if check_setup_complete():
        raise HTTPException(status_code=409, detail="Setup is already done")
    email = email.strip()
    try:
        TypeAdapter(EmailStr).validate_python(email)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail="That email address doesn't look right") from e
    if len(password) < PASSWORD_MIN:
        raise HTTPException(status_code=400, detail=f"The password needs at least {PASSWORD_MIN} characters")
    if len(password.encode()) > PASSWORD_MAX_BYTES:
        raise HTTPException(status_code=400, detail=(
            f"The password is too long: at most {PASSWORD_MAX_BYTES} English letters, digits and signs "
            "(letters of other alphabets count as two or more)"))
    try:
        found = gitfive_settings()
    except Exception:       # a convenience: setup goes on without it
        logger.warning("Looking for GitFive failed", exc_info=True)
        found = {}
    try:
        save_env_config({
            **found,
            "ROOT_EMAIL": email,
            "ROOT_PASSWORD": bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode(),
            "JWT_SECRET": secrets.token_urlsafe(32),
        })
        SETUP_COMPLETE_FLAG.touch()
    except Exception as e:
        # the detail (paths, file errors) goes to the log, not the browser
        logger.exception("Saving the admin account failed")
        raise HTTPException(status_code=500, detail="Could not save the login - see the server log") from e
    return {"success": True}


@router.get("/setup/status")
def setup_status():
    return {"setup_complete": check_setup_complete()}
