"""Email accounts: the sites an email address is registered on, like holehe or blackbird.

Each site is asked the way its own sign-up page ("is this email taken?") or sign-in page
("does this account exist?") asks. Samsung reads only recovery options, stopping before
account verification or sending a reset; nothing reaches the address's owner.
Most checks are data (services/email_checks.yaml);
the few that need code are below (Gravatar, Link, Microsoft, Google).

Every answer is one of: registered, not_registered, error (the site couldn't tell, and
why: a bot check, a rate limit, an answer the check doesn't know), skipped (Google
without the operator's permission). An error is never taken for "not registered".

Self-test (as username search's sites, services/site_health.py): each check is asked an
address known to be registered there (``known``, generic throwaway addresses) and a
made-up one. A check that says a made-up address is registered is left out of searches
until it passes again; the others only show their state. Results in
assets/email-check-health.json; tested again after RETEST_DAYS in the app's background
(SITE_SELF_TEST=false turns it off) or with the page's button.

Many checks were found through user-scanner (https://github.com/kaifcodec/user-scanner, MIT
License, copyright Kaif) and holehe (https://github.com/megadose/holehe), each tried live and
written again in this format; the ones there that reset a password, send a reminder, try a
login or send a sign-up form that could succeed are not used.

Run from the command line: python -m services.email_accounts check EMAIL [CHECK-ID...]
                           python -m services.email_accounts selftest [CHECK-ID...]
                           python -m services.email_accounts record CHECK-ID... (answers for the tests)
                           python -m services.email_accounts docs (writes docs/email_modules.md)
"""
import asyncio
import base64
import contextvars
import hashlib
import html
import json
import logging
import random
import re
import string
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import quote, unquote, urlencode, urlsplit

import pyaes      # Telethon's own dependency, so always installed
import yaml
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from services import (akamai_solver, cloudflare_solver, email_breaches,
                      mailbox_service, samsung_solver)
from services.mailbox_service import CheckError, _unexpected
from utils.blowfish import Blowfish
from utils.browser_client import BrowserClient, BrowserResponse, RequestError, RequestTimeout
from utils.config import get_setting
from utils.errors import describe

logger = logging.getLogger(__name__)

CHECKS_FILE = Path(__file__).with_name("email_checks.yaml")
HEALTH_FILE = Path("assets/email-check-health.json")

REGISTERED, NOT_REGISTERED, ERROR, SKIPPED = "registered", "not_registered", "error", "skipped"
CHECK_TIMEOUT = 30.0         # a check's whole run (token steps, retries); Check.timeout overrides it
MAX_PARALLEL = 96           # checks asked at once in a search: ~1,200 sites in about 30 s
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
    follow_redirects: bool = True      # False for options flows that must not advance into verification
    proxy_setting: str = ""           # optional fixed proxy for a region-blocked public check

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
    request = {"method": "POST", "url": f"https://{host}/v1/client/sign_ins?_clerk_js_version=5.0.0",
               "form": {"identifier": "{email}"}, "headers": headers}
    # the client first, as Clerk's script does: a sign-in without one counts against a small budget
    # per IP shared by every Clerk site (20, then 429 for 10 minutes); with it all 43 answered, in parallel
    before = [{"url": f"https://{host}/v1/client?_clerk_js_version=5.0.0", "headers": headers}]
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
            raise CheckError(f"{spec['name']} says: " + re.sub(r"<[^>]+>", "", said).strip()[:200])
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
                 timeout=float(spec.get("timeout") or CHECK_TIMEOUT))


# ---------------------------------------------------------------------------
# Checks that need code
# ---------------------------------------------------------------------------

async def _enrich(spec: dict[str, Any], email: str, http: BrowserClient, answer: Answer) -> None:
    """The account's profile, asked once the site said the address is registered (a check's
    ``enrich:``). Without it the answer stands: the profile is extra, the "registered" is not."""
    try:
        details, url = await ENRICHERS[spec["enrich"]](email, http)
    except (CheckError, RequestError, RequestTimeout, KeyError, ValueError, TypeError, AttributeError) as e:
        logger.info("Email check %s: no profile (%s)", spec["id"], describe(e))
        return
    answer.details.update({k: v for k, v in details.items() if v not in (None, "", [], {}, 0)})
    answer.url = answer.url or url


# Flickr's own API, with the key its pages use (it changes: read again when Flickr refuses it).
# findByEmail only finds accounts whose owner lets people find them by address, so it adds the
# profile to the Cognito check's answer and never decides it.
FLICKR_API = "https://api.flickr.com/services/rest?format=json&nojsoncallback=1"
FLICKR_KEY_PAGE = "https://www.flickr.com/photos/flickr/"
FLICKR_KEY_AGE = 3600
_flickr_key: dict[str, Any] = {"key": None, "at": 0.0}
FLICKR_LINKS = (("Website", "website"), ("Facebook", "facebook"), ("X (Twitter)", "twitter"),
                ("Instagram", "instagram"), ("Pinterest", "pinterest"), ("Tumblr", "tumblr"))


async def _flickr(http: BrowserClient, method: str, **params: str) -> dict:
    for attempt in range(2):
        key = _flickr_key["key"] if time.monotonic() - _flickr_key["at"] < FLICKR_KEY_AGE else None
        if not key:
            page = await http.get(FLICKR_KEY_PAGE)
            match = re.search(r"site_key[\"']?\s*[:=]\s*[\"']([0-9a-f]{32})", page.text)
            if not match:
                raise CheckError("Flickr's page has no API key")
            key = match.group(1)
            _flickr_key.update(key=key, at=time.monotonic())
        query = "".join(f"&{k}={quote(v, safe='@')}" for k, v in {"method": method, "api_key": key, **params}.items())
        response = await http.get(FLICKR_API + query)
        try:
            data = json.loads(response.content)
        except ValueError:
            raise _unexpected(response, "Flickr") from None
        if data.get("code") == 100 and not attempt:      # "Invalid API Key": a new one from the page
            _flickr_key["key"] = None
            continue
        return data
    raise CheckError("Flickr refused its own key")


def _flickr_text(value: Any) -> str:
    text = value.get("_content") if isinstance(value, dict) else value
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()


async def flickr_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    """The Flickr account found by its address: username, name, places, links and photos."""
    found = await _flickr(http, "flickr.people.findByEmail", find_email=email.strip())
    nsid = str((found.get("user") or {}).get("nsid") or "")
    if not nsid:
        return {}, None
    info, profile = await asyncio.gather(_flickr(http, "flickr.people.getInfo", user_id=nsid),
                                         _flickr(http, "flickr.profile.getProfile", user_id=nsid))
    person, p = info.get("person") or {}, profile.get("profile") or {}
    photos = person.get("photos") or {}
    server = str(person.get("iconserver") or "0")
    place = ", ".join(x for x in (_flickr_text(p.get("city")), _flickr_text(p.get("country"))) if x)
    details: dict[str, Any] = {
        "Username": _flickr_text(person.get("username")) or _flickr_text((found.get("user") or {}).get("username")),
        "Name": _flickr_text(person.get("realname")) or " ".join(
            x for x in (_flickr_text(p.get("first_name")), _flickr_text(p.get("last_name"))) if x),
        "Picture": f"https://farm{person.get('iconfarm')}.staticflickr.com/{server}/buddyicons/{nsid}.jpg"
                   if server != "0" else None,
        "Flickr ID": nsid, "Location": _flickr_text(person.get("location")) or place,
        "Hometown": _flickr_text(p.get("hometown")), "Occupation": _flickr_text(p.get("occupation")),
        "About": (_flickr_text(p.get("profile_description") or person.get("description")))[:300],
        "Joined": _as_date(int(p["join_date"])) if str(p.get("join_date") or "").isdigit() else None,
        "Photos": _flickr_text(photos.get("count")),
        "First upload": _as_date(int(_flickr_text(photos.get("firstdate")) or 0)),
        "Pro": "yes" if person.get("ispro") else None,
        **{label: _flickr_text(p.get(key)) for label, key in FLICKR_LINKS},
    }
    if details["Photos"] == "0":
        details["Photos"] = None
    url = _flickr_text(person.get("profileurl")) or f"https://www.flickr.com/people/{nsid}/"
    return details, url


# With the operator's Dropbox session (DROPBOX_COOKIES), the name behind a registered address.
# Dropbox names no address before something is shared with it: its share box only names the
# session's own contacts, and a contact added by hand isn't linked to its account. So the address
# is added quietly (``quiet``: no email) to an empty folder of the session's, the member list says
# whose account it is, and it is removed again at once. Tried on 2026-12-12 with an account of the
# operator's: no email, no notification, nothing in its Shared page. The account's id is kept
# (DROPBOX_CACHE), so an address is shared with once; users/get_account reads it after that.
DROPBOX_API = "https://www.dropbox.com/2/"
DROPBOX_FOLDER = "/Shared files"
DROPBOX_CACHE = Path("assets/dropbox-accounts.json")        # address hash -> account id
# Dropbox ends a session that is used from another browser or system than the one it was made in
# (a Mac or Chrome User-Agent on a Linux Firefox session: signed out at the first request), so every
# request carries the operator's own User-Agent (DROPBOX_USER_AGENT) and that browser's fingerprint
DROPBOX_BUDGET = 12.0               # seconds; the check's "registered" must not time out waiting for it
_dropbox_folder: dict[str, Any] = {}                        # uid -> (folder id, shared folder id)
_dropbox_removals: set[asyncio.Task] = set()
SELF_TESTING = contextvars.ContextVar("email_accounts_self_testing", default=False)


def dropbox_session() -> Optional[dict[str, Any]]:
    """DROPBOX_COOKIES as request headers: a browser extension's cookie export (JSON) or a Cookie
    header as copied. The account's id (X-Dropbox-Uid) is in its ``jar`` cookie."""
    raw = (get_setting("DROPBOX_COOKIES") or "").strip()
    try:
        items = json.loads(raw) if raw.startswith("[") else None
    except ValueError:
        items = None
    if isinstance(items, list):
        cookies = {str(c["name"]): str(c["value"]) for c in items
                   if isinstance(c, dict) and c.get("name") and c.get("value")}
    else:
        pairs = (part.strip().partition("=") for part in re.sub(r"^cookie:\s*", "", raw, flags=re.I).split(";"))
        cookies = {name: value for name, _, value in pairs if name and value}
    uid = None
    for name in ("jar", "bjar"):
        try:
            value = unquote(cookies.get(name, ""))
            uid = json.loads(base64.b64decode(value + "=" * (-len(value) % 4)))[0]["uid"]
            break
        except (ValueError, IndexError, KeyError, TypeError):
            continue
    csrf = cookies.get("t") or cookies.get("__Host-js_csrf")
    if not (uid and csrf):
        return None
    agent = re.sub(r"^user-agent:\s*", "", (get_setting("DROPBOX_USER_AGENT") or "").strip(), flags=re.I).strip("\"'")
    if not agent.startswith("Mozilla/"):
        raise CheckError("Add your browser's user agent to DROPBOX_USER_AGENT in Settings: without it "
                         "Dropbox signs the session out")
    return {"uid": str(uid), "browser": "chrome" if "Chrome/" in agent and "Firefox/" not in agent else "firefox147",
            "headers": {
                "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()), "X-CSRF-Token": csrf,
                "X-Dropbox-Uid": str(uid), "User-Agent": agent, "Origin": "https://www.dropbox.com",
                "Referer": "https://www.dropbox.com/home"}}


def _dropbox_client(session: dict[str, Any]) -> BrowserClient:
    return BrowserClient(timeout=10, direct=True, impersonate=session["browser"])


async def _dbx(http: BrowserClient, session: dict[str, Any], route: str, body: Any) -> tuple[int, Any]:
    """One call to Dropbox's API as its website makes it: (status, answer). 409 is the route's own
    error (``error``/``error_summary``), left to the caller."""
    response = await http.request("POST", DROPBOX_API + route, json=body, headers=session["headers"])
    if response.status_code == 401:
        raise CheckError("Your Dropbox session has expired: sign in at dropbox.com again and copy its "
                         "cookies into DROPBOX_COOKIES in Settings")
    if response.status_code not in (200, 409):
        raise _unexpected(response, "Dropbox")
    try:
        return response.status_code, json.loads(response.content or b"null")
    except ValueError:
        raise _unexpected(response, "Dropbox") from None


async def _dropbox_wait(http: BrowserClient, session: dict[str, Any], route: str, data: Any) -> Any:
    """An answer that may be a job (``async_job_id``), followed until it's done."""
    job = data.get("async_job_id") if isinstance(data, dict) else None
    for _ in range(12):
        if not job or not (isinstance(data, dict) and data.get(".tag") in ("async_job_id", "in_progress")):
            return data
        await asyncio.sleep(0.5)
        _, data = await _dbx(http, session, route, {"async_job_id": job})
    return data


async def _dropbox_remove(session: dict[str, Any], shared_id: str, member: dict[str, Any]) -> None:
    """Take an address (or account) out of the lookup folder again; never raises."""
    try:
        async with _dropbox_client(session) as http:
            status, data = await _dbx(http, session, "sharing/remove_folder_member",
                                      {"shared_folder_id": shared_id, "member": member, "leave_a_copy": False})
            if status == 200:
                await _dropbox_wait(http, session, "sharing/check_remove_member_job_status", data)
    except Exception as e:  # noqa: BLE001 - logged: someone left in the folder is removed at the next start
        logger.warning("Dropbox: couldn't remove a lookup from the folder (%s)", describe(e))


async def _dropbox_setup(http: BrowserClient, session: dict[str, Any]) -> tuple[str, str]:
    """The empty shared folder lookups use, made once. Anyone a lookup left in it (the app stopped
    before it removed them) is removed first."""
    if session["uid"] in _dropbox_folder:
        return _dropbox_folder[session["uid"]]
    await _dbx(http, session, "files/create_folder_v2", {"path": DROPBOX_FOLDER, "autorename": False})
    _, listed = await _dbx(http, session, "files/list_folder", {"path": DROPBOX_FOLDER, "limit": 1})
    if not isinstance(listed, dict) or listed.get("entries"):
        raise CheckError(f"The folder \"{DROPBOX_FOLDER.strip('/')}\" in your Dropbox has files in it: lookups share "
                         "it for a moment, so it must stay empty")
    status, shared = await _dbx(http, session, "sharing/share_folder", {"path": DROPBOX_FOLDER})
    if status == 409:                                  # shared already: the error carries its metadata
        shared = ((shared or {}).get("error") or {}).get("bad_path") or {}
    else:
        shared = await _dropbox_wait(http, session, "sharing/check_share_job_status", shared)
    folder_id, shared_id = shared.get("folder_id"), shared.get("shared_folder_id")
    if not (folder_id and shared_id):
        raise CheckError("Dropbox didn't share the lookup folder")
    _, members = await _dbx(http, session, "sharing/list_folder_members", {"shared_folder_id": shared_id})
    for user in (members or {}).get("users") or []:
        account = (user.get("user") or {}).get("account_id")
        if account and (user.get("access_type") or {}).get(".tag") != "owner":
            await _dropbox_remove(session, shared_id, {".tag": "dropbox_id", "dropbox_id": account})
    for invitee in (members or {}).get("invitees") or []:
        if (invitee.get("invitee") or {}).get("email"):
            await _dropbox_remove(session, shared_id, {".tag": "email", "email": invitee["invitee"]["email"]})
    _dropbox_folder[session["uid"]] = (folder_id, shared_id)
    return folder_id, shared_id


async def _dropbox_find(http: BrowserClient, session: dict[str, Any], email: str) -> Optional[str]:
    """The account id behind an address: added to the lookup folder without an email, read from
    its members, removed again (also when this is cut off)."""
    folder_id, shared_id = await _dropbox_setup(http, session)
    # an account's own address only: one that is only someone's recovery address would be invited by email
    _, checked = await _dbx(http, session, "sharing/targets/validate", {
        "content_type": "folder", "content_id": folder_id, "access_level": "viewer",
        "members": [{".tag": "email", "email": email}]})
    result = (((checked or {}).get("results") or [{}])[0] or {}).get("result") or {}
    if result.get(".tag") != "allowed" or (result.get("allowed") or {}).get(".tag") == "not_dropbox_user":
        return None
    member = {".tag": "email", "email": email}
    try:
        status, _ = await _dbx(http, session, "sharing/add_folder_member", {
            "shared_folder_id": shared_id, "quiet": True,
            "members": [{"member": member, "access_level": {".tag": "viewer"}}]})
        if status != 200:
            return None
        _, members = await _dbx(http, session, "sharing/list_folder_members", {"shared_folder_id": shared_id})
    finally:
        removal = asyncio.ensure_future(_dropbox_remove(session, shared_id, member))
        _dropbox_removals.add(removal)
        removal.add_done_callback(_dropbox_removals.discard)
        await asyncio.shield(removal)
    for entry in [*((members or {}).get("users") or []), *((members or {}).get("invitees") or [])]:
        user = entry.get("user") or {}
        if str(user.get("email") or "").lower() == email.lower() or \
                str((entry.get("invitee") or {}).get("email") or "").lower() == email.lower():
            return user.get("account_id")
    return None


def _dropbox_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _dropbox_cache(key: str, account: Optional[str] = None, drop: bool = False) -> Optional[str]:
    try:
        data = json.loads(DROPBOX_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if account is None and not drop:
        return data.get(key)
    if drop:
        data.pop(key, None)
    else:
        data[key] = account
    try:
        DROPBOX_CACHE.parent.mkdir(parents=True, exist_ok=True)
        DROPBOX_CACHE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return account


async def _dropbox_lookup(email: str) -> tuple[dict[str, Any], Optional[str]]:
    session = dropbox_session()
    if not session:
        return {}, None
    email = email.strip()
    async with _dropbox_client(session) as http:
        key = _dropbox_key(email)
        account = _dropbox_cache(key)
        if not account:
            account = await _dropbox_find(http, session, email)
            if not account:
                return {}, None
            _dropbox_cache(key, account)
        status, data = await _dbx(http, session, "users/get_account", {"account_id": account})
        if status != 200 or not isinstance(data, dict):
            _dropbox_cache(key, drop=True)      # the account is gone: look the address up again next time
            return {}, None
    name = data.get("name") or {}
    other = str(data.get("email") or "")
    return {"Name": name.get("display_name"), "Picture": data.get("profile_photo_url"),
            "Dropbox ID": account, "Address verified": "yes" if data.get("email_verified") else "no",
            "Account's address": other if other.lower() != email.lower() else None,
            "Disabled": "yes" if data.get("disabled") else None}, None


async def dropbox_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    """The name on the Dropbox account behind an address, with the operator's session (never
    through the proxy pool, never in a self-test). Its trouble is said in the answer."""
    if SELF_TESTING.get():
        return {}, None
    try:
        return await asyncio.wait_for(_dropbox_lookup(email), DROPBOX_BUDGET)
    except asyncio.TimeoutError:
        return {"Name not read": "Dropbox took too long"}, None
    except (CheckError, RequestError) as e:
        return {"Name not read": str(e)}, None


# FitOn's "find friends from your contacts": upload the address (md5, as the app hashes it) and an
# account that allows being found by contacts comes back as a direct match with its public profile.
# With the operator's FitOn session (FITON_TOKEN), never through the proxy pool, never in a self-test;
# it uploads the address as a contact of that account, so FitOn may suggest it to the owner - keep the
# session a throwaway. The endpoint validates no signature, only the bearer token.
FITON_CONTACTS = "https://api.fitonapp.com/api/v2/user/contact/web"
FITON_GENDERS = {1: "male", 2: "female"}


_contact_sync_locks: dict[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = {}


def _contact_sync_lock(service: str) -> asyncio.Lock:
    """Email and phone syncs share accounts: keep each provider's upload and matching together."""
    for loop in list(_contact_sync_locks):
        if loop.is_closed():
            del _contact_sync_locks[loop]
    locks = _contact_sync_locks.setdefault(asyncio.get_running_loop(), {})
    return locks.setdefault(service, asyncio.Lock())


async def fiton_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    if SELF_TESTING.get():
        return {}, None
    if not _bearer(get_setting("FITON_TOKEN")):
        return {}, None
    try:
        async with BrowserClient(timeout=15, direct=True) as own:
            return await fiton_contact_profile(email, own), None
    except CheckError as e:
        return {"Profile not read": str(e)}, None


async def fiton_contact_profile(identifier: str, http: BrowserClient, *, phone: bool = False) -> dict[str, Any]:
    """The same contact lookup for email and phone; FitOn hashes international phone digits without +."""
    async with _contact_sync_lock("fiton"):
        return await _fiton_contact_profile(identifier, http, phone=phone)


async def _fiton_contact_profile(identifier: str, http: BrowserClient, *, phone: bool) -> dict[str, Any]:
    if SELF_TESTING.get():
        return {}
    token = _bearer(get_setting("FITON_TOKEN"))
    if not token:
        return {}
    value = identifier.strip().lstrip("+") if phone else identifier.strip()
    digest = hashlib.md5(value.encode()).hexdigest()      # noqa: S324 - FitOn hashes contacts with md5
    body = {"addressbook": [{"id": "1", "hashes": [digest]}]}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
               "platform": "web", "app_version": "7.5.2"}
    response = await http.request("POST", FITON_CONTACTS, json=body, headers=headers)
    if response.status_code in (401, 403):
        raise CheckError("Your FitOn session has expired: sign in at app.fitonapp.com "
                         "again and update FITON_TOKEN in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "FitOn")
    try:
        rows = json.loads(response.content)["data"]["addressbook"]
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "FitOn") from None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _unexpected(response, "FitOn")
    match = next((row for row in rows if str(row.get("id")) == "1"), None)
    if match is None:
        if rows:
            raise _unexpected(response, "FitOn")
        return {}
    fiton = match.get("fiton")
    if fiton is None:
        return {}
    if not isinstance(fiton, dict) or not fiton.get("id"):
        raise _unexpected(response, "FitOn")
    details = {"Username": fiton.get("userName"), "Picture": fiton.get("avatar"),
               "City": fiton.get("city"), "Birthday": _as_date(fiton.get("birthday")),
               "Gender": FITON_GENDERS.get(fiton.get("gender")), "FitOn ID": fiton.get("id")}
    if isinstance(details["Picture"], str) and STOCK_PICTURE.search(details["Picture"]):
        details["Picture"] = None
    return details


# Argus (Azumio's fitness apps). The /v1/utils emailExists check (in the YAML) is a clean
# anonymous yes/no; the name lives behind the signed-in friend search, so this enricher runs
# that with a throwaway session the toolkit makes once and reuses (as the Duolingo one does).
ARGUS_BASE = "https://api.argusfitness.com"
ARGUS_UA = "Argus/5.36 (Android)"
ARGUS_CLIENT = "com.azumio.android.argus"
ARGUS_AUTO = Path("assets/argus-auto.json")                 # a session the toolkit made for itself
ARGUS_GENDERS = {"male": "Male", "female": "Female"}


def _argus_headers(token: Optional[str] = None) -> dict[str, str]:
    headers = {"User-Agent": ARGUS_UA, "X-Client-ID": ARGUS_CLIENT}
    if token:
        headers["Authorization"] = f"OAuth {token}"
    return headers


async def _argus_provision(http: BrowserClient) -> str:
    """Create a throwaway Azumio account the toolkit owns and return its token. The sign-up answers
    with a usable token at once (no email to verify), so the address is a reserved example.com one
    that reaches nobody. Automating account creation is against Azumio's terms; this exists only
    because the operator asked for the name on their own single-user tool (as the Duolingo one does)."""
    name = "u" + "".join(random.choices(string.ascii_lowercase + string.digits, k=11))
    created = await http.request("POST", f"{ARGUS_BASE}/v2/token", headers=_argus_headers(),
                                 data={"grant_type": "password", "email": f"{name}@example.com",
                                       "password": "Ar" + "".join(random.choices(string.ascii_letters + string.digits, k=14)),
                                       "createAccount": "true"})
    try:
        token = json.loads(created.content).get("access_token")
    except ValueError:
        token = None
    if created.status_code >= 400 or not token:
        raise CheckError("Couldn't create an Azumio session (sign-up refused)")
    try:
        ARGUS_AUTO.parent.mkdir(parents=True, exist_ok=True)
        ARGUS_AUTO.write_text(json.dumps(str(token)), encoding="utf-8")
    except OSError:
        pass
    return str(token)


def _argus_saved() -> Optional[str]:
    try:
        token = json.loads(ARGUS_AUTO.read_text(encoding="utf-8"))
        return token if isinstance(token, str) and token else None
    except (OSError, ValueError):
        return None


async def argus_profile(email: str, http: BrowserClient) -> tuple[dict[str, Any], Optional[str]]:
    if SELF_TESTING.get():
        return {}, None
    token = _argus_saved()
    search_url = f"{ARGUS_BASE}/v2/users?s=" + quote(email, safe="@")
    matches: list[Any] = []
    for _ in range(2):
        if not token:
            token = await _argus_provision(http)
        found = await http.request("GET", search_url, headers=_argus_headers(token))
        if found.status_code == 401:       # the saved session expired: make a new one and retry
            token = None
            continue
        try:
            matches = (json.loads(found.content) or {}).get("data") or []
        except ValueError:
            matches = []
        break
    if not matches or not isinstance(matches[0], dict) or not matches[0].get("id"):
        return {}, None
    full = await http.request("GET", f"{ARGUS_BASE}/v2/users/{matches[0]['id']}",
                              headers=_argus_headers(token))
    try:
        user = json.loads(full.content) if full.status_code == 200 else {}
    except ValueError:
        user = {}
    name = (user.get("name") or user.get("first_name") or "").strip()
    details = {"Name": name or None, "Gender": ARGUS_GENDERS.get(str(user.get("gender") or "")),
               "Joined": _as_date(user.get("created")), "Picture": user.get("picture"),
               "Argus ID": user.get("id") or matches[0].get("id")}
    if isinstance(details["Picture"], str) and STOCK_PICTURE.search(details["Picture"]):
        details["Picture"] = None
    return details, None


# Computrabajo's candidate sign-in (secure.computrabajo.com) answers with the account's name and
# photo before the password page, with no session. But each country's site is a separate account
# database, so the check sweeps the country portals (most-used first, in batches, stopping at the
# first that knows the address); the page's returnUrl is bound to its portal, so each country needs
# its own page load, on its own client (cookies mustn't mix between portals).
COMPUTRABAJO_COUNTRIES = ("mx", "co", "pe", "cl", "ar", "ve", "ec", "gt", "bo",
                          "do", "cr", "pa", "uy", "py", "hn", "ni", "sv", "pr")


async def _computrabajo_country(email: str, cc: str) -> tuple[str, dict[str, Any]]:
    """('registered', profile) / ('not_registered', {}) / ('error', {}) for one country portal."""
    async with BrowserClient(timeout=15) as http:
        page = await http.request("GET", f"https://candidato.{cc}.computrabajo.com/acceso/")
        match = re.search(r'name="ReturnUrl" value="([^"]+)"', page.text)
        if not match:
            return "error", {}
        return_url = html.unescape(match.group(1))
        url = ("https://secure.computrabajo.com/Account/GetUserRegistered?email="
               + quote(email, safe="@") + "&returnUrl=" + quote(return_url, safe=""))
        answer = await http.request("GET", url, headers={"X-Requested-With": "XMLHttpRequest"})
    try:
        data = json.loads(answer.content)
        if isinstance(data, str):      # the body is a JSON-encoded string on some portals
            data = json.loads(data)
    except ValueError:
        return "error", {}
    if not isinstance(data, dict):
        return "error", {}
    name = data.get("Name")
    if isinstance(name, str) and name.strip():
        return "registered", data
    if "/Account/step1" in str(data.get("Url") or "") or "Name" in data:
        return "not_registered", {}       # the portal answered, address not known there
    return "error", {}


async def computrabajo(email: str, http: BrowserClient) -> Answer:
    saw_answer = False
    for start in range(0, len(COMPUTRABAJO_COUNTRIES), 6):
        batch = COMPUTRABAJO_COUNTRIES[start:start + 6]
        results = await asyncio.gather(*(_computrabajo_country(email, cc) for cc in batch),
                                       return_exceptions=True)
        for cc, result in zip(batch, results, strict=True):
            if isinstance(result, BaseException):
                continue
            status, data = result
            if status == "registered":
                picture = data.get("Photo") or None
                if isinstance(picture, str) and STOCK_PICTURE.search(picture):
                    picture = None
                details = {"Name": data.get("Name"), "Picture": picture,
                           "Country": cc.upper()}
                return Answer(REGISTERED, details={k: v for k, v in details.items() if v})
            if status == "not_registered":
                saw_answer = True
    if saw_answer:
        return Answer(NOT_REGISTERED)
    raise CheckError("Computrabajo didn't answer (all country sign-in pages failed)")


ENRICHERS: dict[str, Callable[[str, BrowserClient], Awaitable[tuple[dict[str, Any], Optional[str]]]]] = {
    "flickr": flickr_profile,
    "dropbox": dropbox_profile,
    "fiton_profile": fiton_profile,
    "argus": argus_profile,
}
# what each adds, and what it needs (docs/email_modules.md)
ENRICH_DOCS = {
    "flickr": ("the profile, when its owner lets people find them by address: username, name, picture, "
               "Flickr ID, place, hometown, occupation, about, join date, photo count, first upload, Pro, "
               "links (website, Facebook, X, Instagram, Pinterest, Tumblr)", ""),
    "dropbox": ("name, picture and Dropbox ID", "`DROPBOX_COOKIES` + `DROPBOX_USER_AGENT` for the name"),
    "fiton_profile": ("username, picture, city, birthday, gender and FitOn ID", "`FITON_TOKEN` for the profile"),
    "argus": ("name, gender, join date, picture and Azumio ID (via a throwaway session the toolkit makes)", ""),
}

async def gravatar(email: str, http: BrowserClient) -> Answer:
    """A public profile, found by the address's hash: the name, place, and the accounts
    its owner verified on Gravatar (links to their other profiles)."""
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    key = get_setting("GRAVATAR_API_KEY")
    response = await http.get(f"https://api.gravatar.com/v3/profiles/{digest}",
                              headers={"Authorization": f"Bearer {key}"} if key else None)
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "Gravatar")
    try:
        p = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Gravatar") from None
    profile = str(p.get("profile_url") or "")
    accounts = [{"service": a.get("service_label") or a.get("service_type"), "url": a.get("url")}
                for a in p.get("verified_accounts") or [] if isinstance(a, dict) and not a.get("is_hidden") and a.get("url")]
    links = [a.get("url") for a in p.get("links") or [] if isinstance(a, dict) and a.get("url")]
    details = {"Name": p.get("display_name"), "Username": urlsplit(profile).path.strip("/") or None,
               "Location": p.get("location"), "Job": p.get("job_title"), "Company": p.get("company"),
               "Pronouns": p.get("pronouns"), "About": p.get("description"), "Picture": p.get("avatar_url"),
               "Joined": _as_date(p.get("registration_date")), "Links": links, "Verified accounts": accounts}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url=profile or None)


async def libravatar(email: str, http: BrowserClient) -> Answer:
    """A picture on Libravatar (the open, federated Gravatar), found by the address's hash. With
    ``d=404`` the service answers the picture itself, or sends the asker on to its Gravatar
    proxy: that redirect is not followed, so a Gravatar picture is never mistaken for a Libravatar one."""
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    base = f"https://seccdn.libravatar.org/avatar/{digest}"
    response = await http.get(f"{base}?d=404&s=64")
    kind = str(response.headers.get("content-type") or "").lower()
    if response.status_code == 200 and kind.startswith("image/"):
        return Answer(REGISTERED, details={"Picture": f"{base}?s=200"})
    where = str(response.headers.get("location") or "")
    if response.status_code in (301, 302, 303, 307, 308) and "/gravatarproxy/" in where:
        return Answer(NOT_REGISTERED)
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "Libravatar")


async def _github_get(http: BrowserClient, path: str, headers: dict[str, str]) -> Any:
    """GitHub's API answer as JSON; CheckError on a rate limit."""
    response = await http.get("https://api.github.com" + path, headers=headers)
    if response.status_code in (403, 429):
        raise CheckError("Rate limited by GitHub - try again in a minute"
                         + ("" if "Authorization" in headers else " (a GitHub token in Settings raises the limit)"))
    if response.status_code != 200:
        raise _unexpected(response, "GitHub")
    try:
        return json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "GitHub") from None


GITHUB_PROFILE = (("Name", "name"), ("Company", "company"), ("Location", "location"), ("Bio", "bio"),
                  ("Website", "blog"), ("X (Twitter)", "twitter_username"), ("Public email", "email"),
                  ("Repositories", "public_repos"), ("Followers", "followers"), ("Joined", "created_at"))


async def github(email: str, http: BrowserClient) -> Answer:
    """The GitHub account behind the address and its profile: the account its public commits
    are linked to (GitHub links a commit only when the address is verified on that account),
    else the account that shows the address as its public email (user search, each match
    confirmed on its profile, as the search also matches parts of it)."""
    token = get_setting("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {token}"} if token else {})}
    wanted = email.strip().lower()
    data = await _github_get(http, "/search/commits?per_page=20&q=" + quote(f"author-email:{email}"), headers)
    items = [i for i in data.get("items") or [] if isinstance(i, dict)]
    logins = list(dict.fromkeys(str(i["author"]["login"]) for i in items
                                if isinstance(i.get("author"), dict) and i["author"].get("login")))
    names = list(dict.fromkeys(n for n in (str(((i.get("commit") or {}).get("author") or {}).get("name") or "")
                                            for i in items) if n))
    repos = [r for r in dict.fromkeys(str((i.get("repository") or {}).get("full_name") or "") for i in items) if r][:5]
    total = data.get("total_count") or 0
    profile, how = None, "commits"
    try:
        if logins:
            profile = await _github_get(http, f"/users/{quote(logins[0])}", headers)
        else:
            found = await _github_get(http, "/search/users?per_page=5&q=" + quote(f"{email} in:email"), headers)
            for item in (found.get("items") or [])[:3]:
                candidate = await _github_get(http, f"/users/{quote(str(item.get('login')))}", headers)
                if str(candidate.get("email") or "").strip().lower() == wanted:
                    profile, how = candidate, "public email"
                    logins = [str(candidate.get("login"))]
                    break
    except CheckError:
        if not logins:
            raise
    if not logins:
        if total:
            return Answer(NOT_REGISTERED, f"Used in {total} public commit{'s' if total != 1 else ''}"
                                          f"{' by ' + ', '.join(names[:3]) if names else ''}, not linked to an account")
        return Answer(NOT_REGISTERED)
    profile = profile if isinstance(profile, dict) else {}
    details: dict[str, Any] = {"Username": logins[0], "Found by": how}
    for label, key in GITHUB_PROFILE:
        value = profile.get(key)
        details[label] = str(value)[:10] if key == "created_at" and value else value
    details.update({"Other accounts": logins[1:] or None,
                    "Names on commits": [n for n in names if n != profile.get("name")][:4] or None,
                    "Commits": total or None, "Committed to": repos or None,
                    "Picture": profile.get("avatar_url") or next((i["author"].get("avatar_url") for i in items
                                                                  if isinstance(i.get("author"), dict)), None)})
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {}, 0)},
                  url=f"https://github.com/{logins[0]}")


async def pgp_keys(email: str, http: BrowserClient) -> Answer:
    """Public PGP keys for the address (keyserver.ubuntu.com, which syncs the SKS pool): the
    names and other addresses on them, and when they were made."""
    response = await http.get("https://keyserver.ubuntu.com/pks/lookup?op=index&options=mr&search=" + quote(email))
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "PGP keyserver")
    wanted = email.strip().lower()
    keys, names, others, created = 0, [], [], []
    for line in response.text.splitlines():
        parts = line.split(":")
        if parts[0] == "pub":
            keys += 1
            if len(parts) > 4 and parts[4].isdigit():
                created.append(int(parts[4]))
        elif parts[0] == "uid" and len(parts) > 1:
            uid = unquote(parts[1])
            match = re.match(r"\s*(.*?)\s*<([^>]+)>", uid)
            name, address = (match.group(1), match.group(2).lower()) if match else (uid, "")
            if name and name not in names:
                names.append(name)
            if address and address != wanted and address not in others:
                others.append(address)
    if not keys or wanted not in response.text.lower().replace("%40", "@"):
        return Answer(NOT_REGISTERED)
    details = {"Name": names[0] if names else None, "Other names": names[1:5] or None,
               "Other addresses": others[:10] or None, "Keys": keys,
               "First key": time.strftime("%Y-%m-%d", time.gmtime(min(created))) if created else None}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url="https://keyserver.ubuntu.com/pks/lookup?op=index&search=" + quote(email))


# Pandora's app API (tuner.pandora.com, the one its apps and open-source players such as pianobar
# use), not its website, which PerimeterX keeps from anything but a browser. The Android app's
# partner login is public; requests after it are Blowfish-encrypted with the partner's keys.
PANDORA_API = "https://tuner.pandora.com/services/json/"
PANDORA_PARTNER = {"username": "android", "password": "AC7IBG09A3DTSYM4R41UJWL07VLN8JI7",
                   "deviceModel": "android-generic", "version": "5"}
PANDORA_KEYS = (b"6#26FRL$ZWD", b"R=U!LH$O2B#")     # encrypt, decrypt


def _pandora_answer(response: BrowserResponse) -> dict:
    try:
        data = json.loads(response.text)
    except ValueError:
        raise _unexpected(response, "Pandora") from None
    if not isinstance(data, dict) or data.get("stat") != "ok" or not isinstance(data.get("result"), dict):
        message = data.get("message") if isinstance(data, dict) else None
        raise CheckError(f"Pandora says: {message}" if message else "Unexpected answer from Pandora")
    return data["result"]


async def pandora(email: str, http: BrowserClient) -> Answer:
    """Whether the address is taken as a Pandora username (user.validateUsername, which the app's
    sign-up asks before it registers anything)."""
    partner = _pandora_answer(await http.request(
        "POST", PANDORA_API + "?method=auth.partnerLogin", content=json.dumps(PANDORA_PARTNER).encode(),
        headers={"Content-Type": "text/plain"}))
    encrypt, decrypt = (Blowfish(key) for key in PANDORA_KEYS)
    try:
        server_time = int(decrypt.decrypt(bytes.fromhex(partner["syncTime"]))[4:14])
        token, partner_id = partner["partnerAuthToken"], partner["partnerId"]
    except (KeyError, TypeError, ValueError):
        raise CheckError("Unexpected answer from Pandora") from None
    body = json.dumps({"username": email, "partnerAuthToken": token, "syncTime": server_time}).encode()
    body += b"\0" * (-len(body) % 8)
    result = _pandora_answer(await http.request(
        "POST", f"{PANDORA_API}?method=user.validateUsername&partner_id={partner_id}&auth_token={quote(token, safe='')}",
        content=encrypt.encrypt(body).hex().encode(), headers={"Content-Type": "text/plain"}))
    if result.get("isValid") is False:
        raise CheckError("Pandora doesn't take this address as a username")
    if result.get("isUnique") is False:
        return Answer(REGISTERED)
    if result.get("isUnique") is True:
        return Answer(NOT_REGISTERED)
    raise CheckError("Unexpected answer from Pandora")


# MapMyWalk / the Under Armour MapMy apps (MapMyRun, MapMyRide, MapMyFitness). Anonymously the
# login page only tells whether an address is registered; with the operator's own MapMy session
# (a Bearer token and the web Api-Key, both read from the browser) the documented user API
# (developer.mapmyfitness.com) searches by address and returns the account's profile.
MAPMY_API = "https://web-api.mapmyfitness.com/v7.2"


def _mapmy_details(user: dict) -> dict:
    """The human-meaningful fields of a MapMy user record, each only when present."""
    details: dict[str, Any] = {}
    name = user.get("display_name") or " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
    if name and name.strip():
        details["Name"] = name.strip()
    if user.get("username"):
        details["Username"] = user["username"]
    if user.get("id"):
        # the public profile photo CDN, built from the id (a default avatar when none, hidden on error)
        details["Picture"] = f"https://cdn01.mapmyfitness.com/profile/{quote(str(user['id']))}/picture?size=medium"
    location = user.get("location")
    if isinstance(location, dict):
        place = ", ".join(str(v) for v in (location.get("locality"), location.get("region"),
                                           location.get("country")) if v)
        if place:
            details["Location"] = place
    elif isinstance(location, str) and location.strip():
        details["Location"] = location.strip()
    for keys, label in ((("date_joined", "datetime_joined", "time_created", "registration_datetime"), "Joined"),
                        (("last_login", "last_login_datetime", "last_active", "last_activity"), "Last active")):
        for key in keys:
            when = _as_date(user.get(key))
            if when:
                details[label] = when
                break
    if user.get("gender"):
        details["Gender"] = str(user["gender"])
    return details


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


async def mapmywalk(email: str, http: BrowserClient) -> Answer:
    """With the operator's MapMy session (MAPMY_TOKEN + MAPMY_API_KEY), the account's profile from
    the user API; otherwise only whether the address is registered (the login page's own check)."""
    token, api_key = get_setting("MAPMY_TOKEN"), get_setting("MAPMY_API_KEY")
    if token and api_key:
        headers = {"Authorization": f"Bearer {token}", "Api-Key": api_key, "Accept": "application/json",
                   "Origin": "https://www.mapmywalk.com", "Referer": "https://www.mapmywalk.com/"}
        response = await http.get(f"{MAPMY_API}/user/?q={quote(email)}", headers=headers)
        if response.status_code in (401, 403):
            raise CheckError("Your MapMy session has expired: sign in at mapmywalk.com again and "
                             "update MAPMY_TOKEN and MAPMY_API_KEY in Settings")
        if response.status_code != 200:
            raise _unexpected(response, "MapMy")
        try:
            users = json.loads(response.text).get("_embedded", {}).get("user") or []
        except (ValueError, AttributeError):
            raise _unexpected(response, "MapMy") from None
        if not users:
            return Answer(NOT_REGISTERED)
        user = users[0]
        details = _mapmy_details(user)
        full = await http.get(f"{MAPMY_API}/user/{quote(str(user.get('id')))}/", headers=headers)
        if full.status_code == 200:
            try:
                details = {**_mapmy_details(json.loads(full.text)), **details}
            except ValueError:
                pass
        username = details.get("Username") or user.get("username")
        return Answer(REGISTERED, details=details,
                      url=f"https://www.mapmywalk.com/profile/{quote(str(username))}/" if username else None)
    # no session: the sign-in page's own "is there an account for this address" call
    await http.get("https://www.mapmywalk.com/auth/login/")      # its cookies
    response = await http.get("https://www.mapmywalk.com/auth/find-user-by-email/" + quote(email),
                              headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json",
                                       "Referer": "https://www.mapmywalk.com/auth/login/"})
    try:
        exists = json.loads(response.text).get("userExists")
    except (ValueError, AttributeError):
        exists = None
    if exists is True:
        return Answer(REGISTERED)
    if exists is False:
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "MapMyWalk")


TEAMS_SEARCH = "https://teams.microsoft.com/api/mt/{region}/beta/users/{email}/externalsearchv3?includeTFLUsers=true"
TEAMS_PRESENCE = "https://presence.teams.microsoft.com/v1/presence/getpresence/"
TEAMS_REGIONS = ("emea", "amer", "apac")
TEAMS_LIVE_SEARCH = "https://teams.live.com/api/mt/beta/users/searchUsers"


def _teams_token(value: Optional[str]) -> str:
    """The Teams token, also as teams.live.com's authtoken cookie holds it
    (``Bearer%3D<token>%26Origin%3D...``)."""
    raw = unquote(str(value or "").strip().strip("\"'"))
    cookie = re.match(r"bearer=([^&\s]+)", raw, flags=re.I)
    return _bearer(cookie.group(1) if cookie else raw)


def _bearer(value: Optional[str]) -> str:
    """A token as pasted: with or without "Bearer ", with spaces or quotes around it."""
    token = re.sub(r"^bearer\s+", "", str(value or "").strip().strip("\"'"), flags=re.I).strip()
    # DevTools shortens a long header value with "…": that copy is not the token
    if not token.isascii():
        raise CheckError("The token in Settings was copied cut short (it has \"…\" in it): "
                         "copy the whole value again, e.g. with Copy as cURL")
    return token


async def teams(email: str, http: BrowserClient) -> Answer:
    """With the operator's Teams token (TEAMS_TOKEN), Teams' search for people outside the
    organisation, as its "new chat" box asks: the name, organisation and account behind a work or
    personal address, then whether they are available (and an out-of-office note). A directory
    lookup: nothing reaches the person, no chat is started."""
    token = _teams_token(get_setting("TEAMS_TOKEN"))
    if not token:
        return Answer(SKIPPED, "Needs your Teams token (Settings, Email accounts)")
    skype = _bearer(get_setting("TEAMS_SKYPE_TOKEN"))
    if skype:
        # a personal account (teams.live.com): its search wants the Skype token as well
        origin = "https://teams.live.com"
        headers = {"Authorization": f"Bearer {token}", "x-skypetoken": skype, "Accept": "application/json",
                   "ms-ic3-product": "tfl", "ms-ic3-additional-product": "Sfl", "Origin": origin, "Referer": origin + "/"}
        response = await http.request("POST", TEAMS_LIVE_SEARCH, json={"emails": [email], "phones": []},
                                      headers=headers)
    else:
        region = str(get_setting("TEAMS_REGION") or "emea").strip().lower()
        region = region if region in TEAMS_REGIONS else "emea"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
                   "Origin": "https://teams.microsoft.com", "Referer": "https://teams.microsoft.com/"}
        response = await http.get(TEAMS_SEARCH.format(region=region, email=quote(email, safe="@")), headers=headers)
    if response.status_code == 401:
        raise CheckError("Your Teams token has expired (they last about a day): copy a new one "
                         "into TEAMS_TOKEN in Settings")
    if response.status_code == 403:
        raise CheckError("Teams refused the search: your organisation may not allow searching people outside it")
    if response.status_code == 404:
        return Answer(NOT_REGISTERED)
    if response.status_code != 200:
        raise _unexpected(response, "Teams")
    try:
        users = json.loads(response.text)
    except ValueError:
        raise _unexpected(response, "Teams") from None
    if skype and isinstance(users, dict):
        found = next(iter(users.values()), None) if len(users) == 1 else users.get(email)
        found = found if isinstance(found, dict) else {}
        if found.get("status") not in ("Success", "NotFound"):
            raise CheckError(f"Teams couldn't search ({found.get('status') or 'no answer'}): copy a new "
                             "TEAMS_SKYPE_TOKEN (x-skypetoken, it lasts 8 hours) into Settings")
        users = found.get("userProfiles")
    users = [u for u in (users if isinstance(users, list) else []) if isinstance(u, dict)]
    if not users:
        return Answer(NOT_REGISTERED)
    user = users[0]
    name = user.get("displayName") or " ".join(str(user[k]) for k in ("givenName", "surname") if user.get(k))
    upn = str(user.get("userPrincipalName") or "")
    details: dict[str, Any] = {
        "Name": name or None, "Organisation": user.get("tenantName"),
        "Sign-in name": upn if upn.lower() != email.strip().lower() else None,
        "Account": user.get("type"), "Tenant ID": user.get("tenantId"), "Object ID": user.get("objectId"),
        "Disabled": True if user.get("accountEnabled") is False else None}
    # their status: optional, its endpoint may want another token
    if user.get("mri"):
        presence: dict[str, Any] = {}
        try:
            seen = await http.request("POST", TEAMS_PRESENCE, json=[{"mri": user["mri"]}], headers=headers)
            if seen.status_code == 200:
                presence = ((json.loads(seen.text) or [{}])[0] or {}).get("presence") or {}
        except (ValueError, AttributeError, IndexError, KeyError, RequestError, RequestTimeout):
            presence = {}
        away = ((presence.get("calendarData") or {}).get("outOfOfficeNote") or {}).get("message")
        details.update({"Availability": presence.get("availability"), "Activity": presence.get("activity"),
                        "Device": presence.get("deviceType"), "Out of office": away})
    details = {k: v for k, v in details.items() if v not in (None, "", "Unknown", "PresenceUnknown")}
    return Answer(REGISTERED, details=details)


# Voxer's people search (progressive_search, the web app's "find people" box) takes a full email address
# or a phone number and returns the matching public profile: name, username, picture. It needs a signed-in
# session (any regular account): Rv_session_key in the query string, sent to the account's home server
# (VOXER_ROUTER). With the operator's own session, direct, never self-tested; a lookup only reads
# the directory, nothing reaches the person.
VOXER_SEARCH = "https://{router}/4/cs/progressive_search"
VOXER_STOCK = "/assets/img/person.png"


def _voxer_router(value: Optional[str]) -> str:
    """The home server's host, from whatever was pasted (a URL, host:port, or a bare host)."""
    value = (value or "").strip()
    value = re.sub(r"^[a-z]+://", "", value).split("/")[0]
    return value if re.fullmatch(r"[A-Za-z0-9.-]+\.voxer\.com(:\d+)?", value) else ""


async def voxer_lookup(query: str, http: BrowserClient) -> Answer:
    """The Voxer profile behind an address or a number (E.164), from the people search."""
    session_key = (get_setting("VOXER_SESSION_KEY") or "").strip()
    cookies = (get_setting("VOXER_COOKIES") or "").strip()
    if cookies.lower().startswith("cookie:"):
        cookies = cookies[len("cookie:"):].strip()
    router = _voxer_router(get_setting("VOXER_ROUTER"))
    if not session_key or not router:
        return Answer(SKIPPED, "Needs your Voxer session (VOXER_SESSION_KEY and VOXER_ROUTER in Settings)")
    now = time.time()
    body = json.dumps({"message_id": uuid.uuid4().hex, "create_time": now, "model": "mozilla/5.0",
                       "q": query.strip(), "index": "profiles", "limit": 50}) + "\r\n"
    params = urlencode({"now": now, "Rv_session_key": session_key})
    headers = {"Content-Type": "text/plain", "Origin": "https://web.voxer.com",
               "Referer": "https://web.voxer.com/"}
    if cookies:
        headers["Cookie"] = cookies
    response = await http.request("POST", VOXER_SEARCH.format(router=router) + "?" + params,
                                  content=body, headers=headers)
    if response.status_code in (401, 403):
        raise CheckError("Your Voxer session has expired: sign in at web.voxer.com again and update "
                         "VOXER_SESSION_KEY in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "Voxer")
    try:
        payload = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Voxer") from None
    if not isinstance(payload, dict):
        raise _unexpected(response, "Voxer")
    if payload.get("error"):
        if "session" in str(payload["error"]).lower():
            raise CheckError("Voxer rejected your session: sign in at web.voxer.com again and update "
                             "VOXER_SESSION_KEY in Settings")
        raise _unexpected(response, "Voxer")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise _unexpected(response, "Voxer")
    people = [r for r in rows if isinstance(r, dict) and r.get("user_id") and not r.get("is_team")]
    if not people:
        return Answer(NOT_REGISTERED)
    person = people[0]
    name = (person.get("name") or " ".join(str(person.get(k) or "").strip() for k in ("first", "last"))).strip()
    picture = person.get("avatar_url") or person.get("image_url")
    if not isinstance(picture, str) or VOXER_STOCK in picture or not picture.startswith("http"):
        picture = None
    details = {"Name": name or None, "Username": person.get("username"), "Picture": picture,
               "User ID": person.get("user_id")}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "")})


async def voxer(email: str, http: BrowserClient) -> Answer:
    return await voxer_lookup(email, http)


# Duolingo removed the find-by-email lookup (it answers empty for everyone now). What still works is
# contact sync, the app's "find friends from your contacts": upload the address (hashed as the app
# does), and an account that allows being found by its contacts shows up as a direct match on
# /contacts/associations (fast and clean - the recommendations endpoint answers the same but lags a
# minute and mixes in IP-based suggestions, so it isn't used). The match's id gives the full profile.
DUOLINGO_CONTACTS = "https://android-api-cf.duolingo.com/contacts"
DUOLINGO_ASSOC = "https://android-api-cf.duolingo.com/contacts/associations"
DUOLINGO_USER = ("https://www.duolingo.com/2017-06-30/users/{id}?fields=username,name,picture,"
                 "totalXp,streak,creationDate,courses,hasPlus,location,bio")
DUOLINGO_SIGNUP = "https://www.duolingo.com/2017-06-30/users?fields=id"
DUOLINGO_UPDATE = "https://www.duolingo.com/2017-06-30/users/{id}"
DUOLINGO_UA = "Duodroid/5.141.7 Dalvik/2.1.0 (Linux; U; Android 13; Pixel 7 Build/TQ3A.230805.001)"
DUOLINGO_CACHE = Path("assets/duolingo-matches.json")       # email hash / phone:<hash> -> profile (or {"notfound"})
DUOLINGO_FROZEN = Path("assets/duolingo-frozen.json")       # ids of sessions whose matching went stale
DUOLINGO_AUTO = Path("assets/duolingo-auto.json")           # sessions the toolkit created for itself
DUOLINGO_USED = Path("assets/duolingo-used.json")           # ids of sessions it has synced through
DUOLINGO_POLLS = 3                                          # reads of the associations, ~1 s apart
DUOLINGO_POLL_WAIT = 1.0                                    # a real match lands in ~0-1 s, so this is plenty


def _duo_uid(token: str) -> Optional[int]:
    """The account's own id, from the jwt's ``sub``."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        sub = json.loads(base64.urlsafe_b64decode(payload)).get("sub")
        return int(sub) if sub is not None else None
    except (ValueError, IndexError, TypeError):
        return None


def _duo_hash(identifier: str) -> str:
    """The app's contact encoding for an email or E.164 phone (last 16 hex of SHA-256)."""
    return hashlib.sha256(identifier.strip().lower().encode()).hexdigest()[-16:]


def _duo_expired(response: BrowserResponse) -> None:
    if response.status_code in (401, 403):
        raise CheckError("Your Duolingo session has expired: sign in at duolingo.com again and copy "
                         "the jwt_token cookie into DUOLINGO_JWT in Settings")
    if response.status_code != 200:
        raise _unexpected(response, "Duolingo")


def _duo_picture(url: Any) -> Optional[str]:
    """A loadable avatar URL. Duolingo's built-avatar render URLs (…/static/render/…) 400 unless a
    size is appended, and its photo avatars can be protocol-relative; both are fixed here."""
    url = str(url or "").strip()
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    if "/static/render/" in url and not re.search(r"/(small|medium|large|xlarge)$", url):
        url = url.rstrip("/") + "/xlarge"
    return url


def _duo_profile(prof: dict) -> Answer:
    """A merged profile (the contact match plus the account's public fields) as a registered answer."""
    picture = _duo_picture(prof.get("picture")) or ""
    name = prof.get("name")
    if isinstance(name, str) and (not name.strip() or set(name.strip()) <= {"?"}):
        name = None                                        # Duolingo shows "???" for a nameless account
    courses = [f"{c.get('title')} ({c.get('xp')} XP)" if c.get("xp") else str(c.get("title"))
               for c in prof.get("courses") or [] if isinstance(c, dict) and c.get("title")]
    details = {"Username": prof.get("username"), "Name": name, "Location": prof.get("location"),
               "Bio": prof.get("bio"),
               "Picture": picture if picture and not STOCK_PICTURE.search(picture) else None,
               "Joined": _as_date(prof.get("creationDate")), "Streak": prof.get("streak"),
               "Total XP": prof.get("totalXp"), "Courses": courses[:8] or None,
               "Super": True if prof.get("hasPlus") else None, "User ID": prof.get("id")}
    username = prof.get("username")
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], 0)},
                  url=f"https://www.duolingo.com/profile/{quote(str(username))}" if username else None)


def _duo_cache_get(key: str) -> Optional[dict]:
    try:
        return json.loads(DUOLINGO_CACHE.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None


def _duo_cache_put(key: str, prof: dict) -> None:
    try:
        data = json.loads(DUOLINGO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = prof
    try:
        DUOLINGO_CACHE.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_CACHE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _duo_tokens() -> list[str]:
    """The Duolingo sessions in DUOLINGO_JWT - the pool, one or more jwt_tokens separated by
    whitespace, commas or newlines. Dead-shaped ones (no ``sub``) are dropped, order kept."""
    raw = get_setting("DUOLINGO_JWT") or ""
    out, seen = [], set()
    for part in re.split(r"[\s,]+", raw):
        token = _bearer(part)
        if token and token not in seen and _duo_uid(token) is not None:
            seen.add(token)
            out.append(token)
    return out


def _tok_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _duo_frozen() -> set[str]:
    """The ids of sessions found stale (contact matching stopped) or expired, so they're skipped."""
    try:
        return set(json.loads(DUOLINGO_FROZEN.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _duo_freeze(token: str) -> None:
    frozen = _duo_frozen()
    frozen.add(_tok_id(token))
    try:
        DUOLINGO_FROZEN.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_FROZEN.write_text(json.dumps(sorted(frozen)), encoding="utf-8")
    except OSError:
        pass


def _duo_used() -> set[str]:
    """The ids of sessions the toolkit has synced a contact through. Only a session's first sync tells
    "not findable" for sure: a used one with no matches may simply have stopped matching. Before this
    was kept, the accounts it had made were all used, so they start out in it."""
    try:
        return set(json.loads(DUOLINGO_USED.read_text(encoding="utf-8")))
    except ValueError:
        return set()
    except OSError:
        used = {_tok_id(t) for t in _duo_auto_tokens()}
        _duo_mark_used(used)
        return used


def _duo_mark_used(ids: set[str]) -> None:
    try:
        DUOLINGO_USED.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_USED.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    except OSError:
        pass


def _duo_auto_tokens() -> list[str]:
    """Sessions the toolkit created for itself (most recent last)."""
    try:
        data = json.loads(DUOLINGO_AUTO.read_text(encoding="utf-8"))
        return [t for t in data if isinstance(t, str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _duo_auto_add(token: str) -> None:
    tokens = [t for t in _duo_auto_tokens() if t != token]
    tokens.append(token)
    try:
        DUOLINGO_AUTO.parent.mkdir(parents=True, exist_ok=True)
        DUOLINGO_AUTO.write_text(json.dumps(tokens[-20:]), encoding="utf-8")   # keep the last few
    except OSError:
        pass


async def _duo_provision(http: BrowserClient) -> str:
    """Create a throwaway Duolingo account the toolkit owns and return its session. A bare new account
    can't contact-match until it has an email set (no verification needed), so one is set to a reserved
    example.com address that reaches nobody. Automating account creation is against Duolingo's terms;
    this exists only because the operator asked for hands-off rotation on their own single-user tool."""
    name = "u" + "".join(random.choices(string.ascii_lowercase + string.digits, k=11))
    headers = {"User-Agent": DUOLINGO_UA, "Accept": "application/json", "Content-Type": "application/json"}
    created = await http.request("POST", DUOLINGO_SIGNUP, headers=headers,
                                 json={"distinctId": uuid.uuid4().hex, "fromLanguage": "en",
                                       "learningLanguage": "es", "timezone": "America/New_York",
                                       "username": name, "age": 25})
    token = created.headers.get("jwt") or created.headers.get("jwt_token") or ""
    if created.status_code != 200 or not token:
        raise CheckError("Couldn't create a Duolingo session (sign-up refused)")
    try:
        uid = json.loads(created.content).get("id")
    except ValueError:
        raise CheckError("Couldn't create a Duolingo session (unexpected sign-up answer)") from None
    auth = {**headers, "Authorization": f"Bearer {token}"}
    # a set email (to a domain that can't deliver) is what lets the account be matched by contacts
    updated = await http.request("PATCH", DUOLINGO_UPDATE.format(id=uid), headers=auth,
                                 json={"email": f"{name}@example.com",
                                       "password": "Dl" + "".join(random.choices(string.ascii_letters + string.digits, k=14))})
    if updated.status_code >= 400:
        raise CheckError("Couldn't set up a Duolingo session (email update refused)")
    _duo_auto_add(token)
    return token


async def _duo_resolve_with(token: str, identifier: str, http: BrowserClient, *,
                            phone: bool = False) -> tuple[Optional[dict], bool]:
    """Upload one email or phone on this session and return (profile or None, the account was clean).
    "clean" means it had synced nothing yet (its first sync, no matches), so a miss is a real "not
    findable", not a session that stopped matching.
    Raises CheckError("expired") when the session is dead, so the caller drops it."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    used = _duo_used()
    first = _tok_id(token) not in used
    try:
        before = set(await _duo_associations(http, headers))
    except CheckError as e:
        raise CheckError("expired") from e
    body = {"config": {"hash_algo": "sha256", "hash_bits": 64}, "via": "add_friends",
            "contacts": [{"email_address": None if phone else identifier.strip(),
                          "phone_number": identifier.strip() if phone else None,
                          "hashed_identifiers": [_duo_hash(identifier)]}]}
    upload = await http.request("POST", DUOLINGO_CONTACTS, json=body,
                                headers={**headers, "Content-Type": "application/json"})
    if upload.status_code in (401, 403):
        raise CheckError("expired")
    if upload.status_code >= 400:
        raise _unexpected(upload, "Duolingo")
    _duo_mark_used(used | {_tok_id(token)})
    for attempt in range(DUOLINGO_POLLS):
        new = [a for rid, a in (await _duo_associations(http, headers)).items() if rid not in before]
        if len(new) > 1:
            raise CheckError("Duolingo returned multiple new contact matches; use a fresh throwaway session")
        if new:
            return await _duo_full_profile(http, new[0], headers), first and not before
        if attempt < DUOLINGO_POLLS - 1:
            await asyncio.sleep(DUOLINGO_POLL_WAIT)
    return None, first and not before


async def _duo_associations(http: BrowserClient, headers: dict) -> dict[int, dict]:
    """The accounts matched to a synced contact (``/contacts/associations``, direct matches only),
    by id -> the association entry. This updates right after an upload, unlike recommendations."""
    response = await http.get(DUOLINGO_ASSOC, headers=headers)
    _duo_expired(response)
    try:
        items = json.loads(response.text)["associations"]
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "Duolingo") from None
    if not isinstance(items, list):
        raise _unexpected(response, "Duolingo")
    out = {}
    for a in items:
        if isinstance(a, dict) and a.get("is_direct_match") and a.get("user_id") is not None:
            out[int(a["user_id"])] = a
    return out


async def _duo_full_profile(http: BrowserClient, assoc: dict, headers: dict) -> dict:
    """The matched account's public profile (XP, streak, courses, join date), merged over the names
    and picture the association already gives. The association alone is enough if the fetch fails."""
    prof = {"id": assoc.get("user_id"), "username": assoc.get("user_name"),
            "name": assoc.get("display_name"), "picture": assoc.get("picture")}
    try:
        response = await http.get(DUOLINGO_USER.format(id=quote(str(assoc.get("user_id")))), headers=headers)
        if response.status_code == 200:
            full = json.loads(response.text)
            if isinstance(full, dict):
                prof.update({k: v for k, v in full.items() if v not in (None, "", [])})
    except (ValueError, RequestError, RequestTimeout):
        pass
    return prof


async def duolingo(identifier: str, http: BrowserClient, *, phone: bool = False) -> Answer:
    """Email and phone lookups share matching, caches, sessions and automatic provisioning."""
    async with _contact_sync_lock("duolingo"):
        return await _duolingo_contact(identifier, http, phone=phone)


async def _duolingo_contact(identifier: str, http: BrowserClient, *, phone: bool) -> Answer:
    """The Duolingo account an email or phone belongs to: the identifier is uploaded as a
    contact (hashed as the app does) and an account that allows being found by its contacts shows up
    as a direct match on /contacts/associations, whose public profile (username, name, picture, XP,
    streak, courses) is read by its id.

    Sessions come from DUOLINGO_JWT (a pool of jwt_tokens the operator pastes) and from throwaway
    accounts the toolkit provisions for itself. A Duolingo account stops computing new contact matches
    once it has synced a lot (the already-synced matches are sticky and can't be removed), so sessions
    are rotated automatically: each lookup uses a live one, and a session is frozen (skipped from then
    on) when it misses an address that another live session then matches, or when it expires. When no
    live session is left the toolkit creates a fresh one on its own, so it keeps working hands-off.
    Duolingo may suggest a session's account to the owner in return, so these stay throwaways."""
    autocreate = str(get_setting("DUOLINGO_AUTOCREATE") or "").strip().lower() in ("1", "true", "yes", "on")
    pool = _duo_tokens() + _duo_auto_tokens()
    if not pool and not autocreate:
        return Answer(SKIPPED, "Needs a Duolingo session (Settings, Email accounts): paste a jwt_token, "
                               "or turn on auto-create to let the toolkit make its own throwaway accounts")
    kind = "number" if phone else "address"
    key = ("phone:" if phone else "") + _duo_hash(identifier)
    cached = _duo_cache_get(key)
    if cached is not None:
        if cached.get("notfound"):
            raise CheckError(f"Duolingo: this {kind} isn't findable by contacts")
        return _duo_profile(cached)
    _duo_used()          # once: the sessions made before it was kept count as used, never a new one
    frozen = _duo_frozen()
    live = [t for t in pool if _tok_id(t) not in frozen]
    missed: list = []            # (token, was_clean) for live sessions that didn't match this address

    async def resolve(token: str) -> Optional[Answer]:
        """Resolve on one session: on a match, freeze the live sessions that missed first (they were
        stale, since a healthy account matches a findable address) and return the profile."""
        try:
            prof, was_clean = await _duo_resolve_with(token, identifier, http, phone=phone)
        except CheckError as e:
            if str(e) == "expired":
                _duo_freeze(token)
                return None
            raise
        if prof:
            for stale, _ in missed:
                _duo_freeze(stale)
            _duo_cache_put(key, prof)
            return _duo_profile(prof)
        missed.append((token, was_clean))
        return None

    for token in live:
        answer = await resolve(token)
        if answer:
            return answer
    # a session that had synced nothing yet still saw no match means the address genuinely isn't findable
    if any(was_clean for _, was_clean in missed):
        _duo_cache_put(key, {"notfound": True})
        raise CheckError(f"Duolingo: this {kind} isn't findable by contacts (the account may have that "
                         "turned off, or there's no account for it)")
    # no live session resolved it (pool empty or every one stale)
    if not autocreate:
        raise CheckError("Duolingo didn't match it, and every session looks stale. Add a fresh throwaway "
                         "jwt_token in Settings, or turn on auto-create.")
    answer = await resolve(await _duo_provision(http))      # make a fresh account and try once more
    if answer:
        return answer
    _duo_cache_put(key, {"notfound": True})
    raise CheckError(f"Duolingo: this {kind} isn't findable by contacts")



GITLAB_API = "https://gitlab.com/api/v4"
GITLAB_PROFILE = (("Name", "name"), ("Pronouns", "pronouns"), ("Bio", "bio"), ("Location", "location"),
                  ("Job", "job_title"), ("Organization", "organization"), ("Website", "website_url"),
                  ("LinkedIn", "linkedin"), ("X (Twitter)", "twitter"), ("Discord", "discord"),
                  ("Mastodon", "mastodon"), ("GitHub", "github"), ("Followers", "followers"))


EXPLOIT = "https://forum.exploit.in"


def _altcha(challenge: dict[str, Any]) -> Optional[int]:
    """An ALTCHA proof of work (altcha.org): the number n, at most maxnumber, whose SHA-256 of salt + n is
    the challenge. A browser takes a second or so; so does this."""
    if str(challenge.get("algorithm", "SHA-256")).upper() != "SHA-256":
        return None
    salt, target = str(challenge.get("salt", "")), str(challenge.get("challenge", ""))
    for number in range(int(challenge.get("maxnumber") or 1_000_000) + 1):
        if hashlib.sha256(f"{salt}{number}".encode()).hexdigest() == target:
            return number
    return None


async def _exploit_challenge(http: BrowserClient) -> None:
    """Exploit.in's own CAPTCHA, an ALTCHA proof of work: solved here and posted as its page does, which
    leaves the pass (the captcha_custom cookie, for this IP) on the client."""
    page = EXPLOIT + "/challenge/?return=/"
    asked = await http.get(EXPLOIT + "/get-challenge", headers={"Accept": "application/json", "Referer": page})
    try:
        challenge = json.loads(asked.text)
    except ValueError:
        raise _unexpected(asked, "Exploit.in") from None
    started = time.time()
    number = await asyncio.to_thread(_altcha, challenge) if isinstance(challenge, dict) else None
    if number is None:
        raise CheckError("Exploit.in's CAPTCHA has changed: the check needs updating")
    solution = {"algorithm": challenge["algorithm"], "challenge": challenge["challenge"], "number": number,
                "salt": challenge["salt"], "signature": challenge.get("signature"),
                "took": int((time.time() - started) * 1000)}
    await http.request("POST", EXPLOIT + "/verify?return=%2F", headers={"Referer": page, "Origin": EXPLOIT},
                       data={"return": "/", "company": "", "altcha": base64.b64encode(json.dumps(solution).encode()).decode()})


async def exploit_in(email: str, http: BrowserClient) -> Answer:
    """Exploit.in's registration page checks the address as it's typed (Invision's emailExists). Every page
    is behind the forum's own CAPTCHA, a proof of work, which the check solves first."""
    csrf = None
    for attempt in range(2):
        page = await http.get(EXPLOIT + "/register/")
        csrf = re.search(r'csrfKey["\']?\s*[:=]\s*["\']([0-9a-f]{32})', page.text or "")
        if csrf or attempt:
            break
        await _exploit_challenge(http)
    if not csrf:
        raise CheckError("Exploit.in didn't take the solved CAPTCHA")
    # the address encoded twice, as the page's script sends it (the forum decodes it once more)
    asked = await http.get(f"{EXPLOIT}/?app=core&module=system&controller=ajax&do=emailExists"
                           f"&csrfKey={csrf.group(1)}&input={quote(quote(email, safe=''), safe='')}",
                           headers={"X-Requested-With": "XMLHttpRequest", "Referer": EXPLOIT + "/register/"})
    try:
        answer = json.loads(asked.text)
    except ValueError:
        raise _unexpected(asked, "Exploit.in") from None
    if not isinstance(answer, dict):
        raise _unexpected(asked, "Exploit.in")
    if answer.get("result") == "ok":
        return Answer(NOT_REGISTERED)
    message = re.sub(r"<[^>]+>", "", str(answer.get("message") or "")).strip()
    # Invision's own words for a taken address ("That email address is in use by another member")
    if answer.get("result") == "fail" and re.search(r"in use|используется", message, re.I):
        return Answer(REGISTERED)
    # a banned address or domain (throwaway mail services, example.com) can't tell
    raise CheckError(f"Exploit.in says: {message[:200]}" if message else "Exploit.in gave no answer")


async def gitlab(email: str, http: BrowserClient) -> Answer:
    """With the operator's GitLab token (GITLAB_TOKEN, a basic token with read_user), the account
    that shows the address as its public email: GitLab's user search matches the whole address
    there (a private one isn't found), then the account's public profile."""
    token = _bearer(get_setting("GITLAB_TOKEN"))
    if not token:
        return Answer(SKIPPED, "Needs a GitLab token (Settings, Email accounts)")
    headers = {"PRIVATE-TOKEN": token, "Accept": "application/json"}

    async def get(path: str) -> Any:
        response = await http.get(GITLAB_API + path, headers=headers)
        if response.status_code in (401, 403):
            raise CheckError("GitLab refused the token: make a basic one with the read_user scope "
                             "and put it in GITLAB_TOKEN in Settings")
        if response.status_code == 429:
            raise CheckError("Rate limited by GitLab - try again in a minute")
        if response.status_code != 200:
            raise _unexpected(response, "GitLab")
        try:
            return json.loads(response.content)
        except ValueError:
            raise _unexpected(response, "GitLab") from None

    wanted = email.strip().lower()
    found = await get("/users?per_page=5&search=" + quote(wanted, safe="@"))
    user = None
    for item in (found if isinstance(found, list) else [])[:3]:
        if not isinstance(item, dict) or not str(item.get("id") or "").isdigit():
            continue
        candidate = await get(f"/users/{item['id']}")
        # the search also matches names; the profile's public email says it is this address
        if isinstance(candidate, dict) and str(candidate.get("public_email") or "").strip().lower() == wanted:
            user = candidate
            break
    if not user:
        # GitLab keeps addresses private unless the owner shows one on the profile
        return Answer(NOT_REGISTERED, "No account shows it as its public email (a private one can't be found)")
    picture = str(user.get("avatar_url") or "")
    if "gravatar.com" in picture and "d=identicon" in picture:      # a pattern GitLab draws, not a photo
        picture = ""
    details: dict[str, Any] = {"Username": user.get("username"), "Picture": picture or None}
    details.update({label: user.get(key) for label, key in GITLAB_PROFILE})
    details.update({"Joined": _as_date(user.get("created_at")), "User ID": user.get("id"),
                    "State": user.get("state") if user.get("state") not in (None, "active") else None,
                    "Bot": True if user.get("bot") else None})
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {}, 0)},
                  url=user.get("web_url") or f"https://gitlab.com/{quote(str(user.get('username')))}")

# Stripe's payment form asks this when an address is typed (Stripe.js, Stripe's Android SDK), with a
# merchant's public key: Substack's, from its homepage. Any live key works; when Stripe refuses it, the
# check says so and needs a new one from a site's pages.
STRIPE_LINK_KEY = "pk_live_51QfnARLDSWi1i85FBpvw6YxfQHljOpWXw8IKi5qFWEzvW8HvoD8cqTulR9UWguYbYweLvA16P7LN6WZsGdZKrNkE00uGbFaOE3"
# what a lookup answer holds that opens the account or is about the request, never kept
STRIPE_LINK_SECRET = {"client_secret", "auth_session_client_secret", "link_session_key", "publishable_key",
                      "downscoped_client_secret", "downscoped_link_session_key", "mobile_fallback_webview_params",
                      "link_auth_intent", "experiments", "verification_sessions", "error_message", "exists",
                      "consumer_session", "sms_outage_message", "suggested_email", "settings", "link_modal_settings"}
# the ways a Link account can be signed in to, in words; the others (PHONE_MATCH, SNA, ...) are Stripe's own steps
STRIPE_LINK_FACTORS = {"SMS": "SMS code", "EMAIL": "email code", "PASSKEY": "passkey", "WEBAUTHN": "passkey"}


def _stripe_link_items(items: Any) -> list[str]:
    """Saved cards or addresses as Stripe shows them (masked): each item's plain values."""
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            values = [str(v) for k, v in item.items()
                      if k not in ("id", "object") and isinstance(v, (str, int, float)) and not isinstance(v, bool) and v != ""]
            values += [str(v) for inner in item.values() if isinstance(inner, dict)
                       for v in inner.values() if isinstance(v, (str, int)) and not isinstance(v, bool) and v != ""]
            if values:
                out.append(", ".join(values))
        elif isinstance(item, str) and item:
            out.append(item)
    return out


def _stripe_link_details(data: dict) -> dict:
    session, pay, settings = ({**v} if isinstance(v := data.get(key), dict) else {}
                              for key in ("consumer_session", "displayable_payment_details", "settings"))
    avatar = data.get("avatar")
    if isinstance(avatar, dict):
        avatar = next((v for v in avatar.values() if isinstance(v, str) and v.startswith("https://")), None)
    factors = [STRIPE_LINK_FACTORS[f["type"]] for f in session.get("available_verification_factors") or []
               if isinstance(f, dict) and f.get("type") in STRIPE_LINK_FACTORS and not f.get("temporarily_disabled")]
    if settings.get("has_passkey") and "passkey" not in factors:
        factors.append("passkey")
    brand, last4 = pay.get("default_card_brand"), pay.get("last_4")
    brand = None if str(brand).upper() in ("BRAND_INVALID", "UNKNOWN", "NONE") else brand
    partners = [p.get("name") or p.get("display_name") or p.get("id") if isinstance(p, dict) else p
                for p in data.get("available_partner_accounts") or []]
    details = {
        "Picture": avatar if isinstance(avatar, str) else None,
        "Account ID": data.get("account_id"),
        # +4**********74: the first digit of the country code and the number's length
        "Phone": session.get("unredacted_phone_number") or session.get("redacted_phone_number")
                 or session.get("redacted_formatted_phone_number"),
        "Phone country": session.get("phone_number_country"),
        "Default payment": " ".join(str(v) for v in (brand, f"•••• {last4}" if last4 else None) if v) or None,
        "Default payment type": pay.get("default_payment_type"),
        "Saved payment methods": pay.get("number_of_saved_payment_details"),
        "Saved cards": _stripe_link_items(data.get("redacted_payment_details")),
        "Shipping addresses": _stripe_link_items(data.get("shipping_addresses")),
        "Signs in with": factors,
        "Opted out of SMS": True if settings.get("is_opted_out_of_sms") else None,
        "Link balance": data.get("onboarded_to_balance"),
        "Partner accounts": [p for p in partners if p],
        "Brand": {"onelink": "Onelink"}.get(str(data.get("link_brand") or session.get("link_brand"))),
    }
    # anything else Stripe adds to the answer, so it is seen before the check knows it
    known = {"account_id", "avatar", "displayable_payment_details", "available_partner_accounts",
             "onboarded_to_balance", "link_brand", "redacted_payment_details", "shipping_addresses"}
    for where, fields in ((data, known | STRIPE_LINK_SECRET), (session, {
            "email_address", "unredacted_phone_number", "redacted_formatted_phone_number", "redacted_phone_number",
            "phone_number_country", "support_payment_details_types", "available_verification_factors", "link_brand",
            "current_authentication_level", "minimum_authentication_level", "email_otp_requires_additional_info",
            *STRIPE_LINK_SECRET})):
        for key, value in where.items():
            if key not in fields and isinstance(value, (str, int, float, bool)):
                details.setdefault(key.replace("_", " ").capitalize(), value)
    return {k: v for k, v in details.items() if v not in (None, "", [], {})}


async def stripe_link(email: str, http: BrowserClient) -> Answer:
    """Link, Stripe's saved-payment wallet: only the lookup Stripe's payment form makes when an
    address is typed. The one-time code that follows on a checkout is another call
    (consumers/sessions/start_verification), never made here; so is the phone-number login, the
    only one that shows a masked email."""
    response = await http.request(
        "POST", "https://api.stripe.com/v1/consumers/sessions/lookup",
        data={"email_address": email.strip().lower(), "request_surface": "web_link_authentication_in_payment_element",
              "session_id": str(uuid.uuid4()), "do_not_log_consumer_funnel_event": "true", "key": STRIPE_LINK_KEY},
        headers={"Origin": "https://js.stripe.com", "Referer": "https://js.stripe.com/"})
    try:
        data = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Stripe") from None
    if not isinstance(data, dict):
        raise _unexpected(response, "Stripe")
    exists = data.get("exists")
    if exists in (True, "true"):
        return Answer(REGISTERED, details=_stripe_link_details(data))
    if exists in (False, "false"):
        return Answer(NOT_REGISTERED)
    error = data.get("error")
    if isinstance(error, dict) and error.get("message"):
        raise CheckError("Stripe says: " + str(error["message"])[:200])
    raise _unexpected(response, "Stripe")


# What login.live.com's own sign-in page sends when an address is typed (its GetCredentialType),
# with everything that could reach the owner off: no Authenticator push, no passkey prompt, no
# one-time code. That answer says how the account signs in.
MS_LOGIN_PAGE = "https://login.live.com/login.srf"
MS_SILENT = {"isOtherIdpSupported": True, "checkPhones": False, "isRemoteNGCSupported": False,
             "isCookieBannerShown": False, "isFidoSupported": False, "forceotclogin": False,
             "otclogindisallowed": True, "noPaOtcDisallowed": True, "isExternalFederationDisallowed": False,
             "isRemoteConnectSupported": False, "federationFlags": 3, "isSignup": False, "isReactLoginRequest": True}
MS_FEDERATED = {"HasGitHubFed": "GitHub", "HasGoogleFed": "Google", "HasLinkedInFed": "LinkedIn",
                "HasAppleFed": "Apple", "HasFacebookFed": "Facebook"}
MS_PROOF_EMAIL, MS_PROOF_PHONE = {1, 2}, {3}       # Email, AltEmail; SMS (the page's own numbers)


async def ms_credential_type(http: BrowserClient, username: str, codes: bool = False, phone: bool = False) -> dict:
    """login.live.com's whole answer for a username; ``phone``: the username is a phone number
    (+ and digits), which the page asks with checkPhones on."""
    page = (await http.get(MS_LOGIN_PAGE)).text
    url = re.search(r'urlGetCredentialType":"([^"]+)"', page)
    token = re.search(r'name=\\"PPFT\\"[^>]*value=\\"([^"\\]+)', page)
    uaid = re.search(r"uaid=([0-9a-f]{32})", url.group(1)) if url else None
    if not (url and token and uaid):
        raise CheckError("Microsoft's sign-in page changed: the check needs updating")
    body = {**MS_SILENT, "checkPhones": phone, "username": username, "uaid": uaid.group(1),
            "flowToken": token.group(1)}
    if codes:
        body.update(otclogindisallowed=False, noPaOtcDisallowed=False)
    r = await http.request("POST", json.loads(f'"{url.group(1)}"'), json=body,
                           headers={"Origin": "https://login.live.com", "Referer": MS_LOGIN_PAGE,
                                    "hpgid": "33", "hpgact": "0", "client-request-id": uaid.group(1)})
    d = json.loads(r.text) if r.status_code == 200 and r.text.lstrip().startswith("{") else None
    if not isinstance(d, dict):
        raise _unexpected(r, "Microsoft")
    return d


async def _ms_credentials(http: BrowserClient, email: str, codes: bool) -> dict:
    credentials = (await ms_credential_type(http, email, codes)).get("Credentials")
    return credentials if isinstance(credentials, dict) else {}


def ms_sign_in_ways(credentials: dict) -> list[str]:
    """How an account signs in, from the silent answer's Credentials."""
    ways = [name for flag, name in (("HasPassword", "password"), ("HasRemoteNGC", "authenticator app"),
                                    ("HasFido", "passkey")) if credentials.get(flag)]
    return ways + [name for flag, name in MS_FEDERATED.items() if credentials.get(flag)]


async def microsoft_details(email: str, http: BrowserClient) -> dict:
    """How a Microsoft account signs in, from the sign-in page's own question, and its sign-in
    addresses and phones as Microsoft shows them (masked) to whoever types the address.

    Those only come in the answer that also lets Microsoft send a one-time code by itself, which
    it does for an account without a password. So it is asked only of an account that has a
    password (the first, silent answer says so), where Microsoft waits for the user to ask for a
    code (OTCNotAutoSent)."""
    silent = await _ms_credentials(http, email, codes=False)
    if not silent:
        return {}
    ways = ms_sign_in_ways(silent)
    details: dict[str, Any] = {"Signs in with": ways}
    if silent.get("IsPasswordDisabled") or not silent.get("HasPassword"):
        details["Passwordless"] = True
        details["Sign-in addresses"] = "Not read: Microsoft would send this account a code"
        return details
    shown = await _ms_credentials(http, email, codes=True)
    proofs = [p for p in shown.get("OtcLoginEligibleProofs") or [] if isinstance(p, dict) and p.get("display")]
    if any(p.get("otcSent") for p in proofs):
        logger.warning("Microsoft says it sent a sign-in code for an address the Microsoft check looked up")
        details["Code sent"] = "Microsoft says it sent the owner a sign-in code"
    details["Sign-in addresses"] = [str(p["display"]) for p in proofs if p.get("type") in MS_PROOF_EMAIL
                                    and str(p["display"]).lower() != email.lower()]
    details["Phones"] = [str(p["display"]) for p in proofs if p.get("type") in MS_PROOF_PHONE]
    if shown.get("HasPhone") and not details["Phones"]:
        details["Has a phone"] = True
    if proofs:
        details["Signs in with"] = [*ways, "one-time code"]
    return details


# AliExpress's login identifier step (the call its page makes when an address is typed and
# Continue is pressed), which says whether the account exists. The code that follows is a
# separate call (preCheckAndSendCode), never made here. The mtop gateway signs each request with
# md5 over a token from a cookie it hands out first, so this can't be a YAML check.
ALI_APP_KEY = "24815441"
ALI_API = "mtop.aliexpress.account.login.nextprocedureaction.get"


async def aliexpress(email: str, http: BrowserClient) -> Answer:
    """Whether an address has an AliExpress account, from its login's "next step" call: the
    account exists when AliExpress would log in, and doesn't when it would register. No profile;
    the code AliExpress sends on an existing account is a separate call, never made here."""
    await http.get("https://login.aliexpress.com/")
    data = json.dumps({"passport": email.strip()}, separators=(",", ":"))
    response = step = None
    for _ in range(3):                                        # the first call seeds _m_h5_tk, then it works
        tk = (http.cookie("_m_h5_tk") or "").split("_")[0]
        t = str(int(time.time() * 1000))
        sign = hashlib.md5(f"{tk}&{t}&{ALI_APP_KEY}&{data}".encode()).hexdigest()
        url = (f"https://acs.aliexpress.com/h5/{ALI_API.lower()}/1.0/?jsv=2.5.1&appKey={ALI_APP_KEY}"
               f"&t={t}&sign={sign}&v=1.0&api={ALI_API}&type=originaljson&dataType=json")
        response = await http.request("POST", url, data={"data": data},
                                      headers={"Origin": "https://login.aliexpress.com",
                                               "Referer": "https://login.aliexpress.com/"})
        try:
            answer = json.loads(response.content)
        except ValueError:
            raise _unexpected(response, "AliExpress") from None
        answer = answer if isinstance(answer, dict) else {}
        ret = str((answer.get("ret") or [""])[0])
        if "FAIL_SYS_TOKEN" in ret:                           # token empty or expired: retry with the new cookie
            continue
        step = (answer.get("data") or {}).get("returnObject")
        break
    if step == "LOGIN":
        return Answer(REGISTERED)
    if step == "REGISTER":
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "AliExpress") if response else CheckError("AliExpress did not answer")


# The booking page's customer lookup, a PageMethods proxy: it answers the whole customer profile
# (name, cell, city, photo) for a known address and null for an unknown one, with no session. The
# sign-up's plain availability check (CheckUserNameAvailabilityWithEmail, "d" 1/0) gives only yes/no.
VAGARO_LOOKUP = ("https://www.vagaro.com/WebServices/MySampleService.asmx/"
                 "PageMethodsProxyJson?token=CheckUserExistsByEmailID")


def _vagaro_field(page: str, name: str) -> Optional[str]:
    match = (re.search(rf'id="{name}"[^>]*value="([^"]*)"', page)
             or re.search(rf'value="([^"]*)"[^>]*id="{name}"', page))
    return match.group(1) if match else None


def _vagaro_profile(prof: dict) -> Answer:
    """The customer's masked-nothing profile from a lookup hit (Vagaro returns it in full)."""
    photo, cdn = str(prof.get("Photo") or ""), str(prof.get("CDNUrl") or "")
    picture = (cdn + photo) if photo else None
    phone = next((str(prof[k]) for k in ("Cell", "DayPhone", "NightPhone") if prof.get(k)), None)
    details = {"Name": " ".join(p for p in (prof.get("FirstName"), prof.get("LastName")) if p) or None,
               "Phone": phone, "City": prof.get("City"), "Picture": picture,
               "User ID": prof.get("UserID")}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def vagaro(email: str, http: BrowserClient) -> Answer:
    """The Vagaro account an address belongs to, from the customer lookup its booking page makes: a
    found account's name, cell, city and photo come back (nothing is sent), null for none. Its web
    services want the page's AES key and IV (K, I) and the IV encrypted with them (Val), as the
    page's script sends."""
    page = (await http.get("https://www.vagaro.com/")).text
    key, iv = _vagaro_field(page, "hdnAESKey"), _vagaro_field(page, "hdnAESIV")
    if not key or not iv:
        raise CheckError("Vagaro's page no longer hands out what the check needs: the check needs updating")
    try:
        sealed = pyaes.Encrypter(pyaes.AESModeOfOperationCBC(base64.b64decode(key), iv=base64.b64decode(iv)))
        val = base64.b64encode(sealed.feed(iv.encode()) + sealed.feed()).decode()
    except ValueError:
        raise CheckError("Vagaro's page key changed shape: the check needs updating") from None
    inner = json.dumps({"objEntity": {"EmailId": email.strip(), "ParentPage": "onlineappointment"}})
    body = json.dumps({"Data": inner, "Token": "CheckUserExistsByEmailID"})
    response = await http.request("POST", VAGARO_LOOKUP, data=body,
                                  headers={"K": key, "I": iv, "Val": val, "X-Requested-With": "XMLHttpRequest",
                                           "Content-Type": "application/json; charset=utf-8",
                                           "Origin": "https://www.vagaro.com", "Referer": "https://www.vagaro.com/"})
    try:
        said = json.loads(response.content).get("d")
    except (ValueError, AttributeError):
        raise _unexpected(response, "Vagaro") from None
    if isinstance(said, dict):
        return _vagaro_profile(said)
    if said is None:
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "Vagaro")


# npm's public registry search: it finds people who publish packages, by matching the address in a
# package's publisher/maintainer/author email. A "found" means they publish on npm; no match can't
# tell (an account with no packages, or one ranked past the page, is invisible), so never
# "not registered" on a miss.
def _npm_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _npm_people(package: dict) -> list[dict]:
    """Everyone named on a package who has an e-mail: publisher, approver, author, maintainers."""
    publisher = _npm_dict(package.get("publisher"))
    people = [publisher, _npm_dict(publisher.get("approver")), _npm_dict(package.get("author"))]
    people += [_npm_dict(m) for m in package.get("maintainers") or []]
    return [p for p in people if isinstance(p.get("email"), str)]


async def npm(email: str, http: BrowserClient) -> Answer:
    """The npm account that publishes under the address: its username, name and the packages and
    repository tied to it. npm's registry has no e-mail lookup, so this searches and keeps only
    the packages where the address is the publisher's, a maintainer's or the author's e-mail, and
    only the username/name that go with that e-mail (not a co-maintainer's)."""
    wanted = email.strip().lower()
    response = await http.get('https://registry.npmjs.org/-/v1/search?size=250&text="' + quote(wanted) + '"')
    if response.status_code != 200:
        raise _unexpected(response, "npm")
    try:
        objects = json.loads(response.content).get("objects") or []
    except (ValueError, AttributeError):
        raise _unexpected(response, "npm") from None
    usernames: list[str] = []
    names: list[str] = []
    repos: list[str] = []
    packages: list[str] = []
    for obj in objects:
        package = _npm_dict(obj.get("package") if isinstance(obj, dict) else None)
        ours = [p for p in _npm_people(package) if p["email"].lower() == wanted]
        if not ours:
            continue
        packages.append(str(package.get("name") or ""))
        for person in ours:
            if person.get("username") and str(person["username"]) not in usernames:
                usernames.append(str(person["username"]))
            if person.get("name") and str(person["name"]) not in names:
                names.append(str(person["name"]))
        repo = _npm_dict(package.get("links")).get("repository")
        if repo and str(repo) not in repos:
            repos.append(str(repo))
    if not packages:
        return Answer(NOT_REGISTERED)
    details = {"Username": usernames[0] if usernames else None, "Other accounts": usernames[1:4] or None,
               "Name": names[0] if names else None, "Repository": repos[0] if repos else None,
               "Packages": [p for p in packages if p][:8] or None, "Package count": len(packages)}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url=f"https://www.npmjs.com/~{quote(usernames[0])}" if usernames else None)


async def microsoft(email: str, http: BrowserClient) -> Answer:
    if not await mailbox_service.microsoft_account(email, http):
        return Answer(NOT_REGISTERED)
    try:
        # its own client: the page's cookies and its token go with the question, from one address
        if isinstance(http, BrowserClient):
            async with BrowserClient(timeout=15, sticky=True) as own:
                details = await microsoft_details(email, own)
        else:
            details = await microsoft_details(email, http)
    except (CheckError, RequestError, ValueError) as e:
        details = {"Sign-in details": f"Couldn't read them ({e})"}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def google(email: str, http: BrowserClient) -> Answer:
    """With the operator's GHunt session, only once allowed (as Email finder's Gmail check)."""
    result = await mailbox_service.google_account(email)
    if result.status == mailbox_service.SKIPPED:
        return Answer(SKIPPED, result.reason)
    if result.status == mailbox_service.FOUND:
        gaia = (result.details or {}).get("gaia_id")
        return Answer(REGISTERED, details={"Gaia ID": gaia} if gaia else {})
    return Answer(NOT_REGISTERED)


# SiriusXM's sign-in identifier step. The site mints an anonymous session with no login (register a
# throwaway device, then open an anonymous session), then GETs identities/status for the typed handle
# (an email or a phone): a known account comes back with its masked recovery email and phone and how it
# signs in, an unknown one is 404. The code it can send is a separate call (the OTP step), never made.
# care.siriusxm.com is behind Imperva, but this runs on the open edge gateway (api.edge-gateway...).
# Sam's Club sign-in "login options" (Walmart's identity GraphQL): typing an address and pressing
# Continue asks GetLoginOptions, which names how the account signs in and shows its masked phone,
# masked email and first/last name before any factor is chosen. A warm-up GET picks up the site's
# bot cookies; the pass code it can send is a later, separate call, never made. identity.samsclub.com
# is behind PerimeterX, which turns down the residential pool, so this runs on the operator's own
# connection (direct). Email only: a phone handle comes back CREATE_BLOCK even for a real number.
SAMS_GQL = "https://identity.samsclub.com/orchestra/idp/graphql"
SAMS_TRIES = 3
SAMS_CLIENT = "257922ea-a4b8-4342-a251-e76744be5d6d"
SAMS_LOGIN = ("https://identity.samsclub.com/account/login?client_id=" + SAMS_CLIENT +
              "&redirect_uri=https%3A%2F%2Fwww.samsclub.com%2Faccount%2FverifyToken"
              "&scope=openid+email+offline_access&tenant_id=gj9b60&state=%2F")
SAMS_QUERY = (
    'query GetLoginOptions($input:UserOptionsInput!){getLoginOptions(input:$input){loginOptions{...LoginOption'
    'sFragment}ssoOptions{...SsoOptionsFragment}canUseEmailOTP phoneCollectionRequired consentCollectionRequir'
    'ed authCode countrySwitchState errors{...LoginOptionsErrorFragment}}}fragment SsoOptionsFragment on SsoOp'
    'tionsResult{clientId callbackUrl scope state nonce challenge prompt wasConsentCaptured}fragment LoginOpti'
    'onsFragment on LoginOptions{loginId loginIdType emailId phoneNumber{number countryCode isoCountryCode}can'
    'UsePassword canUsePhoneOTP canUseEmailOTP loginPhoneLastFour maskedPhoneNumberDetails{loginPhoneLastFour '
    'countryCode isoCountryCode}loginMaskedEmailId signInPreference loginPreference lastLoginPreference hasRem'
    'ainingFactors secondFactor isPhoneConnected otherAccountsWithPhone hasPasskeyOnProfile accountDomain resi'
    'dencyRegion{residencyCountryCode residencyRegionCode}isIdentityMergeRequired consentRequired requiresToke'
    'nBasedPasswordSetup supportedOtpChannels restrictionReason prefillData{birthDate maskedBirthDate emailId '
    'firstName lastName}}fragment LoginOptionsErrorFragment on IdentityLoginOptionsError{code message version}'
)
SAMS_HEADERS = {"Accept": "application/json", "Content-Type": "application/json",
                "Origin": "https://identity.samsclub.com", "Referer": SAMS_LOGIN, "tenant-id": "gj9b60",
                "x-o-bu": "SAMS-US", "x-o-mart": "B2C", "x-o-platform": "rweb", "x-o-segment": "oaoh",
                "x-o-ccm": "server", "x-apollo-operation-name": "GetLoginOptions",
                "x-o-gql-query": "query GetLoginOptions", "WM_MP": "true", "WM_PAGE_URL": SAMS_LOGIN}


def _sams_blocked(r: BrowserResponse) -> bool:
    """A PerimeterX interstitial in place of the answer (status or the px JSON body)."""
    if r.status_code in (403, 412, 429):
        return True
    head = r.content[:400].lower()
    return any(m in head for m in (b'"appid"', b'"redirecturl"', b'_px', b'perimeterx', b'px-captcha'))


async def samsclub(email: str, http: BrowserClient) -> Answer:
    """Whether a Sam's Club account signs in with the address, with its masked phone, masked email,
    name and how it signs in, from the login page's own GetLoginOptions step. Nothing is sent.
    PerimeterX fronts the site, so each try warms up the page first and a block is retried."""
    variables = {"input": {"loginId": email.strip(), "loginIdType": "EMAIL", "ssoOptions": {
        "wasConsentCaptured": True, "callbackUrl": "https://www.samsclub.com/account/verifyToken",
        "clientId": SAMS_CLIENT, "scope": "openid email offline_access", "state": "/"}}}
    r = None
    for attempt in range(SAMS_TRIES):
        await http.get(SAMS_LOGIN)       # the site's bot cookies, as its page does before the call
        r = await http.request("POST", SAMS_GQL, json={"query": SAMS_QUERY, "variables": variables},
                               headers=SAMS_HEADERS)
        if not _sams_blocked(r):
            break
        if attempt < SAMS_TRIES - 1:
            await _pause(1.5 * (attempt + 1))
    else:
        raise CheckError("Sam's Club's bot check (PerimeterX) turned this connection down - try again")
    try:
        data = json.loads(r.content)
    except ValueError:
        raise _unexpected(r, "Sam's Club") from None
    options = (((data or {}).get("data") or {}).get("getLoginOptions") or {}).get("loginOptions")
    if r.status_code != 200 or not isinstance(data, dict) or ("data" not in data):
        raise _unexpected(r, "Sam's Club")
    if not isinstance(options, dict) or options.get("loginPreference") == "CREATE_BLOCK" \
            or options.get("signInPreference") == "CREATE":
        return Answer(NOT_REGISTERED)
    ways = (["password"] if options.get("canUsePassword") else []) \
        + (["phone code"] if options.get("canUsePhoneOTP") else []) \
        + (["email code"] if options.get("canUseEmailOTP") else []) \
        + (["passkey"] if options.get("hasPasskeyOnProfile") else [])
    last4 = options.get("loginPhoneLastFour") or (options.get("maskedPhoneNumberDetails") or {}).get("loginPhoneLastFour")
    prefill = options.get("prefillData") if isinstance(options.get("prefillData"), dict) else {}
    name = " ".join(str(prefill.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
    details = {"Name": name or None, "Phone (masked)": ("\u2022\u2022\u2022\u2022 " + str(last4)) if last4 else None,
               "Email (masked)": options.get("loginMaskedEmailId"), "Signs in with": ways}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


SXM_GATEWAY = "https://api.edge-gateway.siriusxm.com"
SXM_HEADERS = {"x-sxm-platform": "browser", "x-sxm-tenant": "sxm", "x-sxm-clock": "[0,2]",
               "Accept": "application/json; charset=utf-8", "Origin": "https://www.siriusxm.com",
               "Referer": "https://www.siriusxm.com/"}
SXM_DEVICE = {"devicePlatform": "web-desktop", "grantVersion": "v2", "deviceAttributes": {"browser": {
    "app": "web-commerce", "appVersion": "1.0", "browser": "Chrome", "browserVersion": "131.0.0.0",
    "userAgent": "Mozilla/5.0"}}}


async def _sxm_token(http: BrowserClient) -> str:
    """An anonymous SiriusXM session token: register a device (no auth), then open an anonymous
    session with the device grant. Neither call carries or creates a person's account."""
    dev = await http.request("POST", f"{SXM_GATEWAY}/device/v1/devices", json=SXM_DEVICE,
                             headers={**SXM_HEADERS, "Content-Type": "application/json; charset=UTF-8"})
    grant = json.loads(dev.content).get("grant") if dev.content.strip()[:1] == b"{" else None
    if not grant:
        raise _unexpected(dev, "SiriusXM")
    anon = await http.request("POST", f"{SXM_GATEWAY}/session/v1/sessions/anonymous",
                              headers={**SXM_HEADERS, "Authorization": f"Bearer {grant}"})
    token = json.loads(anon.content).get("accessToken") if anon.content.strip()[:1] == b"{" else None
    if not token:
        raise _unexpected(anon, "SiriusXM")
    return str(token)


async def siriusxm_status(handle: str, http: BrowserClient) -> Answer:
    """Whether a SiriusXM account signs in with this handle (email or phone), with the masked
    recovery email and phone and how it signs in. Used by Email accounts and Phone accounts."""
    token = await _sxm_token(http)
    r = await http.request("GET", f"{SXM_GATEWAY}/identity/v1/identities/status?handle={quote(handle.strip())}",
                           headers={**SXM_HEADERS, "Authorization": f"Bearer {token}"})
    try:
        data = json.loads(r.content)
    except ValueError:
        raise _unexpected(r, "SiriusXM") from None
    if r.status_code == 404 and str((data or {}).get("code", "")).endswith("identityDoesNotExist"):
        return Answer(NOT_REGISTERED)
    if r.status_code != 200 or not isinstance(data, dict) or not data.get("identityId"):
        raise _unexpected(r, "SiriusXM")
    options = data.get("contactOptions") if isinstance(data.get("contactOptions"), list) else []
    masked = {str(o.get("type")): str(o.get("maskedValue") or "") for o in options if isinstance(o, dict)}
    ways = (["password"] if data.get("hasPassword") else []) + (["passkey"] if data.get("hasPasskey") else []) \
        + (["email code"] if masked.get("EMAIL") else []) + (["phone code"] if masked.get("PHONE") else [])
    details = {"Email (masked)": masked.get("EMAIL"), "Phone (masked)": masked.get("PHONE"),
               "Signs in with": ways}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def siriusxm(email: str, http: BrowserClient) -> Answer:
    return await siriusxm_status(email, http)


YAHOO_DOMAINS = {"yahoo.com": mailbox_service.check_yahoo, "aol.com": mailbox_service.check_aol}


async def yahoo(email: str, http: BrowserClient) -> Answer:
    """Email finder's question (is this ID free at the sign-up?), for Yahoo's and AOL's own addresses.

    Their sign-in can't be asked instead: it answers the same for every outside address and every
    phone number, and the page it goes on to may message the account's owner."""
    local, _, domain = email.strip().lower().rpartition("@")
    ask = YAHOO_DOMAINS.get(domain)
    if not ask:
        return Answer(SKIPPED, "Only for addresses at " + ", ".join(YAHOO_DOMAINS))
    [result] = await ask(local, http)
    if result.status == mailbox_service.FOUND:
        return Answer(REGISTERED)
    if result.status == mailbox_service.NOT_FOUND:
        return Answer(NOT_REGISTERED)
    return Answer(SKIPPED if result.status == mailbox_service.SKIPPED else ERROR, result.reason)


# Upwork's sign-up page checks whether an address is already taken with its own GraphQL
# `{ email(email){ availability } }` (the call the form makes as you type) - login-less, no
# reCAPTCHA (that's only on the final submit). The site sits behind Cloudflare, so it goes
# through the Cloudflare solver: one session on the solved clearance fetches the sign-up page
# for a `visitor_signup_gql_token`, then posts the query with it as the bearer.
UPWORK_SIGNUP = "https://www.upwork.com/nx/signup/"
UPWORK_GQL = "https://www.upwork.com/api/graphql/v1"
UPWORK_PLAIN_TRIES = 3          # proxies tried without the solver before it is used


def _upwork_answer(availability: Any) -> Answer:
    if availability == "NOT_AVAILABLE":          # the address is taken: an account exists
        return Answer(REGISTERED, url="https://www.upwork.com/")
    if availability == "AVAILABLE":
        return Answer(NOT_REGISTERED)
    raise CheckError(f"Upwork gave an unexpected availability: {str(availability)[:40]}")


async def _upwork_plain(query: str, http: BrowserClient) -> Optional[Answer]:
    """The check without the solver, on the check's own sticky client: the sign-up page hands out the
    visitor token, then the query. None when Cloudflare challenged the page instead (no token)."""
    page = await http.get(UPWORK_SIGNUP)
    token = http.cookie("visitor_signup_gql_token")
    if not token or "just a moment" in page.text[:2000].lower():
        return None
    answer = await http.request("POST", UPWORK_GQL, json={"query": query}, headers={
        "Authorization": f"bearer {token}", "Content-Type": "application/json", "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest", "Origin": "https://www.upwork.com", "Referer": UPWORK_SIGNUP})
    try:
        return _upwork_answer(json.loads(answer.content)["data"]["email"]["availability"])
    except (ValueError, KeyError, TypeError):
        if "just a moment" in answer.text[:1500].lower():
            return None
        raise _unexpected(answer, "Upwork") from None


async def upwork(email: str, http: BrowserClient) -> Answer:
    """Whether an address has an Upwork account, from Upwork's sign-up email-availability
    check: `availability` NOT_AVAILABLE means the address is registered, AVAILABLE means it is free.
    Upwork is Cloudflare-fronted but usually lets a browser-like client straight in; the Cloudflare
    solver is only used when the page comes back as a challenge."""
    query = '{ email(email: ' + json.dumps(email) + ') { availability } }'
    plain = await _upwork_plain(query, http)
    # Cloudflare challenges some exits and not others: try two more proxies before the solver
    for _ in range(UPWORK_PLAIN_TRIES - 1 if plain is None and isinstance(http, BrowserClient) else 0):
        async with BrowserClient(timeout=15, sticky=True) as other:
            plain = await _upwork_plain(query, other)
        if plain is not None:
            break
    if plain is not None:
        return plain
    if not cloudflare_solver.configured():
        raise CheckError("Cloudflare challenged Upwork's sign-up page and the Cloudflare solver isn't set up "
                         "(CLOUDFLARE_SOLVER_BIN)")
    for attempt in (1, 2):
        cl = await cloudflare_solver.clearance(UPWORK_SIGNUP)
        base = {"User-Agent": cl.user_agent, "Cookie": cl.cookie}
        try:
            async with AsyncSession(impersonate="chrome") as session:
                await session.get(UPWORK_SIGNUP, headers=base, proxy=cl.proxy, timeout=25)
                token = None
                try:
                    token = session.cookies.get("visitor_signup_gql_token")
                except Exception:  # noqa: BLE001 - a missing cookie is handled below
                    token = None
                if not token:
                    cloudflare_solver.drop(UPWORK_SIGNUP)      # clearance aged out or was challenged
                    if attempt == 1:
                        continue
                    raise CheckError("Upwork's sign-up page couldn't be reached (no visitor token)")
                headers = {**base, "Authorization": f"bearer {token}", "Content-Type": "application/json",
                           "Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
                           "Origin": "https://www.upwork.com", "Referer": UPWORK_SIGNUP}
                answer = await session.post(UPWORK_GQL, headers=headers, json={"query": query},
                                            proxy=cl.proxy, timeout=25)
        except RequestException as e:
            raise CheckError(f"Upwork couldn't be reached: {str(e)[:120]}") from e
        try:
            availability = json.loads(answer.content)["data"]["email"]["availability"]
        except (ValueError, KeyError, TypeError):
            if "just a moment" in answer.text[:1500].lower() and attempt == 1:
                cloudflare_solver.drop(UPWORK_SIGNUP)
                continue
            raise _unexpected(answer, "Upwork") from None
        return _upwork_answer(availability)
    raise CheckError("Upwork couldn't be reached")


async def samsung(account: str, http: BrowserClient) -> Answer:
    try:
        result = await samsung_solver.lookup(account, http)
    except samsung_solver.Unavailable as error:
        return Answer(SKIPPED, str(error))
    return Answer(REGISTERED if result.registered else NOT_REGISTERED,
                  reason=result.warning, details=result.details)


DOORDASH_ORIGIN = "https://identity.doordash.com"
DOORDASH_CLIENT_ID = "1666519390426295040"  # public consumer-web OAuth client


async def doordash(email: str, http: BrowserClient) -> Answer:
    """The fresh, email-only lookup. No phone, password, login, OTP or response callback.

    The web client asks /v2/auth/guided/email for its next screen. email_phone
    requests the full phone number before verification; email_social lists providers.
    Sending/verifying codes is a later step, which this check never follows.
    """
    state = uuid.uuid4().hex
    query = {"client_id": DOORDASH_CLIENT_ID, "redirect_uri": "https://www.doordash.com/",
             "response_type": "code", "scope": "*", "state": state, "layout": "consumer_web"}
    page_url = DOORDASH_ORIGIN + "/auth?" + urlencode(query)
    page = await http.get(page_url)
    if page.status_code != 200:
        raise _unexpected(page, "DoorDash")
    match = re.search(r'window\.Configuration\s*=\s*JSON\.parse\(("(?:\\.|[^"\\])*")\)', page.text)
    try:
        config = json.loads(json.loads(match.group(1))) if match else None
    except (ValueError, TypeError):
        config = None
    expected = {"clientId": DOORDASH_CLIENT_ID, "redirectUri": query["redirect_uri"],
                "responseType": "code", "scope": "*", "clientState": state, "layout": "consumer_web"}
    if (not isinstance(config, dict) or any(config.get(k) != v for k, v in expected.items())
            or config.get("errors") or not isinstance(config.get("featureMap"), dict)
            or config["featureMap"].get("guided-login-flow") is not True):
        raise CheckError("DoorDash's email lookup page changed or was blocked")
    csrf = unquote(http.cookie("XSRF-TOKEN") or "")
    if not re.fullmatch(r"[!-~]{1,2048}", csrf):
        raise CheckError("DoorDash did not provide the lookup's session token")
    response = await http.request(
        "POST", DOORDASH_ORIGIN + "/v2/auth/guided/email",
        headers={"Accept": "application/json", "Content-Type": "application/json",
                 "Accept-Language": "en-US", "Origin": DOORDASH_ORIGIN, "Referer": page_url,
                 "X-XSRF-TOKEN": csrf},
        json={"client_id": DOORDASH_CLIENT_ID, "clientId": DOORDASH_CLIENT_ID,
              "layout": "consumer_web", "redirectUri": query["redirect_uri"], "responseType": "code",
              "scope": "*", "state": state, "username": email})
    if response.status_code != 200:
        raise _unexpected(response, "DoorDash")
    try:
        data = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "DoorDash") from None
    if not isinstance(data, dict):
        raise _unexpected(response, "DoorDash")
    if any(data.get(k) for k in ("codeSent", "smsSent", "emailSent", "otpSent", "verificationId",
                                 "resendAfter", "seamlessTargetUrl")):
        raise CheckError("DoorDash returned a verification step; lookup stopped")
    guide, user = data.get("guideType"), data.get("userInfo")
    if guide not in ("email_signup", "email_social", "email_phone", "emailPassword", "password"):
        raise CheckError("DoorDash returned an unfamiliar or verification step; lookup stopped")
    if (not isinstance(user, dict) or not isinstance(user.get("email"), str)
            or user["email"].casefold() != email.casefold()):
        raise CheckError("DoorDash returned an unexpected account answer")
    phone, providers = user.get("maskedPhoneNumber"), user.get("socialChannels")
    if guide == "email_signup":
        if phone or providers or user.get("isPhoneSignupUser"):
            raise CheckError("DoorDash returned conflicting account answers")
        return Answer(NOT_REGISTERED)
    details: dict[str, Any] = {}
    warning = None
    if phone:
        # Keep only a mask with exactly two visible digits, never an exposed full phone.
        if isinstance(phone, str) and re.fullmatch(r"[+(). *xX•-]{2,62}[0-9]{2}", phone.strip()) and any(
                c in phone for c in "*xX•"):
            details["Phone (masked)"] = phone.strip()
        else:
            warning = "DoorDash confirmed the account but returned an unfamiliar phone hint"
    labels = {"google-plus": "Google", "google": "Google", "facebook": "Facebook",
              "apple": "Apple", "line": "LINE"}
    if isinstance(providers, list):
        methods = list(dict.fromkeys(labels[p] for p in providers if isinstance(p, str) and p in labels))
        if methods:
            details["Sign-in methods"] = methods
    return Answer(REGISTERED, reason=warning, details=details)


async def facebook(email: str, http: BrowserClient) -> Answer:
    from services.facebook_accounts import lookup
    return await lookup(email, http, phone=False)


async def snapchat_browser(email: str, http: BrowserClient) -> Answer:
    from services.snapchat_accounts import lookup_email
    return await lookup_email(email, http)


async def lidl_email(email: str, http: BrowserClient) -> Answer:
    from services.lidl_accounts import email_lookup
    return await email_lookup(email, http)


async def caratlane(email: str, http: BrowserClient) -> Answer:
    from services.caratlane_accounts import lookup
    return await lookup(email, http)


# adidas Running (formerly Runtastic): the app's own "is this e-mail already taken?" check.
# The request is authenticated by a signed app token (SHA1 of the fixed app key, the app secret
# read from the current APK, and the UTC timestamp), not by any user session; the answer is just
# {"exists": "true"/"false"}. The sign-up and the verification mail are separate calls, never made.
RUNTASTIC_APP_KEY = "com.runtastic.android"
RUNTASTIC_APP_SECRET = "J19c543835de888c9ecbe80b59cef18ffb63f97eea63e744a29bb7668f10fff8"


async def runtastic(email: str, http: BrowserClient) -> Answer:
    now = time.strftime("%Y.%m.%d %H:%M:%S", time.gmtime())
    token = hashlib.sha1(
        f"--{RUNTASTIC_APP_KEY}--{RUNTASTIC_APP_SECRET}--{now}--".encode()).hexdigest()
    response = await http.request(
        "POST", "https://appws.runtastic.com/webapps/services/auth/checkUserExist.json",
        json={"email": email},
        headers={"X-App-Key": RUNTASTIC_APP_KEY, "X-App-Version": "14.14.0", "X-Date": now,
                 "X-Auth-Token": token, "X-Device-Vendor": "Google", "X-Device-Name": "Pixel 7",
                 "X-Device-Firmware": "13", "X-Locale": "en-US", "Accept": "application/json"})
    try:
        data = json.loads(response.text)
    except ValueError:
        data = None
    exists = data.get("exists") if isinstance(data, dict) else None
    if exists in (True, "true"):
        return Answer(REGISTERED)
    if exists in (False, "false"):
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "adidas Running")


# 18Birdies (golf app, app-only): its sign-up e-mail-availability check. The app has a
# custom RPC gateway that AES-CBC encrypts every body with a fixed "common" key and POSTs
# it to <host>/api/<pkg path> (here /api/user/checkEmail); the reply is encrypted the same
# way. CheckEmailResponseData.errorCode is gson-serialised by ordinal: 3 =
# EMAIL_ALREADY_REGISTERED, absent/0 = SUCCESS (the address is free). Key, IV and the
# request shape are read from the Android APK. The gateway rejects a body whose UserAgent
# "version" it cannot read as "needs upgrade", so the agent header must carry it.
BIRDIES_KEY = bytes.fromhex("9307be6af7aa53e8ab83b53cb9c5402f")
BIRDIES_IV = b"9876543210fedcba"
BIRDIES_VERSION = "16.46.0"


def _birdies_aes(data: bytes, *, decrypt: bool = False) -> bytes:
    mode = pyaes.AESModeOfOperationCBC(BIRDIES_KEY, BIRDIES_IV)
    worker = pyaes.Decrypter(mode) if decrypt else pyaes.Encrypter(mode)   # PKCS7 either way
    return worker.feed(data) + worker.feed()  # type: ignore[return-value]  # pyaes is untyped


async def eighteen_birdies(email: str, http: BrowserClient) -> Answer:
    agent = json.dumps({"version": BIRDIES_VERSION, "os": "33", "model": "Pixel 7",
                        "language": "en", "country": "US", "timeZoneId": "America/New_York",
                        "timeZoneOffset": -18000000}, separators=(",", ":")).encode()
    body = json.dumps({"email": email, "createVersion": BIRDIES_VERSION},
                      separators=(",", ":")).encode()
    response = await http.request(
        "POST", "https://api.18birdies.com/api/user/checkEmail", data=_birdies_aes(body),
        headers={"Platform": "ANDROID", "UA": base64.b64encode(_birdies_aes(agent)).decode(),
                 "HasGcm": "false", "IsBackground": "false",
                 "Timestamp": str(int(time.time() * 1000)), "CompressMethod": "gzip",
                 "Compressed": "false", "Content-Type": "application/binary",
                 "User-Agent": "okhttp/4.12.0"})
    data = None
    if response.status_code == 200:
        try:
            data = json.loads(_birdies_aes(response.content, decrypt=True))
        except Exception:      # noqa: BLE001 - bad padding or non-JSON means "couldn't tell"
            data = None
    if not isinstance(data, dict) or "reasonCode" in data:
        raise _unexpected(response, "18Birdies")
    code = data.get("errorCode")
    if code == 3:              # EMAIL_ALREADY_REGISTERED
        return Answer(REGISTERED)
    if code in (None, 0):      # SUCCESS: the address is free
        return Answer(NOT_REGISTERED)
    raise _unexpected(response, "18Birdies")   # UNKNOWN (1) / EMAIL_FORMAT_ERROR (2)


CODE_CHECKS = [
    Check("caratlane", "CaratLane", "caratlane.com", "shopping", "signin", caratlane,
          direct=True, self_test=False, timeout=75,
          returns="Registered or not, available sign-in methods",
          needs="Playwright and Lightpanda (python scripts/install_lightpanda.py)",
          note="Anonymous page bootstrap followed by one read-only userExistence query. "
               "All automatic page POSTs are blocked; no OTP, login or account creation"),
    Check("lidl_email", "Lidl", "lidl.com", "shopping", "recovery_options", lidl_email,
          direct=True, steps=True, self_test=False, follow_redirects=False,
          returns="Email/phone hints, available sign-in methods",
          note="Anonymous Lidl ID sign-in-method lookup using the German storefront; "
               "runs directly without a key or proxy and never requests a code"),
    Check("snapchat_browser", "Snapchat (browser)", "snapchat.com", "social", "signin", snapchat_browser,
          direct=True, self_test=False, timeout=90.0,
          returns="Registered or not, from an explicit password challenge or account-not-found response",
          needs="SNAPCHAT_BROWSER_ENABLED (shared Phone accounts setting) and Chrome/Chromium; "
                "optional SNAPCHAT_BROWSER_BIN",
          note="Headless browser uses the email login field and Snapchat's own CAPTCHA flow. "
               "Stops before password/OTP actions. Shares the browser setting and queue with Phone accounts; "
               "enable in Settings → Phone accounts. The separate Bitmoji email check is also available"),
    Check("facebook", "Facebook", "facebook.com", "social", "recovery_options", facebook,
          steps=True, self_test=False, follow_redirects=False,
          returns="Name, picture, number of matching accounts",
          note="Anonymous account search only. No recovery link is opened or delivery option selected; "
               "no code is requested. Hidden profiles can limit the details returned"),
    Check("doordash", "DoorDash", "doordash.com", "food", "signin", doordash,
          steps=True, self_test=False, follow_redirects=False,
          returns="Registered or not; masked phone's last two digits and sign-in providers when available",
          note="Only the email-first lookup in a fresh session; stops before entering a phone number, "
               "sending a code, authentication or sign-up; never automatically self-tested"),
    Check("samsung", "Samsung", "account.samsung.com", "tech", "recovery_options", samsung,
          steps=True, self_test=False, timeout=600.0, follow_redirects=False,
          returns="Registered or not; masked phone options when available",
          needs="Choose Samsung's solver in Settings: free headless (default), free headed browser, or paid Anti-captcha",
          note="Samsung account's identifier and masked-phone options; the selected free browser mode uses local audio solving "
               "and up to three saved proxy sessions, with no direct fallback when proxies are saved. "
               "Headed mode needs a display on the app host; paid mode needs an API key and up to three billed tasks. "
               "No automatic provider fallback and no guaranteed success rate. "
               "No account-verification code or password reset is sent; never automatically self-tested"),
    # sweeps every country's site (accounts are per-country); its sign-in names the account, no session
    Check("computrabajo", "Computrabajo", "computrabajo.com", "work", "signin", computrabajo,
          known=["test@gmail.com"], timeout=60.0,
          returns="Name, picture, the country whose site holds the account",
          note="The LatAm job site's candidate sign-in names the account behind an address (name and "
               "photo), with no session; every country's site is checked"),
    Check("gravatar", "Gravatar", "gravatar.com", "social", "signin", gravatar, known=["test@test.com"],
          returns="Username, name, picture, place, job, company, pronouns, about, links, the accounts its "
                  "owner verified, join date",
          note="A public profile: name, place and the accounts its owner verified"),
    Check("libravatar", "Libravatar", "libravatar.org", "social", "signin", libravatar,
          steps=True, follow_redirects=False,
          returns="Picture",
          note="A picture on the open, federated Gravatar alternative, asked without its Gravatar fallback. "
               "Picture only: no profile is public. Only the central service, not an address's own domain's "
               "avatar server"),
    Check("github", "GitHub", "github.com", "tech", "signin", github, known=["test@gmail.com"],
          returns="Username, picture, profile (name, company, place, bio, website, X, public email, "
                  "repositories, followers, join date), names on commits, repositories committed to, other "
                  "accounts",
          note="The account its public commits with the address are linked to (verified addresses only)"),
    Check("pgp", "PGP keys", "keyserver.ubuntu.com", "tech", "signin", pgp_keys, known=["test@gmail.com"],
          returns="Number of keys, the first key, names and other addresses on the keys",
          note="Public keys for the address on the keyserver pool: names and other addresses"),
    Check("pandora", "Pandora", "pandora.com", "music", "signup", pandora, known=["test@gmail.com"],
          returns="Registered or not",
          note="Asked through Pandora's app API: its website lets only browsers in"),
    Check("aliexpress", "AliExpress", "aliexpress.com", "shopping", "signin", aliexpress, steps=True,
          known=["test@test.com", "example@gmail.com"],
          returns="Registered or not",
          note="Whether the address has an AliExpress account (its login's next-step call)"),
    Check("vagaro", "Vagaro", "vagaro.com", "health", "signup", vagaro, steps=True,
          known=["test@gmail.com", "example@gmail.com"],
          returns="Name, phone, city, picture, user ID",
          note="The Vagaro account behind an address (salons, spas, fitness bookings): its booking "
               "page's customer lookup returns the name, cell, city and photo, no session"),
    # no known address: only people who publish packages are found, never a throwaway one
    Check("npm", "npm", "npmjs.com", "tech", "signin", npm, known=[],
          returns="Username, name, packages and their count, repository, other accounts, sign-in details",
          note="The npm account that publishes packages under the address: username, name, packages"),
    # direct: the operator's MapMy token (when set) must never go through the proxy pool
    Check("mapmywalk", "MapMyWalk", "mapmywalk.com", "health", "signin", mapmywalk, known=["test@gmail.com"],
          direct=True,
          returns="Registered or not; with the session: username, name, picture, place, join date, last active",
          needs="Optional `MAPMY_TOKEN` + `MAPMY_API_KEY` for the profile",
          note="Under Armour's MapMy apps; with your MapMy session, the account's profile"),
    # with the operator's own sessions, never through the proxy pool, never self-tested (each test
    # would be a lookup on the operator's account); without one: not asked
    Check("teams", "Microsoft Teams", "teams.microsoft.com", "work", "signin", teams, direct=True,
          self_test=False,
          returns="Name, organisation, sign-in name, account type, tenant ID, object ID, disabled, "
                  "availability, activity, device, out-of-office note",
          needs="`TEAMS_TOKEN` (and `TEAMS_REGION`, or `TEAMS_SKYPE_TOKEN` for a personal account); not asked without it",
          note="With your Teams token: the name, organisation and availability behind "
               "a work or personal address (Teams' search for people outside your organisation)"),
    Check("voxer", "Voxer", "voxer.com", "communication", "signin", voxer, direct=True, self_test=False,
          returns="Name, username, picture, user ID",
          needs="`VOXER_SESSION_KEY` + `VOXER_ROUTER` (your Voxer web session); optional `VOXER_COOKIES`; "
                "not asked without the key and router",
          note="With your Voxer session: the profile behind an address, from Voxer's people search"),
    Check("runtastic", "adidas Running", "runtastic.com", "fitness", "signup", runtastic,
          known=["test@gmail.com"],
          returns="Registered or not",
          note="adidas Running (formerly Runtastic): whether an address has an account, from the app's "
               "own sign-up availability check (checkUserExist), authenticated by a signed app token. "
               "No code or verification mail is sent; the website has no email lookup"),
    Check("18birdies", "18Birdies", "18birdies.com", "fitness", "signup", eighteen_birdies,
          known=["test@gmail.com"],
          returns="Registered or not",
          note="18Birdies (golf app): whether an address has an account, from the app's own sign-up "
               "e-mail-availability check (checkEmail), whose request and reply are AES-encrypted. "
               "No code or verification mail is sent; the app-only service has no web email lookup"),
    Check("gitlab", "GitLab", "gitlab.com", "tech", "signin", gitlab, direct=True, self_test=False,
          returns="Username, user ID, name, picture, state, bot, join date, pronouns, bio, place, job, "
                  "organization, website, LinkedIn, X, Discord, Mastodon, GitHub, followers",
          needs="`GITLAB_TOKEN`; not asked without it",
          note="With your GitLab token: the account showing the address as its public email, and its profile"),
    # tries the session pool one by one (~5 s each that misses) and may make a fresh account
    Check("duolingo", "Duolingo", "duolingo.com", "learning", "signin", duolingo, direct=True, self_test=False,
          timeout=90.0,
          returns="Username, name, picture, place, bio, join date, streak, total XP, courses, Super, user ID",
          needs="`DUOLINGO_JWT` or `DUOLINGO_AUTOCREATE`; not asked without them",
          note="The Duolingo account behind an address, found by syncing it as a contact - username, "
               "name, picture, XP, streak. Uses your session pool (or accounts it makes itself, if turned "
               "on), rotating them as they go stale; the owner may see a session's account suggested"),
    # its own CAPTCHA, an ALTCHA proof of work, solved first; no throwaway is registered there
    Check("exploit_in", "Exploit.in", "exploit.in", "underground", "signup", exploit_in, steps=True,
          returns="Registered or not",
          note="The Russian-language hacking forum's registration-page address check, behind its own "
               "proof-of-work CAPTCHA, which the check solves"),
    Check("stripe_link", "Link (Stripe)", "link.com", "shopping", "signin", stripe_link,
          known=["test@test.com", "test@gmail.com"],
          returns="Account ID, masked phone and its country, default payment and its type and brand, saved "
                  "payment methods, masked saved cards and shipping addresses, sign-in methods, Link "
                  "balance, partner accounts",
          note="Stripe's saved-payment wallet: the masked phone, the default card's brand and how it signs in"),
    Check("microsoft", "Microsoft", "microsoft.com", "tech", "signin", microsoft, known=["test@outlook.com"],
          returns="How it signs in (password, passwordless, phone, security key, federated with "
                  "Google/GitHub/...), masked phones and other addresses",
          note="Any address can be a Microsoft account (Outlook, Skype, Xbox, Office); how it signs in, "
               "and its other addresses and phones, masked, as its sign-in page shows them"),
    # not self-tested: every test would be a lookup on the operator's own Google session
    Check("samsclub", "Sam's Club", "samsclub.com", "shopping", "signin", samsclub, direct=True, self_test=False,
          returns="Masked phone and email, name, how the account signs in",
          note="Sam's Club's sign-in GetLoginOptions step (Walmart identity): the account's masked phone, "
               "masked email and name. Runs on your own connection (PerimeterX turns down the pool). "
               "The pass code it can send is a separate call, never made"),
    Check("siriusxm", "SiriusXM", "siriusxm.com", "music", "signin", siriusxm, steps=True, self_test=False,
          returns="Masked recovery email and phone, how the account signs in",
          note="SiriusXM's sign-in identifier step on the open edge gateway (care.siriusxm.com is behind "
               "Imperva, this isn't): an anonymous session, then identities/status for the address. US accounts. "
               "The OTP it can send is a separate call, never made"),
    Check("yahoo", "Yahoo / AOL", "yahoo.com", "email", "signup", yahoo, steps=True, self_test=False,
          returns="Registered or not",
          note="Only yahoo.com and aol.com addresses: whether the mailbox exists, from the sign-up's own ID check"),
    Check("google", "Google", "google.com", "tech", "signin", google, direct=True, self_test=False,
          returns="Registered or not, Gaia ID",
          needs="The GHunt session, once allowed in Email finder",
          note="Uses your GHunt session, once allowed in Email finder"),
    # reached through the Cloudflare solver; not self-tested (each run does a ~few-second solve)
    Check("upwork", "Upwork", "upwork.com", "work", "signup", upwork, steps=True, self_test=False,
          known=["test@gmail.com"], timeout=60.0,
          returns="Registered or not",
          needs="The Cloudflare solver (CLOUDFLARE_SOLVER_BIN) only when Cloudflare challenges the page",
          note="Upwork's sign-up email-availability check (login-less, no reCAPTCHA); asked directly, and "
               "through the Cloudflare solver when Cloudflare challenges the sign-up page"),
]


# ---------------------------------------------------------------------------
# The list of checks
# ---------------------------------------------------------------------------

_loaded: dict[str, Any] = {"mtime": None, "checks": []}


def all_checks() -> list[Check]:
    """The data checks (read again when the file changes) and the ones in code."""
    try:
        mtime = CHECKS_FILE.stat().st_mtime
    except OSError:
        mtime = None
    if _loaded["mtime"] != mtime:
        checks = []
        try:
            for spec in (yaml.safe_load(CHECKS_FILE.read_text(encoding="utf-8")) or {}).get("checks") or []:
                try:
                    checks.append(data_check(spec))
                except (KeyError, TypeError) as e:
                    logger.warning("Email check %s can't be read: %s", spec.get("id") if isinstance(spec, dict) else spec, e)
        except (OSError, yaml.YAMLError) as e:
            logger.warning("Email checks can't be read: %s", e)
        _loaded.update(mtime=mtime, checks=checks)
    return _loaded["checks"] + CODE_CHECKS


def find_checks(ids: Optional[list[str]]) -> list[Check]:
    checks = all_checks()
    if not ids:
        return checks
    wanted = {i.strip().lower() for i in ids}
    return [c for c in checks if c.id in wanted]


def setting_on(key: str) -> bool:
    """A settings checkbox read as a boolean (true/1/yes/on)."""
    return str(get_setting(key) or "").strip().lower() in ("1", "true", "yes", "on")


def gate_ok(check: Check) -> bool:
    """A check carrying ``gated_by: SETTING`` runs only when that checkbox is on; others always do.
    Lets a large opt-in family (e.g. every Zenoti booking site) stay out of the default search."""
    gate = (check.spec or {}).get("gated_by")
    return not gate or setting_on(gate)


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

class Health:
    def __init__(self, path: Path = HEALTH_FILE):
        self.path = path
        self.entries: dict[str, dict[str, Any]] = {}
        self.loaded_mtime: Optional[float] = None

    def load(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime == self.loaded_mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = data if isinstance(data, dict) else {}
            self.loaded_mtime = mtime
        except (OSError, ValueError):
            logger.warning("%s can't be read; the checks are tested again", self.path)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)
        self.loaded_mtime = self.path.stat().st_mtime

    def get(self, check_id: str) -> Optional[dict[str, Any]]:
        self.load()
        return self.entries.get(check_id)

    def usable(self, check: Check) -> bool:
        """Left out only when it said a made-up address is registered (every answer false). One that
        missed a registered address is asked, but its "not registered" counts as couldn't tell."""
        entry = self.get(check.id)
        return not (entry and entry.get("status") == SAYS_YES)

    def due(self, check: Check) -> bool:
        entry = self.get(check.id)
        return not entry or time.time() - float(entry.get("at") or 0) >= RETEST_DAYS * 86400


health = Health()


def made_up_address() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=10)) + "".join(random.choices(string.digits, k=4)) + \
        "@gmail.com"


async def _run(check: Check, email: str, http: BrowserClient) -> Answer:
    if check.steps and isinstance(http, BrowserClient):
        # a page's token, then the question: fresh cookies, and both through one proxy (or direct)
        proxy = get_setting(check.proxy_setting) if check.proxy_setting else None
        proxy_options = {"proxy": proxy} if proxy else {}
        async with BrowserClient(timeout=15, sticky=not check.direct, direct=check.direct,
                                 follow_redirects=check.follow_redirects, **proxy_options) as own:
            return await check.run(email, own)
    return await check.run(email, http)


async def _ask(check: Check, email: str, http: BrowserClient) -> Answer:
    try:
        return await asyncio.wait_for(_run(check, email, http), check.timeout)
    except (asyncio.TimeoutError, RequestTimeout):
        return Answer(ERROR, f"Timeout (no answer in {check.timeout:.0f} s)")
    except CheckError as e:
        return Answer(ERROR, str(e))
    except RequestError:
        return Answer(ERROR, "The site could not be reached")
    except Exception as e:  # noqa: BLE001 - a broken check never stops the others
        logger.warning("Email check %s failed", check.id, exc_info=True)
        return Answer(ERROR, f"The check failed ({type(e).__name__})")


async def test_check(check: Check, http: BrowserClient) -> dict[str, Any]:
    """What the self-test says about one check (also saved)."""
    SELF_TESTING.set(True)      # this task's own context: no lookups with the operator's sessions
    at = own_domains(check.spec or {})[:1] or ["gmail.com"]
    fake = await _ask(check, made_up_address().split("@")[0] + "@" + at[0], http)
    if fake.status == SKIPPED:
        return {"status": SKIPPED, "detail": fake.reason, "at": time.time()}
    known = None
    for address in check.known:
        known = await _ask(check, address, http)
        if known.status == REGISTERED:
            break
    if fake.status == REGISTERED:
        status, detail = SAYS_YES, "A made-up address came back as registered: every answer would be wrong"
    elif fake.status == ERROR or (known and known.status == ERROR):
        status, detail = BLOCKED, (fake.reason if fake.status == ERROR else known.reason if known else None)
    elif known is None:
        status, detail = OK, "No known address to test with: only made-up ones are checked"
    elif known.status != REGISTERED:
        status, detail = MISSES, "An address registered there came back as not registered"
    else:
        status, detail = OK, None
    return {"status": status, "at": time.time(), **({"detail": detail} if detail else {})}


async def self_test(ids: Optional[list[str]] = None, only_due: bool = False) -> dict[str, dict[str, Any]]:
    akamai_ok, cf_ok = akamai_solver.configured(), cloudflare_solver.configured()
    checks = [c for c in find_checks(ids) if c.self_test and (not only_due or health.due(c)) and gate_ok(c)
              and (akamai_ok or not (c.spec and c.spec.get("akamai")))
              and (cf_ok or not (c.spec and c.spec.get("cloudflare")))]
    if not checks:
        return {}
    results: dict[str, dict[str, Any]] = {}
    async with BrowserClient(timeout=15) as http, BrowserClient(timeout=15, direct=True) as direct:
        limit = asyncio.Semaphore(6)

        async def one(check: Check):
            async with limit:
                results[check.id] = await test_check(check, direct if check.direct else http)

        await asyncio.gather(*(one(c) for c in checks))
    health.load()
    health.entries.update(results)
    await asyncio.to_thread(health.save)
    return results


async def run_forever() -> None:
    """In the app's background: test the checks that are due now and then."""
    from services import site_health
    await asyncio.sleep(START_DELAY)
    while True:
        if site_health.enabled():
            try:
                await self_test(only_due=True)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning("Email checks self-test failed: %s", e)
        await asyncio.sleep(ROUND_EVERY)


def checks_status() -> list[dict[str, Any]]:
    """Each check with what its last self-test said."""
    out = []
    for check in all_checks():
        entry = health.get(check.id) or {}
        out.append({**check.info(), "health": entry.get("status"), "health_detail": entry.get("detail"),
                    "tested_at": entry.get("at")})
    return out


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def sse(event_type: str, data: dict[str, Any]) -> str:
    return f"data: {json.dumps({'event_type': event_type, 'data': data})}\n\n"


@contextmanager
def tell_when_slow(check: Check, tell: Callable[[dict[str, Any]], None]) -> Iterator[None]:
    """Calls ``tell`` once if the check is still running after SLOW_AFTER seconds, with what
    the page says about it. Only for a check that was started, not one waiting for its turn."""
    site = {**{k: v for k, v in check.info().items() if k in ("id", "name", "site")},
            "after": SLOW_AFTER, "timeout": round(check.timeout)}
    timer = asyncio.get_running_loop().call_later(SLOW_AFTER, tell, site)
    try:
        yield
    finally:
        timer.cancel()


def _result(check: Check, answer: Answer, ms: int) -> dict[str, Any]:
    out = {**check.info(), "status": answer.status, "ms": ms}
    if answer.reason:
        out["reason"] = answer.reason
    if answer.details:
        out["details"] = answer.details
    if answer.url:
        out["url"] = answer.url
    return out


async def search(email: str, ids: Optional[list[str]] = None) -> AsyncIterator[dict[str, Any]]:
    """Events as the sites answer: started, site_result (one per check), site_slow (a check that
    is taking long), completed. ``ids``: only these checks (a re-check of the ones that couldn't tell)."""
    email = email.strip()
    checks = find_checks(ids)
    if not ids:                                   # an opt-in family stays out unless its toggle is on
        checks = [c for c in checks if gate_ok(c)]
    left_out = [c for c in checks if not health.usable(c)]
    checks = sorted((c for c in checks if health.usable(c)), key=slow_first)
    breaches = not ids and email_breaches.enabled()
    started = time.monotonic()
    yield {"event_type": "started", "data": {"email": email, "checks": [c.id for c in checks], "breaches": breaches,
                                             "left_out": [{**c.info(), "reason": (health.get(c.id) or {}).get("detail")}
                                                          for c in left_out]}}
    counts = {REGISTERED: 0, NOT_REGISTERED: 0, ERROR: 0, SKIPPED: 0}
    queue: asyncio.Queue = asyncio.Queue()
    async with BrowserClient(timeout=15, max_clients=MAX_PARALLEL) as http, \
            BrowserClient(timeout=15, direct=True, max_clients=MAX_PARALLEL) as direct:
        limit = asyncio.Semaphore(MAX_PARALLEL)

        async def one(check: Check):
            async with limit:
                began = time.monotonic()
                with tell_when_slow(check, lambda site: queue.put_nowait(("site_slow", site))):
                    answer = await _ask(check, email, direct if check.direct else http)
                if answer.status == NOT_REGISTERED and (health.get(check.id) or {}).get("status") == MISSES:
                    # its self-test saw it miss a registered address: its "no" proves nothing
                    answer = Answer(ERROR, "Says not registered, but its last self-test missed an address "
                                           "registered there, so that isn't trusted")
                await queue.put(("site_result", _result(check, answer, int((time.monotonic() - began) * 1000))))

        async def exposure():
            try:
                found = await email_breaches.lookup(email, http)
            except Exception as e:  # noqa: BLE001 - the sites' answers go on without it
                logger.warning("Breach lookup failed: %s", describe(e))
                found = {"breaches": [], "checked": [], "problems": [{"source": "breaches", "reason": describe(e)}]}
            await queue.put(("breaches", found))

        tasks = [asyncio.create_task(one(c)) for c in checks]
        if breaches:
            tasks.append(asyncio.create_task(exposure()))
        try:
            left = len(tasks)
            while left:
                kind, result = await queue.get()
                left -= kind != "site_slow"
                if kind == "site_result":
                    counts[result["status"]] = counts.get(result["status"], 0) + 1
                yield {"event_type": kind, "data": result}
        finally:
            for task in tasks:
                task.cancel()
    yield {"event_type": "completed", "data": {**counts, "email": email,
                                               "duration": round(time.monotonic() - started, 1)}}


def slow_first(check: Check) -> bool:
    """The search's order: the checks that take longest (code checks, several steps, a forum's form timer,
    a solver) start first, so they run alongside the quick ones instead of after them."""
    spec = check.spec or {}
    return not (not check.spec or check.steps or check.timeout > CHECK_TIMEOUT or spec.get("wait")
                or any(spec.get(k) for k in ("xenforo", "ips", "akamai", "cloudflare")))


def valid_email(value: str) -> Optional[str]:
    value = (value or "").strip()
    return value if EMAIL_RE.match(value) and len(value) <= 254 else None


def _set_path(target: Any, path: str, value: Any) -> None:
    parts = re.findall(r"[^.\[\]]+|\[\d+\]", path)
    node = target
    for i, part in enumerate(parts):
        last, nxt = i == len(parts) - 1, None if i == len(parts) - 1 else ([] if parts[i + 1].startswith("[") else {})
        if part.startswith("["):
            index = int(part[1:-1])
            node.extend([None] * (index + 1 - len(node)))
            if last:
                node[index] = value
            else:
                node[index] = node[index] if node[index] is not None else nxt
                node = node[index]
        elif last:
            node[part] = value
        else:
            node = node.setdefault(part, nxt)


def pruned_answer(spec: dict[str, Any], status: int, body: str) -> list:
    """[status, body] with only what the check's rules read (no names, usernames or profiles),
    for tests/data/email_check_answers.json."""
    rules = []
    for key in ("registered", "not_registered", "unclear"):
        value = spec.get(key) or []
        rules += [r for r in (value if isinstance(value, list) else [value]) if isinstance(r, dict)]
    top = list(rules)
    rules += [inner for r in rules for inner in r.get("all") or [] if isinstance(inner, dict)]
    try:
        data = json.loads(body) if body.strip()[:1] in ("{", "[") else None
    except ValueError:
        data = None
    # a rule on the text itself that this answer meets, in the order they are tried: keep its texts
    for rule in top:
        parts = [r for r in rule.get("all") or [rule] if isinstance(r, dict)]
        if parts and all("json" not in r and "contains" in r and str(r["contains"]) in body for r in parts):
            return [status, " … ".join(str(r["contains"]) for r in parts)]
    if data is not None and any("json" in r for r in rules):
        out: Any = [] if isinstance(data, list) else {}
        paths = [str(r["json"]) for r in rules if "json" in r]
        for rule in (r for r in rules if "json" in r):
            if "[*]." in str(rule["json"]):
                # a list read item by item: keep each item's read field, as a list
                head, rest = str(rule["json"]).split("[*].", 1)
                items = _path(data, head)
                if isinstance(items, list):
                    kept = _path(out, head) if isinstance(_path(out, head), list) else [{} for _ in items]
                    for item, keep in zip(items, kept, strict=False):
                        if isinstance(item, dict) and _path(item, rest) is not None:
                            _set_path(keep, rest, _path(item, rest))
                    _set_path(out, head, kept)
                continue
            value = _path(data, rule["json"])
            if value not in ([], {}) and any(other.startswith((str(rule["json"]) + ".", str(rule["json"]) + "["))
                                             for other in paths):
                continue    # a deeper rule keeps what is under it
            if value is None:
                continue
            if isinstance(value, (dict, list)) and not ("contains" in rule and isinstance(value, list)
                                                         and all(isinstance(v, str) for v in value)):
                value = ([] if not value else ["x"]) if "empty" in rule else "x"
            elif "exists" in rule:
                value = "x"
            _set_path(out, rule["json"], value[:200] if isinstance(value, str) else value)
        return [status, out]
    for rule in rules:
        if "body" in rule and body.strip() == str(rule["body"]):
            return [status, body.strip()]
    return [status, " … ".join(str(r["contains"]) for r in rules
                               if "contains" in r and "json" not in r and str(r["contains"]) in body)]


async def record(ids: list[str]) -> dict[str, Any]:
    """Each data check's answer for its known address and a made-up one, pruned."""
    SELF_TESTING.set(True)
    out: dict[str, Any] = {}
    for check in [c for c in find_checks(ids) if c.spec]:
        row: dict[str, Any] = {}
        at = own_domains(check.spec)[:1] or ["gmail.com"]
        for label, address in ((REGISTERED, (check.known or [f"test@{at[0]}"])[0]),
                               (NOT_REGISTERED, made_up_address().split("@")[0] + "@" + at[0])):
            seen: list[BrowserResponse] = []
            async with BrowserClient(timeout=15, sticky=True) as http:
                asked = http.request

                async def keep(*a, asked=asked, seen=seen, **k):
                    response = await asked(*a, **k)
                    seen.append(response)
                    return response
                http.request = keep     # type: ignore[method-assign]
                answer = await _ask(Check(**{**check.__dict__, "steps": False}), address, http)
            if answer.status != label or not seen:
                row = {"problem": f"{label}: {answer.status} {answer.reason or ''}".strip()}
                break
            # a registered answer with a control question after it: the answer is the one before
            said = seen[-2] if label == REGISTERED and check.spec.get("control") and len(seen) > 1 else seen[-1]
            row[label] = pruned_answer(check.spec, said.status_code, said.text)
        out[check.id] = row
    return out


DOCS_FILE = Path(__file__).parents[1] / "docs" / "email_modules.md"
ASKS = {"signup": "Sign-up form", "signin": "Sign-in step", "recovery_options": "Recovery options (send-free)",
        "firebase": "Firebase sign-in",
        "clerk": "Clerk sign-in", "cognito": "AWS Cognito sign-in", "vtex": "VTEX checkout",
        "okta": "Okta sign-in (identify)", "keycloak": "Keycloak registration form",
        "ips": "Invision registration form", "xenforo": "XenForo registration form"}


def _cell(text: Any) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def docs() -> str:
    """docs/email_modules.md: every check, how it asks and what it returns (``docs`` on the command line
    writes it; a test keeps it in step with the checks)."""
    checks = sorted(all_checks(), key=lambda c: (c.category, c.name.lower()))
    rows: dict[str, list[str]] = {}
    sessions = []
    for c in checks:
        spec = c.spec or {}
        if c.spec:
            fields = list(spec.get("details") or {})
            returns = ", ".join(fields) if fields else "Registered or not"
            if spec.get("profile"):
                returns += ", link to the account"
            needs = ""
            if spec.get("enrich") in ENRICH_DOCS:
                extra, needs = ENRICH_DOCS[spec["enrich"]]
                returns += "; then " + extra
            asks = ASKS.get(spec.get("provider") or c.method, c.method)
        else:
            returns, needs = c.returns or "Registered or not", c.needs
            asks = f"Code ({ASKS.get(c.method, c.method).lower()})"
        if needs:
            sessions.append(f"- **{c.name}** (`{c.id}`): {needs}")
        note = "; ".join(x for x in (c.note, f"needs {needs}" if needs else "",
                                     "only addresses at " + ", ".join(own_domains(spec)) if own_domains(spec) else "")
                         if x)
        rows.setdefault(c.category, []).append(
            f"| [{_cell(c.name)}](https://{c.site}) | `{c.id}` | {asks} | {_cell(returns)} | {_cell(note)} |")
    out = [
        "# Email modules",
        "",
        "<!-- Made by `python -m services.email_accounts docs` from services/email_checks.yaml and the",
        "     code checks in services/email_accounts.py. Don't edit by hand: a test fails when it's out of step. -->",
        "",
        f"The Email accounts module (`/email-accounts`) asks {len(checks)} sites whether an address is registered "
        "there, through sign-up, sign-in, read-only recovery options or contact matching. No verification "
        "code, password reset, password attempt or target account sign-up is requested. Contact matching "
        "may suggest the session's account to the owner; use throwaways. Each answer is registered, "
        "not registered, couldn't tell (with why) or not asked. A full search also lists the data breaches the "
        "address is in (XposedOrNot and LeakCheck, free, no key; `EMAIL_BREACHES` turns it off).",
        "",
        "**Returns** is what a registered answer adds besides \"registered\". \"Signs in with\" is how the "
        "account signs in (password, Google, Apple, a code...). Firebase, Clerk and AWS Cognito sites are "
        "asked through those services' own sign-in first step, with the site's public key; Okta sites through "
        "its identify step, which names an account before the password. VTEX stores "
        "are asked through their checkout's first step, which fills in a buyer's profile from the address "
        "(masked).",
        "",
        "## Checks that use your sessions or keys",
        "",
        "Credentials are never sent through the proxy pool. These checks are never used by the background self-test.",
        "",
        *sessions,
        "",
        "## By category",
    ]
    for category in sorted(rows):
        title = {"osint": "OSINT and security", "underground": "Hacking and fraud forums"}.get(category, category.capitalize())
        out += ["", f"### {title} ({len(rows[category])})", "",
                "| Site | ID | Asks | Returns | Note |", "|---|---|---|---|---|", *rows[category]]
    return "\n".join(out) + "\n"


async def _cli(args: list[str]) -> None:
    if args[:1] == ["check"] and len(args) > 1 and valid_email(args[1]):
        async for event in search(args[1], args[2:] or None):
            if event["event_type"] == "site_result":
                d = event["data"]
                print(f"{d['name']:22} {d['status']:15} {d.get('reason') or ''} {d.get('details') or ''}")
    elif args[:1] == ["record"] and len(args) > 1:
        print(json.dumps(await record(args[1:]), ensure_ascii=False, indent=1))
    elif args[:1] == ["docs"]:
        DOCS_FILE.parent.mkdir(exist_ok=True)
        DOCS_FILE.write_text(docs(), encoding="utf-8")
        print(f"Wrote {DOCS_FILE}")
    elif args[:1] == ["selftest"]:
        for check_id, entry in sorted((await self_test(args[1:] or None)).items()):
            print(f"{check_id:14} {entry['status']:10} {entry.get('detail') or ''}")
    else:
        print((__doc__ or "").split("Run from the command line:")[1])


if __name__ == "__main__":
    asyncio.run(_cli(sys.argv[1:]))
