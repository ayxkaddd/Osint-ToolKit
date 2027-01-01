"""Static files the browser can keep, and pages that ask for them by version.

Templates write ``{{ static_url('js/main.js') }}``: the address carries a version made
from the file's size and time, so the browser keeps it for good and asks again only
when the file changes. Files fetched without a version (the ES modules main.js
imports, pictures named in scripts) are checked with the server each time, a quick
304 while they are unchanged, so an edited file never stays stale in the browser."""
import hashlib
import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from utils import config

STATIC_DIR = Path("static")
CACHE_FOREVER = "public, max-age=31536000, immutable"
CACHE_CHECK = "no-cache"

# path -> ((mtime_ns, size), version)
_versions: dict[str, tuple[tuple[int, int], str]] = {}


def asset_version(path: str) -> str:
    """A short version of a file under static/ ("" when it doesn't exist)."""
    try:
        stat = (STATIC_DIR / path).stat()
    except OSError:
        return ""
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _versions.get(path)
    if cached and cached[0] == key:
        return cached[1]
    version = hashlib.sha1(f"{key[0]}:{key[1]}".encode()).hexdigest()[:10]
    _versions[path] = (key, version)
    return version


def static_url(path: str) -> str:
    path = path.lstrip("/")
    if path.startswith("static/"):
        path = path[len("static/"):]
    version = asset_version(path)
    return f"/static/{path}?v={version}" if version else f"/static/{path}"


def snow_on() -> bool:
    """The temporary New Year snow (templates/snow.html), on unless Settings turned it off."""
    return (config.get_setting("SNOW") or "true").lower() == "true"


def make_templates() -> Jinja2Templates:
    """The app's templates, with ``static_url`` available in every one."""
    templates = Jinja2Templates(directory="templates")
    templates.env.globals["static_url"] = static_url
    templates.env.globals["snow_on"] = snow_on
    return templates


class CachedStaticFiles(StaticFiles):
    """StaticFiles whose answers say how long the browser may keep them."""

    def file_response(self, full_path, stat_result: os.stat_result, scope, status_code: int = 200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        query = scope.get("query_string", b"")
        versioned = query.startswith(b"v=") or b"&v=" in query
        response.headers["Cache-Control"] = CACHE_FOREVER if versioned else CACHE_CHECK
        return response
