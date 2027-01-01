"""The engine of Email and Phone accounts: what a check is, how one written as data (email_checks.yaml)
is asked and its answer read, and the sign-in services many sites share (Clerk, Firebase, VTEX...)."""
import asyncio
import contextvars
import hashlib
import html
import json
import logging
import random
import re
import string
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import quote, unquote, urlsplit

from services import akamai_solver, cloudflare_solver
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient, BrowserResponse, RequestError, RequestTimeout
from utils.config import get_setting
from utils.errors import describe

logger = logging.getLogger(__name__)

CHECKS_FILE = Path(__file__).parents[1] / "email_checks.yaml"
HEALTH_FILE = Path("assets/email-check-health.json")

REGISTERED, NOT_REGISTERED, ERROR, SKIPPED = "registered", "not_registered", "error", "skipped"
CHECK_TIMEOUT = 30.0         # a check's whole run (token steps, retries); Check.timeout overrides it
MAX_PARALLEL = 160          # checks asked at once in a search (browser checks are on top of it)
SLOW_AFTER = 32             # seconds a check runs before the page is told; most give up at CHECK_TIMEOUT

# Self-test states
OK, SAYS_YES, MISSES, BLOCKED = "ok", "says_yes", "misses", "blocked"
RETEST_DAYS = 7
START_DELAY = 150            # seconds after the app starts
ROUND_EVERY = 6 * 3600

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@dataclass
class Answer:
    status: str
    reason: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)
    url: Optional[str] = None          # the account's page, when the site says it


@dataclass
class Check:
    id: str
    name: str
    site: str
    category: str
    method: str                        # signup / signin / recovery_options (send-free)
    run: Callable[[str, BrowserClient], Awaitable[Answer]]
    known: list[str] = field(default_factory=list)
    note: str = ""
    direct: bool = False               # never through the proxy pool (a session of the operator's)
    self_test: bool = True             # False: not tested in the background (the operator's own session)
    steps: bool = False                # a token first, then the question: its own client, one address
    spec: Optional[dict[str, Any]] = None   # a data check's entry in email_checks.yaml
    returns: str = ""                  # a code check's fields, in words (docs/email_modules.md)
    needs: str = ""                    # the settings it needs, in words
    timeout: float = CHECK_TIMEOUT     # its whole run; longer for one that tries several sessions
    browser: bool = False              # drives a browser: starts at once, without waiting for a slot
    follow_redirects: bool = True      # False for options flows that must not advance into verification
    elsewhere: int = 0                 # turned down here: asked through this many saved proxies at once
    impersonate: Optional[str] = None  # a non-default browser fingerprint (client: android), for a
                                        # site that passes a mobile browser but blocks the desktop one
    fingerprints: tuple = ()           # a site that blocks each fingerprint after some calls: any of these

    def info(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "site": self.site, "category": self.category,
                "method": self.method, **({"note": self.note} if self.note else {})}


# ---------------------------------------------------------------------------
# Checks as data (services/email_checks.yaml)
# ---------------------------------------------------------------------------

def _path(data: Any, path: str) -> Any:
    """``a.b[0].c`` in a JSON answer; None when it isn't there. ``[*]``: the first item of a
    list where the rest of the path is there; ``[]``: every item's (a list); ``[key=value]``:
    the first item whose ``key`` is ``value`` (on an object: the object itself, or None)."""
    parts = re.findall(r"[^.\[\]]+|\[\d+\]|\[\*\]|\[\]|\[[^\[\]=]+=[^\[\]]*\]", str(path))
    for i, part in enumerate(parts):
        rest = "".join(p if p.startswith("[") else "." + p for p in parts[i + 1:]).lstrip(".")
        if part == "[*]":
            for item in data if isinstance(data, list) else []:
                found = _path(item, rest) if rest else item
                if found is not None:
                    return found
            return None
        if part == "[]":
            found_all: list = []
            for item in data if isinstance(data, list) else []:
                found = _path(item, rest) if rest else item
                if found is not None:
                    found_all.extend(found if isinstance(found, list) else [found])
            return found_all or None
        if "=" in part:
            key, _, want = part[1:-1].partition("=")
            matches = data if isinstance(data, list) else [data]
            for item in matches:
                if isinstance(item, dict) and want in (str(item.get(key)), json.dumps(item.get(key))):
                    found = _path(item, rest) if rest else item
                    if found is not None:
                        return found
            return None
        if part.startswith("["):
            index = int(part[1:-1])
            data = data[index] if isinstance(data, list) and -len(data) <= index < len(data) else None
        else:
            data = data.get(part) if isinstance(data, dict) else None
        if data is None:
            return None
    return data


def _json_equal(value: Any, expected: Any) -> bool:
    """JSON booleans are distinct from numbers, including inside arrays and objects."""
    if isinstance(value, bool) or isinstance(expected, bool):
        return value is expected
    if isinstance(value, list) and isinstance(expected, list):
        return len(value) == len(expected) and all(
            _json_equal(item, wanted) for item, wanted in zip(value, expected, strict=True))
    if isinstance(value, dict) and isinstance(expected, dict):
        return value.keys() == expected.keys() and all(
            _json_equal(value[key], expected[key]) for key in value)
    return value == expected


def _holds(condition: dict[str, Any], response: BrowserResponse, data: Any) -> bool:
    """Every part of one condition set holds for the answer."""
    if "all" in condition and not all(isinstance(c, dict) and _holds(c, response, data) for c in condition["all"]):
        return False
    body = response.text
    if "status" in condition:
        wanted = condition["status"] if isinstance(condition["status"], list) else [condition["status"]]
        if response.status_code not in wanted:
            return False
    if "body" in condition and body.strip() != str(condition["body"]):
        return False
    if "json" in condition:
        if data is None:
            return False        # not a JSON answer (a bot check's page): no JSON condition holds
        value = _path(data, condition["json"])
        if "equals" in condition and not _json_equal(value, condition["equals"]):
            return False
        if "in" in condition and not any(_json_equal(value, wanted) for wanted in condition["in"]):
            return False
        for op, holds in (("gt", lambda a, b: a > b), ("lt", lambda a, b: a < b)):
            if op in condition and not (isinstance(value, (int, float)) and not isinstance(value, bool)
                                        and holds(value, condition[op])):
                return False
        if "exists" in condition and (value is not None) != bool(condition["exists"]):
            return False
        # a field that isn't there is neither empty nor not: an answer without it says nothing
        if "empty" in condition and (value is None or (value in ("", [], {})) != bool(condition["empty"])):
            return False
        if "contains" in condition and str(condition["contains"]) not in str(value if value is not None else ""):
            return False
    elif "contains" in condition and str(condition["contains"]) not in body:
        return False
    return True


def _matches(rule: Any, response: BrowserResponse, data: Any) -> bool:
    if not rule:
        return False
    rules = rule if isinstance(rule, list) else [rule]
    return any(isinstance(r, dict) and _holds(r, response, data) for r in rules)


PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
JSON_PLACEHOLDER_RE = re.compile(r"\{([^{}\s]+)\}")     # {a.b[0].c} in a check's profile URL


def _values(email: str) -> dict[str, str]:
    """What a check's request can use: {email} ({lower}: in lower case), its hashes, a made-up {random} name."""
    low = email.strip().lower()
    return {"email": email, "lower": low, "md5": hashlib.md5(low.encode()).hexdigest(),
            "sha256": hashlib.sha256(low.encode()).hexdigest(),
            "random": "".join(random.choices(string.ascii_lowercase, k=10))}


# Values put into a URL encoded; a token is put in as the page gave it (it can be a whole URL).
# e164 and intl are a phone number's (services/phone_accounts.py), with + and spaces
ENCODED_IN_URL = {"email", "lower", "md5", "sha256", "random", "e164", "intl"}


def _fill(value: Any, values: dict[str, str], in_url: bool = False) -> Any:
    if isinstance(value, str):
        return PLACEHOLDER_RE.sub(lambda m: (quote(values[m.group(1)], safe="@")
                                             if in_url and m.group(1) in ENCODED_IN_URL else values[m.group(1)])
                                  if m.group(1) in values else m.group(0), value)
    if isinstance(value, dict):
        # keys too: a form whose field names the page hands out (XenForo's)
        return {_fill(k, values): _fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    return value


async def _token(name: str, step: dict[str, Any], values: dict[str, str],
                 http: BrowserClient) -> Union[str, dict[str, str]]:
    """One value a site's page hands out (a CSRF token in a cookie or in the page, an API
    key in its script) that the question must carry; with ``patterns``, several from the one page
    (values a page makes anew each time it loads, so they must come from the same load)."""
    # body (or a json: that is an object): the JSON the step sends; json: "a.b", the field the token is in
    path = step.get("json") if isinstance(step.get("json"), str) else None
    body = step.get("body", step.get("json") if path is None else None)
    response = await http.request(step.get("method", "GET"), _fill(step["url"], values, in_url=True),
                                  headers=_fill(step.get("headers"), values), json=_fill(body, values),
                                  data=_fill(step.get("form"), values))
    found: Any = None
    if step.get("patterns"):
        matches = {key: re.search(pattern, response.text) for key, pattern in step["patterns"].items()}
        found = {key: m.group(1) for key, m in matches.items() if m} if all(matches.values()) else None
        if found:
            return found
    elif step.get("cookie"):
        found = http.cookie(step["cookie"])
        found = unquote(found) if found else found     # XSRF-TOKEN cookies are URL-encoded
    elif step.get("pattern"):
        match = re.search(step["pattern"], response.text)
        found = match.group(1) if match else None
        if found and step.get("unescape"):
            # a string in the page's script, written with \x2D-style escapes (Okta's stateToken),
            # or an HTML attribute with &amp; (Keycloak's form action)
            found = html.unescape(re.sub(r"\\x([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), found))
    elif path:
        try:
            found = _path(json.loads(response.content), path)
        except ValueError:
            found = None
    if not found:
        problem = _unexpected(response, name)
        # a bot check or rate limit in place of the page says so, not "the check needs updating"
        if response.status_code >= 400 or str(problem).startswith(("Blocked by a bot check", "Rate limited")):
            raise problem
        raise CheckError("The sign-up page no longer hands out what the check needs: the check needs updating")
    return str(found)


# sign-in methods as people say them (Firebase provider IDs, Clerk strategies); None: not a way in
METHODS = {"password": "password", "emailLink": "email link", "email_link": "email link", "email_code": "email code",
           "phone": "phone", "phone_code": "phone code", "passkey": "passkey", "totp": "authenticator app",
           "backup_code": "backup code", "web3_metamask_signature": "MetaMask", "saml": "SSO (SAML)",
           "enterprise_sso": "SSO", "google.com": "Google", "apple.com": "Apple", "facebook.com": "Facebook",
           "twitter.com": "Twitter", "github.com": "GitHub", "microsoft.com": "Microsoft", "yahoo.com": "Yahoo",
           "playgames.google.com": "Google Play Games", "gc.apple.com": "Game Center", "otp": "one-time code",
           "magic_x_token": "Yandex app (QR)", "magic_x_token_with_pictures": "", "sms_code": "SMS code",
           "magic_link": "email link", "google": "Google", "microsoft": "Microsoft", "saml_sso": "SSO (SAML)",
           "oauth_sso": "", "show-login": "password", "show-login-with-password-only": "password",
           "show-new-regilite": "email only (no password set)"}
# a site's stand-in picture for an account without one (Adobe's /default/, Etsy's default_avatar.png)
STOCK_PICTURE = re.compile(r"default|placeholder|blank|no[-_]?avatar|anonymous", re.I)


def _method(name: Any) -> Optional[str]:
    name = str(name)
    if name.startswith("reset_password"):
        return None
    if name.startswith("oauth_") and name not in METHODS:
        return name[6:].replace("_", " ").title()
    return METHODS.get(name, name)


def _detail(data: Any, path: Any, text: str = "") -> Any:
    """A detail's value: a JSON path, optionally ``|date`` (a Unix time, in seconds or ms, as a date) or
    ``|methods`` (sign-in methods in words); a list of paths: their values joined by spaces (a first
    and a last name); ``re:<pattern>``: the first group of a pattern in the answer's text."""
    if isinstance(path, list):
        parts = [_detail(data, p, text) for p in path]
        if all(str(p).endswith("|methods") for p in path):     # sign-in methods kept in two places
            return list(dict.fromkeys(m for p in parts for m in p or [])) or None
        return " ".join(str(p).strip() for p in parts if isinstance(p, (str, int)) and str(p).strip()) or None
    path, _, how = str(path).partition("|")
    if path.startswith("re:"):
        found = re.search(path[3:], text)
        value: Any = found.group(1) if found else None
        if how == "date" and value and value.isdigit():
            value = int(value)
    else:
        value = _flags(_path(data, path))
    if how == "date" and isinstance(value, (int, float)) and value > 0:
        return time.strftime("%Y-%m-%d", time.gmtime(value / 1000 if value > 1e11 else value))
    if how == "date" and isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}", value):
        return value[:10]       # 2005-11-07T18:21:30+00:00
    if how == "methods" and value is not None:
        said = [_method(v) for v in (value if isinstance(value, list) else [value])]
        return list(dict.fromkeys(m for m in said if m)) or None
    return value


def _profile(template: Any, values: dict[str, str], data: Any) -> Optional[str]:
    """The account's page: ``profile`` with {email} and the like, and {a.b} from the JSON answer;
    None when a part of it isn't there."""
    if not isinstance(template, str):
        return None
    url = _fill(template, values, in_url=True)
    parts = {m: _path(data, m) for m in JSON_PLACEHOLDER_RE.findall(url)}
    if any(not isinstance(v, (str, int)) or str(v) == "" for v in parts.values()):
        return None
    return JSON_PLACEHOLDER_RE.sub(lambda m: str(parts[m.group(1)]), url)


def _flags(value: Any) -> Any:
    """{"google": true, "apple": false, "password": true} -> ["google", "password"]: the ones on."""
    if isinstance(value, dict) and value and all(isinstance(v, bool) for v in value.values()):
        return [k for k, v in value.items() if v]
    return value


# Sign-in services many sites share: an entry names the service and the site's own key, and the
# question, its rules and what a found account says are filled in here.
FIREBASE_URL = "https://identitytoolkit.googleapis.com/v1/accounts:createAuthUri"
# a fixed SRP "A" (any valid one: Cognito answers whether the user exists before checking it)
COGNITO_SRP_A = (
    "4198bdb75c8ca6b4d009614a79c9354d8040c02c1f39aa2ac1574b0574563f2b5d53596f2c8c531f930d16c0ffeb23f7"
    "793872eab92397ded7ae9d4f5b245acb64496c7d5593547d6792c32d4ad3f3b71ad058742979644ab4bd8a86c9833f98"
    "0dd0a30f36854b8f910626e3da8871d0a693e0550a4978d3de9a9b62a526b9bc4d9d16f662bbf7a708492a0cc8fdad67"
    "75251045385825070f2cda30ac73784402e48e591dd1af129b32c408aa3c26e5c5478437187daa57876fc2ab17b0ed70"
    "9b3eff4479ae0cec7065ff68004ae027ebb2230d4d582a116ec71ea7b82461e292a2de2d47fe88e0dbacbea45f9d4aa7"
    "ef436fd890e16d0f228945863de34b83")


def _firebase(spec: dict[str, Any], fb: dict[str, Any]) -> dict[str, Any]:
    """``firebase: {key, page}``: Firebase Auth's ``createAuthUri`` with the site's web key, as its
    sign-in page asks (from ``page``; ``headers`` to send others, false for none)."""
    page = str(fb["page"])
    parts = urlsplit(page)
    headers = fb["headers"] if "headers" in fb else {"Origin": f"{parts.scheme}://{parts.netloc}", "Referer": page}
    request = {"method": "POST", "url": FIREBASE_URL, "query": {"key": fb["key"]},
               "json": {"identifier": "{email}", "continueUri": page}, **({"headers": headers} if headers else {})}
    return {"request": request, "registered": {"json": "registered", "equals": True},
            "not_registered": {"json": "registered", "equals": False},
            "details": {"Signs in with": "signinMethods|methods"}}


def _clerk(spec: dict[str, Any], clerk: Any) -> dict[str, Any]:
    """``clerk: <frontend API host>`` (or ``{host, origin}``): Clerk's sign-in first step, which says
    whether the identifier is a user and how that user signs in (a phone, masked, when they have one)."""
    host, origin = (clerk, None) if isinstance(clerk, str) else (clerk["host"], clerk.get("origin"))
    origin = origin or f"https://{spec['site']}"
    headers = {"Origin": origin, "Referer": origin + "/"}
    request = {"method": "POST", "url": f"https://{host}/v1/client/sign_ins?_clerk_js_version=5",
               "form": {"identifier": "{email}"}, "headers": headers}
    # the client first, as Clerk's script does: a sign-in without one counts against a small budget
    # per IP shared by every Clerk site (20, then 429 for 10 minutes); with it all 43 answered, in parallel
    before = [{"url": f"https://{host}/v1/client?_clerk_js_version=5", "headers": headers}]
    # needs_identifier is no user: the address's domain signs in through its company's SSO there
    # (SalesApe answers it for any made-up address at salesape.ai)
    signed_in = ["needs_first_factor", "needs_second_factor", "needs_new_password", "complete"]
    sso = (f"The address's domain signs in to {spec.get('name') or 'this site'} through its company's own "
           "login (SSO), so it doesn't say whether this address has an account")
    return {"request": request, "before": before, "registered": {"json": "response.status", "in": signed_in},
            "not_registered": {"json": "errors[0].code", "equals": "form_identifier_not_found"},
            "unclear": [{"json": "response.status", "equals": "needs_identifier", "say": sso}],
            "details": {"Name": ["response.user_data.first_name", "response.user_data.last_name"],
                        "Picture": "response.user_data[has_image=true].image_url",
                        "Signs in with": "response.supported_first_factors[].strategy|methods",
                        "Two-factor": "response.supported_second_factors[].strategy|methods",
                        "Phone (masked)": "response.supported_first_factors[strategy=phone_code].safe_identifier"}}


def _cognito(spec: dict[str, Any], cognito: dict[str, Any]) -> dict[str, Any]:
    """``cognito: {region, client}``: an AWS Cognito user pool's SRP sign-in first step, which names a
    missing user before any password is asked."""
    request = {"method": "POST", "url": f"https://cognito-idp.{cognito['region']}.amazonaws.com/",
               "headers": {"Content-Type": "application/x-amz-json-1.1",
                           "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth"},
               "json": {"AuthFlow": "USER_SRP_AUTH", "ClientId": str(cognito["client"]),
                        "AuthParameters": {"USERNAME": "{email}", "SRP_A": COGNITO_SRP_A}}}
    return {"request": request,
            "registered": [{"json": "ChallengeName", "equals": "PASSWORD_VERIFIER"},
                           {"json": "__type", "contains": "UserNotConfirmed"},
                           {"json": "__type", "contains": "PasswordResetRequired"},
                           {"json": "__type", "contains": "NotAuthorized"}],
            "not_registered": {"json": "__type", "contains": "UserNotFoundException"}}


def _vtex(spec: dict[str, Any], host: str) -> dict[str, Any]:
    """``vtex: <store host>``: a VTEX store's checkout, which asks for the address first and fills in a
    customer's profile from it, masked: the address has bought there (or made an account), not only
    signed up. The profile ID is VTEX's own, the same in every store."""
    request = {"url": f"https://{host}/api/checkout/pub/profiles", "query": {"email": "{email}"},
               "headers": {"Accept": "application/json", "Referer": f"https://{host}/checkout/"}}
    return {"request": request, "method": "signin",
            "registered": {"status": 200, "json": "userProfileId", "exists": True},
            "not_registered": {"status": 200, "all": [{"json": "userProfileId", "exists": False},
                                                      {"json": "availableAddresses", "empty": True},
                                                      {"json": "isComplete", "equals": False}]},
            "details": {"Profile ID": "userProfileId",
                        "Name (masked)": ["userProfile.firstName", "userProfile.lastName"],
                        "Document (masked)": ["userProfile.documentType", "userProfile.document"],
                        "Phone (masked)": "userProfile.phone", "Company": "userProfile.corporateName",
                        "Saved cards": "availableAccounts[].paymentSystemName",
                        "Card numbers (masked)": "availableAccounts[].cardNumber",
                        "Address states": "availableAddresses[].state",
                        "Address cities (masked)": "availableAddresses[].city"}}


def _okta(spec: dict[str, Any], okta: dict[str, Any]) -> dict[str, Any]:
    """``okta: {start, host}``: an Okta Identity Engine sign-in's first step (identify, no password).
    Okta asks every address for its password, but names the account (``user``) only when there is
    one. ``start`` is the site's sign-in link, which lands on the Okta page holding the stateToken."""
    host = f"https://{okta['host']}"
    headers = {"Accept": "application/json; okta-version=1.0.0", "Content-Type": "application/json",
               "Origin": host, "Referer": f"{host}/"}
    return {"tokens": {"state": {"url": okta["start"], "pattern": '"stateToken":"([^"]+)"', "unescape": True},
                       "handle": {"url": f"{host}/idp/idx/introspect", "method": "POST", "headers": headers,
                                  "body": {"stateToken": "{state}"}, "json": "stateHandle"}},
            "request": {"method": "POST", "url": f"{host}/idp/idx/identify", "headers": headers,
                        "json": {"identifier": "{email}", "stateHandle": "{handle}"}},
            "registered": {"status": 200, "json": "user.value.identifier", "exists": True},
            "not_registered": {"status": 200, "all": [{"json": "remediation.value[0].name", "exists": True},
                                                      {"json": "user.value.identifier", "exists": False}]},
            "reason": "messages.value[0].message"}


def _keycloak(spec: dict[str, Any], realm: Any) -> dict[str, Any]:
    """``keycloak: https://<host>/realms/<realm>`` (or ``{realm, client, redirect}``): a Keycloak realm's
    registration form, opened through the realm's own ``account`` client unless the site's is given. It
    checks every field at once and lists the errors together, "Email already exists" among them; the
    two passwords sent never match, so it can't make an account."""
    realm = {"realm": realm} if isinstance(realm, str) else dict(realm)
    base = realm["realm"].rstrip("/")
    client = realm.get("client", "account")
    redirect = quote(realm.get("redirect", f"{base}/account/"), safe="")
    page = (f"{base}/protocol/openid-connect/registrations?client_id={client}&response_type=code"
            f"&scope=openid&ui_locales=en&redirect_uri={redirect}")
    return {"method": "signup",
            "tokens": {"action": {"url": page, "headers": {"Accept-Language": "en"},
                                  "pattern": r'action="([^"]*login-actions/registration[^"]*)"', "unescape": True}},
            "request": {"method": "POST", "url": "{action}", "headers": {"Accept-Language": "en", "Referer": page},
                        "form": {"firstName": "", "lastName": "", "email": "{email}", "username": "",
                                 "password": "a", "password-confirm": "b"}},
            "registered": {"contains": "Email already exists"},
            "not_registered": {"contains": "Password confirmation doesn"},
            "cannot_create": "the two passwords never match, so Keycloak turns the form down every time"}


# XenForo turns down a registration sent sooner than this after its form was loaded (its registration timer)
XENFORO_WAIT = 11.0


def _ips(spec: dict[str, Any], forum: str) -> dict[str, Any]:
    """``ips: <forum URL>``: an Invision Community forum's registration form, sent with no username. It
    checks every field at once and marks each wrong one, the email's row when the address is taken (in
    any language, a CAPTCHA on the form or not); without a username it can't make an account."""
    page = forum.rstrip("/") + "/register/"
    return {"method": "signup",
            "tokens": {"csrf": {"url": page, "pattern": r'name="csrfKey" value="([0-9a-f]+)"'}},
            "request": {"method": "POST", "url": page, "headers": {"Referer": page},
                        "form": {"form_submitted": "1", "csrfKey": "{csrf}", "username": "", "email_address": "{email}",
                                 "password": "a", "password_confirm": "b"}},
            "registered": {"contains": "ipsFieldRow_error ' id=\"form_email_address\""},
            "not_registered": {"contains": "ipsFieldRow_error ' id=\"form_username\""},
            "cannot_create": "no username, which Invision always asks for, so the form is turned down every time"}


def _xenforo(spec: dict[str, Any], forum: str) -> dict[str, Any]:
    """``xenforo: <forum URL>``: a XenForo forum's registration form, sent with no username after its timer.
    Its JSON answer lists each field's error by name, ``email`` when the address is taken; without a
    username it can't make an account. XenForo checks a CAPTCHA before anything else, so only forums
    without one on registration can tell. The form's field names change with each load: read together."""
    forum = forum.rstrip("/")
    page = forum + "/register/"
    field = lambda marks: r'<input(?=[^>]*' + marks + r')[^>]*name="([0-9a-f]{40})"'  # noqa: E731
    return {"method": "signup",
            "tokens": {"form": {"url": page, "patterns": {
                "xf_token": r'name="_xfToken" value="([^"]+)"', "reg_key": r'name="reg_key" value="([^"]+)"',
                "user_field": field("validate-username"), "email_field": field('type="email"'),
                "password_field": field('type="password"')}}},
            "wait": XENFORO_WAIT, "timeout": CHECK_TIMEOUT + XENFORO_WAIT,
            "request": {"method": "POST", "url": forum + "/register/register",
                        "headers": {"X-Requested-With": "XMLHttpRequest", "Referer": page},
                        "form": {"_xfToken": "{xf_token}", "reg_key": "{reg_key}", "username": "", "email": "",
                                 "{user_field}": "", "{email_field}": "{email}", "{password_field}": "a",
                                 "accept": "1", "_xfResponseType": "json", "_xfWithData": "1"}},
            "registered": {"json": "errors.email", "exists": True},
            "not_registered": {"json": "errors.username", "exists": True},
            "reason": "errors[0]",
            "cannot_create": "no username, which XenForo always asks for, so the form is turned down every time"}


PROVIDERS = {"firebase": _firebase, "clerk": _clerk, "cognito": _cognito, "vtex": _vtex, "okta": _okta,
             "keycloak": _keycloak, "ips": _ips, "xenforo": _xenforo}


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


def expand(spec: dict[str, Any]) -> dict[str, Any]:
    """A check written with a provider's shorthand as a full one; the entry's own ``details`` add to
    the provider's, and its own registered / not_registered / unclear take the provider's place (a
    site that answers its own way: Spur's Clerk turns every stranger away as not allowed)."""
    for name, build in PROVIDERS.items():
        if name in spec:
            filled = build(spec, spec[name])
            extra = spec.get("details") or {}
            own = {k: spec[k] for k in ("registered", "not_registered", "unclear") if k in spec}
            spec = {**{k: v for k, v in spec.items() if k != name}, **filled, **own}
            spec.setdefault("method", "signin")
            if filled.get("details") or extra:
                spec["details"] = {**(filled.get("details") or {}), **extra}
            spec["provider"] = name
            break
    return spec


# A shared sign-in service that rate-limits this IP (Clerk: one budget for all its sites): until when,
# so its other checks say so at once instead of each asking and failing
_locked_until: dict[str, float] = {}
LOCK_MAX = 15 * 60
SHARED_LIMIT = {"clerk"}       # Firebase and Cognito limit each project or pool on its own


def _lock(provider: str, response: BrowserResponse) -> None:
    try:
        wait = min(float(response.headers.get("retry-after") or 600), LOCK_MAX)
    except ValueError:
        wait = 600
    _locked_until[provider] = time.time() + wait
    _wait_out(provider)


def _wait_out(provider: Optional[str]) -> None:
    left = _locked_until.get(provider or "", 0) - time.time()
    if left > 0:
        raise CheckError(f"{provider.title()} is rate-limiting this connection (all its sites at once): "
                         f"try again in {max(1, round(left / 60))} min")


def own_domains(spec: dict[str, Any]) -> list[str]:
    """The domains a check is limited to (``domains:``), a site that only knows its own addresses."""
    return sorted({str(d).lower().lstrip("@") for d in spec.get("domains") or []})


# client: android - make this check's requests with a mobile Chrome fingerprint instead of the
# default desktop one, for a site (some Cloudflare-fronted) that lets a phone browser through but
# turns the desktop one down. The runner gives such a check its own client with this fingerprint.
_FINGERPRINTS = {"android": "chrome_android", "safari": "safari", "safari_ios": "safari_ios", "firefox": "firefox"}


def data_check(spec: dict[str, Any], values_of: Callable[[str], dict[str, str]] = _values) -> Check:
    """A check from its YAML entry; ``values_of``: what its request can use for the value asked
    (an address's here, a phone number's in services/phone_accounts.py)."""
    spec = expand(spec)
    request = spec["request"]
    tokens = spec.get("tokens") or {}
    before = spec.get("before") or []
    provider = spec.get("provider") if spec.get("provider") in SHARED_LIMIT else None
    # akamai: <page_url> (or {page_url}): send the request through an Akamai session the
    # solver warms on that page, instead of the proxy-pool client (utils.browser_client).
    akamai = spec.get("akamai")
    akamai_page = (akamai.get("page_url") if isinstance(akamai, dict) else akamai) if akamai else None
    # cloudflare: <page_url> (or {page_url}): solve Cloudflare's challenge on that page and send
    # the request with the clearance, instead of the proxy-pool client (utils.browser_client).
    cloudflare = spec.get("cloudflare")
    cf_page = (cloudflare.get("page_url") if isinstance(cloudflare, dict) else cloudflare) if cloudflare else None
    gated = akamai_page or cf_page

    async def question(values: dict[str, str], http: BrowserClient) -> tuple[Any, Any]:
        url = _fill(request["url"], values, in_url=True)
        query = _fill(request.get("query"), values)
        if query:
            url += ("&" if "?" in url else "?") + "&".join(f"{quote(str(k))}={quote(str(v), safe='@')}"
                                                         for k, v in query.items())
        if akamai_page:
            try:
                response = await akamai_solver.fetch(
                    _fill(akamai_page, values, in_url=True), request.get("method", "GET"), url,
                    headers=_fill(request.get("headers"), values), json_body=_fill(request.get("json"), values),
                    form_body=_fill(request.get("form"), values))
            except akamai_solver.SolverError as e:
                raise CheckError(str(e)) from e
        elif cf_page:
            try:
                response = await cloudflare_solver.fetch(
                    _fill(cf_page, values, in_url=True), request.get("method", "GET"), url,
                    headers=_fill(request.get("headers"), values), json_body=_fill(request.get("json"), values),
                    form_body=_fill(request.get("form"), values))
            except cloudflare_solver.SolverError as e:
                raise CheckError(str(e)) from e
        else:
            response = await http.request(request.get("method", "GET"), url, json=_fill(request.get("json"), values),
                                          data=_fill(request.get("form"), values),
                                          headers=_fill(request.get("headers"), values))
        if provider and response.status_code == 429:
            _lock(provider, response)
        try:
            data = json.loads(response.content) if response.content.strip()[:1] in (b"{", b"[") else None
        except ValueError:
            data = None
        return response, data

    async def run(email: str, http: BrowserClient) -> Answer:
        values = values_of(email)
        if akamai_page and not akamai_solver.configured():
            return Answer(SKIPPED, "The Akamai solver isn't set up (set AKAMAI_SOLVER_BIN and AKAMAI_RUNTIME)")
        if cf_page and not cloudflare_solver.configured():
            return Answer(SKIPPED, "The Cloudflare solver isn't set up (set CLOUDFLARE_SOLVER_BIN)")
        _wait_out(provider)
        for step in before if not gated else []:
            # what the site's own script asks first, so its cookies go with the question
            await http.request(step.get("method", "GET"), _fill(step["url"], values, in_url=True),
                               headers=_fill(step.get("headers"), values))
        for name, step in (tokens.items() if not gated else []):
            found = await _token(spec["name"], step, values, http)
            if isinstance(found, dict):
                values.update(found)
            else:
                values[name] = found
        if spec.get("wait"):
            # a form that turns down an answer sent sooner than a person could fill it in (XenForo's)
            await _pause(float(spec["wait"]))
        response, data = await question(values, http)
        if _matches(spec.get("registered"), response, data) and spec.get("control") == "same_domain":
            # a site that turns a whole domain down answers "taken" for every address there:
            # a made-up address at the same domain must come back free
            domain = email.rsplit("@", 1)[-1]
            stranger = made_up_address().split("@")[0] + "@" + domain
            other, other_data = await question({**values, **_values(stranger)}, http)
            if _matches(spec.get("registered"), other, other_data):
                raise CheckError(f"{spec['name']} turns down every address at {domain}, so it can't tell")
            if not _matches(spec.get("not_registered"), other, other_data):
                raise _unexpected(other, spec["name"])
        if _matches(spec.get("registered"), response, data):
            text = response.content.decode("utf-8", "replace") if any(
                "re:" in str(p) for p in (spec.get("details") or {}).values()) else ""
            details = {label: _detail(data, path, text) for label, path in (spec.get("details") or {}).items()}
            if isinstance(details.get("Picture"), str) and STOCK_PICTURE.search(details["Picture"]):
                details["Picture"] = None
            answer = Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                            url=_profile(spec.get("profile"), values, data))
            if spec.get("enrich"):
                await _enrich(spec, email, http, answer)
            return answer
        if _matches(spec.get("not_registered"), response, data):
            return Answer(NOT_REGISTERED)
        # answers that mean the site can't tell, with why (a company's own sign-in, ...)
        for rule in spec.get("unclear") or []:
            if isinstance(rule, dict) and _holds(rule, response, data):
                raise CheckError(str(rule.get("say") or "The site doesn't say"))
        # neither: the site's own words when it says why ("this address has delivery issues")
        said = _path(data, spec["reason"]) if spec.get("reason") else None
        if isinstance(said, str) and said.strip():
            raise CheckError(f"{spec['name']} says: " + re.sub(r"<[^<>]+>", "", said).strip()[:200])
        if spec.get("blocked") and response.status_code == 403 and b"you have been blocked" in response.content:
            return Answer(SKIPPED, spec["blocked"])
        raise _unexpected(response, spec["name"])

    domains = own_domains(spec)
    if domains:
        asked = run

        async def run(email: str, http: BrowserClient) -> Answer:
            if email.rsplit("@", 1)[-1].lower() not in domains:
                return Answer(SKIPPED, "Only for addresses at " + ", ".join(domains))
            return await asked(email, http)

    return Check(spec["id"], spec["name"], spec["site"], spec.get("category", "other"), spec.get("method", "signup"),
                 run, known=list(spec.get("known") or []), note=spec.get("note", ""), steps=bool(tokens or before),
                 direct=bool(spec.get("direct")), self_test=bool(spec.get("self_test", True)), spec=spec,
                 timeout=float(spec.get("timeout") or CHECK_TIMEOUT), elsewhere=int(spec.get("elsewhere") or 0),
                 impersonate=_FINGERPRINTS.get(str(spec.get("client") or "").lower()) or None,
                 fingerprints=tuple(spec.get("clients") or ()))


# ---------------------------------------------------------------------------
# Checks that need code
# ---------------------------------------------------------------------------

async def _enrich(spec: dict[str, Any], email: str, http: BrowserClient, answer: Answer) -> None:
    """The account's profile, asked once the site said the address is registered (a check's
    ``enrich:``). Without it the answer stands: the profile is extra, the "registered" is not."""
    from .profiles import ENRICHERS      # (here: it is made of this module's parts)
    try:
        details, url = await ENRICHERS[spec["enrich"]](email, http)
    except (CheckError, RequestError, RequestTimeout, KeyError, ValueError, TypeError, AttributeError) as e:
        logger.info("Email check %s: no profile (%s)", spec["id"], describe(e))
        return
    answer.details.update({k: v for k, v in details.items() if v not in (None, "", [], {}, 0)})
    answer.url = answer.url or url


SELF_TESTING = contextvars.ContextVar("email_accounts_self_testing", default=False)

_contact_sync_locks: dict[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = {}


def _contact_sync_lock(service: str) -> asyncio.Lock:
    """Email and phone syncs share accounts: keep each provider's upload and matching together."""
    for loop in list(_contact_sync_locks):
        if loop.is_closed():
            del _contact_sync_locks[loop]
    locks = _contact_sync_locks.setdefault(asyncio.get_running_loop(), {})
    return locks.setdefault(service, asyncio.Lock())


def _as_date(value: Any) -> Optional[str]:
    """A Unix time (seconds or ms) or an ISO-ish string as YYYY-MM-DD, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value > 0:
        return time.strftime("%Y-%m-%d", time.gmtime(value / 1000 if value > 1e11 else value))
    if isinstance(value, str):
        match = re.match(r"(\d{4}-\d{2}-\d{2})", value.strip())
        return match.group(1) if match else None
    return None


def _bearer(value: Optional[str]) -> str:
    """A token as pasted: with or without "Bearer ", with spaces or quotes around it."""
    token = re.sub(r"^bearer\s+", "", str(value or "").strip().strip("\"'"), flags=re.I).strip()
    # DevTools shortens a long header value with "…": that copy is not the token
    if not token.isascii():
        raise CheckError("The token in Settings was copied cut short (it has \"…\" in it): "
                         "copy the whole value again, e.g. with Copy as cURL")
    return token


def setting_on(key: str) -> bool:
    """A settings checkbox read as a boolean (true/1/yes/on)."""
    return str(get_setting(key) or "").strip().lower() in ("1", "true", "yes", "on")


def made_up_address() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=10)) + "".join(random.choices(string.digits, k=4)) + \
        "@gmail.com"


def valid_email(value: str) -> Optional[str]:
    value = (value or "").strip()
    return value if EMAIL_RE.match(value) and len(value) <= 254 else None
