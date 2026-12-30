if __name__ == "__main__":      # python main.py [--debug]: before anything below is loaded
    import sys
    from utils.launch import run
    sys.exit(run())

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.exception_handlers import http_exception_handler
from utils.compression import GzipMiddleware
from utils.http_check import HTTPCheck, cookie_hook
from utils.static_assets import CachedStaticFiles, make_templates
from starlette.exceptions import HTTPException as StarletteHTTPException
import asyncio
import hmac
from contextlib import asynccontextmanager
import logging
import re
import time
from collections import deque
from typing import Optional
from urllib.parse import urlencode, urlsplit

from models.auth_models import AuthDetails
from routes import (
    case_routes,
    cavalier_routes,
    oathnet_routes,
    face_search_routes,
    investigation_routes,
    setup_routes,
    share_link_routes,
    username_routes,
    dnsrecon_routes,
    gitfive_routes,
    ghunt_routes,
    hlr_routes,
    lookup_routes,
    oi_routes,
    plugin_routes,
    resources_routes,
    settings_routes,
    pages_routes,
    ns_routes,
    proxy_routes,
    updates_routes,
    web_search_routes,
    website_routes,
    email_finder_routes,
    email_accounts_routes,
    phone_accounts_routes,
    whois_routes,
    telegram_routes,
    funstat_routes,
)
from auth.auth_handler import TOKEN_TTL, AuthHandler
from services import plugin_loader
from utils import debug_log, single_process
from utils.config import get_setting, load_env, owner_only

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)
# httpx logs every request's full URL at INFO, query string included, and several
# services can only take their key there (?key=, apiKey=): keep those out of the log
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


load_env()
if debug_log.asked_for() and debug_log.start():
    logger.info("Writing a debug log to %s: read it before you post it", debug_log.LOG_PATH.resolve())
owner_only("media", 0o700)      # avatars and media of the people looked up

# Paths reachable without a session
PUBLIC_PATHS = {"/", "/login", "/logout", "/favicon.ico"}
# Setup endpoints that stay public after setup is complete (read-only)
PUBLIC_AFTER_SETUP = {"/setup/status"}
# Prefixes whose callers expect JSON rather than an HTML redirect
API_PREFIXES = ("/api/", "/funstat/", "/web/", "/auth/", "/setup/")

# Pages may only run the app's own script files: no inline <script> or on…="" handlers
# (markup uses data-click, see main.js), no eval. Pictures come from anywhere (results
# show remote avatars and site icons); everything else only from this server.
PAGE_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https: http:",
    "media-src 'self' blob:",
    "connect-src 'self'",
    "frame-src 'none'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "object-src 'none'",
])

# What under API_PREFIXES a browser may load as a page, a picture, a script or a download:
# files and reports. Everything else there answers the app's own fetch() and EventSource only,
# so a picture address in looked-up data can't run a lookup as the user
LOADABLE_API = re.compile(
    r"/api/investigations/[^/]+/(view|notes/view|report|export|picture|table|graph/export|graph/image"
    r"|files/[^/]+|note-images/[^/]+|originals/[^/]+)"
    r"|/api/oi/icon/[^/]+|/api/plugins/(client\.js|[^/]+/icon)"
    r"|/api/oathnet/victims/[^/]+/(archive|files/[^/]+)"
    r"|/funstat/media/(avatars|thumbnails|files)/[^/]+")

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
# Addresses with failed logins remembered at once
LOGIN_TRACKED_MAX = 10_000


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Telegram connects on first use (Funstat media, VK, status checks), not at startup.
    # The proxy pool primes and refreshes itself in the background so no lookup ever
    # waits on fetching or health-checking proxies.
    # Refuses to start when another process already serves this folder (see utils/single_process.py)
    try:
        single_process.hold()
    except single_process.AnotherServerRunning as e:
        logger.error("%s", e)
        single_process.stop_supervisor()
        raise
    if not setup_routes.check_setup_complete():
        logger.warning(setup_routes.setup_link_message())
    debug_log.describe_setup()
    from services.proxy_pool import pool
    proxy_task = asyncio.create_task(pool.run_forever())
    # Username search's sites: which checks can be trusted (services/site_health.py)
    from routes.username_routes import search_service
    from services import site_health
    sites_task = asyncio.create_task(site_health.run_forever(search_service))
    # Email accounts' checks, tested the same way (services/email_accounts/)
    from services import email_accounts
    email_checks_task = asyncio.create_task(email_accounts.run_forever())
    from services import phone_accounts
    phone_checks_task = asyncio.create_task(phone_accounts.run_forever())
    # Share links found in saved results are read on this loop (services/share_link_auto.py)
    from services import share_link_auto
    share_link_auto.bind(asyncio.get_running_loop())
    # Apple's masked phones are fetched on this loop too (services/apple_phones_auto.py)
    from services import apple_phones_auto
    apple_phones_auto.bind(asyncio.get_running_loop())
    # Identifiers looked up again on a schedule (services/watches.py)
    from services import watches
    watches_task = asyncio.create_task(watches.run_forever(app))
    from services import custody_check
    custody_task = asyncio.create_task(custody_check.run_forever())
    yield
    watches_task.cancel()
    custody_task.cancel()
    proxy_task.cancel()
    sites_task.cancel()
    email_checks_task.cancel()
    phone_checks_task.cancel()
    from routes.funstat_routes import telethon_service
    await telethon_service.stop()
    single_process.release()


class OsintFramework:
    def __init__(self):
        self.app = FastAPI(title="Osint Framework", version="1.0.0", lifespan=lifespan)
        self.auth_handler = AuthHandler()
        # Failed logins per client, in memory: the limit resets on restart. It holds because
        # the app runs as one process (utils/single_process.py refuses a second one).
        # The address that failed last is at the end (_login_failed).
        self.failed_logins: dict[str, deque] = {}
        self.setup_routes()
        self.setup_static_files()
        self.setup_auth()
        self.setup_not_found()
        self.app.add_middleware(HTTPCheck, check=self.access_check)
        # Added after access, so it runs before it: before login, setup gating and every route
        self.app.add_middleware(HTTPCheck, check=self.security_check)
        # Outermost: compresses what the others answered (never a stream, utils/compression.py)
        self.app.add_middleware(GzipMiddleware)
        # Does nothing until the debug log is on (Settings can turn it on while the app runs)
        self.app.add_middleware(debug_log.RequestLog)

    def setup_not_found(self):
        """A page the browser asked for that doesn't exist (a mistyped address, a deleted
        investigation or plugin) gets a page with a way back, not raw JSON. Scripts and
        the API (anything not asking for HTML) keep the JSON answer."""
        templates = make_templates()

        @self.app.exception_handler(StarletteHTTPException)
        async def not_found(request: Request, exc: StarletteHTTPException):
            if exc.status_code != 404 or request.method != "GET" \
                    or "text/html" not in request.headers.get("accept", ""):
                return await http_exception_handler(request, exc)
            detail = exc.detail if isinstance(exc.detail, str) and exc.detail != "Not Found" else ""
            return templates.TemplateResponse(request, "not_found.html", {
                "heading": "Page not found" if not detail else "Not found",
                "message": detail or "The address may be mistyped, or what it pointed to was deleted.",
            }, status_code=404)

    def setup_static_files(self):
        self.app.mount("/static", CachedStaticFiles(directory="static"), name="static")

    def _session(self, request: Request) -> Optional[dict]:
        """The login's claims, or None when there is no valid login."""
        token = request.cookies.get("access_token")
        if not token:
            return None
        try:
            return self.auth_handler.decode_payload(token)
        except HTTPException:
            return None

    def _is_authenticated(self, request: Request) -> bool:
        return self._session(request) is not None

    def _set_session_cookie(self, response: Response, request: Request, email: str) -> None:
        response.set_cookie(
            key="access_token",
            value=self.auth_handler.encode_token(email),
            httponly=True,
            secure=self._cookie_secure(request),
            samesite="lax",
            max_age=int(TOKEN_TTL.total_seconds()),
        )

    @staticmethod
    def _safe_next(value: Optional[str]) -> Optional[str]:
        """A page of this app to go back to after logging in (never another site)."""
        # browsers drop tabs and line breaks from an address and read "\" as "/":
        # "/<tab>/evil.example" would leave the app
        if value and value.startswith("/") and not value.startswith("//") and not re.search(r"[\x00-\x20\\]", value):
            return value
        return None

    @staticmethod
    def _wants_json(path: str) -> bool:
        return path.startswith(API_PREFIXES)

    async def security_check(self, request: Request):
        # The login cookie (SameSite=Lax) is sent when another site links here, and
        # many lookups (some paid) are GET requests. Browsers say where a request came
        # from: requests from other sites may only open pages, never call the API or
        # submit anything. Scripts and the job runner send no header and are allowed.
        site = request.headers.get("sec-fetch-site")
        if site in ("cross-site", "same-site") and not request.url.path.startswith("/static/") and (
                request.method not in ("GET", "HEAD") or self._wants_json(request.url.path)):
            return JSONResponse({"detail": "Request from another site blocked"}, status_code=403)
        # "empty" is fetch() and EventSource; a browser names what else it is loading
        # (a script sends no header)
        if request.headers.get("sec-fetch-dest", "empty") != "empty" and self._wants_json(request.url.path) \
                and not LOADABLE_API.fullmatch(request.url.path):
            return JSONResponse({"detail": "This address can't be opened as a page or a picture"}, status_code=403)
        # An older browser without Sec-Fetch-Site still says where a change comes from
        origin = request.headers.get("origin")
        if site is None and origin and request.method not in ("GET", "HEAD") \
                and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Request from another site blocked"}, status_code=403)
        return self._security_headers

    @staticmethod
    def _security_headers(headers) -> None:
        headers.setdefault("X-Content-Type-Options", "nosniff")
        content_type = headers.get("content-type", "")
        if content_type.startswith("text/html"):
            headers.setdefault("X-Frame-Options", "DENY")
            headers.setdefault("Content-Security-Policy", PAGE_CSP)
        elif not content_type.startswith("application/pdf"):
            # Files (icons, media, plugin SVGs) opened directly can't run scripts as this app
            headers.setdefault("Content-Security-Policy", "default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; sandbox")

    async def access_check(self, request: Request):
        """None lets the request through; a response answers it instead (utils/http_check.py)."""
        path = request.url.path

        if path.startswith("/static/"):
            return None

        setup_complete = setup_routes.check_setup_complete()

        if not setup_complete:
            # Until setup is finished only the setup page (and its API) is usable
            if path == "/setup" or path.startswith("/setup/"):
                return self._setup_gate(request)
            if self._wants_json(path):
                return JSONResponse({"detail": "Setup is not complete"}, status_code=503)
            return RedirectResponse(url="/setup")

        session = self._session(request)
        # Already logged in (valid, unexpired token): the login page goes to the dashboard
        if path == "/" and request.method == "GET" and session:
            return RedirectResponse(url=self._safe_next(request.query_params.get("next")) or "/dashboard")

        if path in PUBLIC_PATHS or path in PUBLIC_AFTER_SETUP:
            return None

        if session:
            if self.auth_handler.needs_renewal(session):
                return cookie_hook(lambda response: self._set_session_cookie(response, request, session["sub"]))
            return None

        if self._wants_json(path):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)
        if request.method == "GET" and path != "/":
            # back to this page after logging in
            target = path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(url="/?" + urlencode({"next": target}))
        return RedirectResponse(url="/")

    def _setup_gate(self, request: Request):
        """Setup from this computer, or with the token from the console (setup_link_message).
        The link's token is moved into a cookie, so the wizard's own requests carry it."""
        if setup_routes.is_local_request(request) or \
                setup_routes.valid_setup_token(request.cookies.get(setup_routes.SETUP_TOKEN_COOKIE)):
            return None
        token = request.query_params.get("token")
        if not setup_routes.valid_setup_token(token):
            return setup_routes.setup_locked_response(request, request.url.path != "/setup")

        def set_token(response: Response) -> None:
            response.set_cookie(setup_routes.SETUP_TOKEN_COOKIE, token, httponly=True, samesite="strict",
                                secure=self._cookie_secure(request))

        if request.method == "GET":
            response = RedirectResponse(url=request.url.path)
            set_token(response)
            return response
        return cookie_hook(set_token)

    @staticmethod
    def _login_key(request: Request) -> str:
        """Who a login attempt counts against.

        uvicorn replaces the client address with X-Forwarded-For when the connection
        comes from a trusted proxy, which by default is any local connection (a local
        process, an SSH tunnel). The header is then whatever the caller sent, so unless
        TRUST_PROXY_HEADERS is set, all requests carrying it share one counter.
        """
        if "x-forwarded-for" in request.headers and \
                (get_setting('TRUST_PROXY_HEADERS', 'false') or '').lower() != 'true':
            return "forwarded"
        return request.client.host if request.client else "unknown"

    @staticmethod
    def _cookie_secure(request: Request) -> bool:
        """Cookies are HTTPS-only when COOKIE_SECURE is set or the browser came over HTTPS:
        directly, through a proxy uvicorn trusts (it then sets the scheme from
        X-Forwarded-Proto), or through one trusted with TRUST_PROXY_HEADERS."""
        if (get_setting('COOKIE_SECURE', 'false') or '').lower() == 'true' or request.url.scheme == "https":
            return True
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        return forwarded_proto == "https" and \
            (get_setting('TRUST_PROXY_HEADERS', 'false') or '').lower() == 'true'

    def _login_blocked(self, ip: str) -> bool:
        cutoff = time.monotonic() - LOGIN_WINDOW_SECONDS
        return sum(at >= cutoff for at in self.failed_logins.get(ip, ())) >= LOGIN_MAX_FAILURES

    def _login_failed(self, ip: str) -> None:
        """Count a failed login, and forget the addresses whose last one is over the window.
        When too many are left, the ones that failed longest ago go: refusing new addresses
        instead would let anyone lock the operator out."""
        now = time.monotonic()
        # put back at the end, so the dict stays in the order of the last failures
        attempts = self.failed_logins.pop(ip, None) or deque(maxlen=LOGIN_MAX_FAILURES)
        attempts.append(now)
        self.failed_logins[ip] = attempts
        while True:
            oldest = next(iter(self.failed_logins))
            if len(self.failed_logins) <= LOGIN_TRACKED_MAX and \
                    self.failed_logins[oldest][-1] >= now - LOGIN_WINDOW_SECONDS:
                break
            del self.failed_logins[oldest]

    def setup_auth(self):
        @self.app.post("/login")
        async def login(data: AuthDetails, request: Request, response: Response):
            ip = self._login_key(request)
            if self._login_blocked(ip):
                raise HTTPException(status_code=429, detail='Too many failed attempts, try again later')

            # Read credentials at request time so changes made in setup apply immediately
            root_email = get_setting('ROOT_EMAIL') or ""
            root_password = get_setting('ROOT_PASSWORD')

            email_ok = hmac.compare_digest(data.email.strip().lower(), root_email.strip().lower())
            password_ok = self.auth_handler.verify_password(data.password, root_password)
            if not (email_ok and password_ok):
                self._login_failed(ip)
                logger.warning("Failed login attempt from %s", ip)
                raise HTTPException(status_code=401, detail='Invalid credentials')

            self.failed_logins.pop(ip, None)
            self._set_session_cookie(response, request, root_email)
            return {"success": True}

        @self.app.post("/logout")
        async def logout(request: Request, everywhere: bool = False):
            # everywhere: every token issued so far stops working (other browsers, copies)
            if everywhere and self._is_authenticated(request):
                self.auth_handler.end_all_sessions()
            response = JSONResponse({"success": True})
            response.delete_cookie("access_token")
            return response

    def setup_routes(self) -> None:
        """Register all application routes."""

        routes_config = [
            (setup_routes.router, "Setup"),
            (gitfive_routes.router, "GitFive"),
            (ns_routes.router, "DNS"),
            (proxy_routes.router, "Proxies"),
            (whois_routes.router, "WHOIS"),
            (oi_routes.router, "OSINT"),
            (telegram_routes.auth_router, "Telegram Auth"),
            (telegram_routes.bot_router, "Telegram Bot"),
            (dnsrecon_routes.router, "DNS Reconnaissance"),
            (hlr_routes.router, "HLR"),
            (username_routes.router, "Username"),
            (resources_routes.router, "Resources"),
            (settings_routes.router, "Settings"),
            (cavalier_routes.router, "Cavalier"),
            (oathnet_routes.router, "OathNet"),
            (website_routes.website_router, "Website contacts"),
            (website_routes.payment_router, "Payment links"),
            (email_finder_routes.router, "Email finder"),
            (email_accounts_routes.router, "Email accounts"),
            (phone_accounts_routes.router, "Phone accounts"),
            (lookup_routes.router, "Lookup & jobs"),
            (case_routes.router, "Case views"),
            (updates_routes.router, "Updates"),
            (pages_routes.router, "Pages"),
            (investigation_routes.router, "Investigations"),
            (ghunt_routes.router, "GHunt"),
            (face_search_routes.router, "Face Search"),
            (funstat_routes.user_router, "Funstat Users"),
            (funstat_routes.group_router, "Funstat Groups"),
            (funstat_routes.search_router, "Funstat Search"),
            (funstat_routes.media_router, "Funstat Media"),
            (funstat_routes.bot_router, "Funstat Bot"),
            (share_link_routes.router, "Share links"),
            (web_search_routes.osint_router, "OSINT Search"),
            (plugin_routes.router, "Plugins"),
            (plugin_routes.page_router, "Plugins"),
        ]

        for router, tag in routes_config:
            self.app.include_router(
                router,
                tags=[tag],
            )

        logger.info('Registered %s route groups', len(routes_config))
        plugin_loader.refresh(force=True)


framework = OsintFramework()
app = framework.app
