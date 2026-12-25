"""Samsung's paid HTTP provider, used only when explicitly selected in Settings.

services.samsung_solver chooses this or one of the free browser modes. This
provider is never an automatic fallback from a free mode.

Samsung's identifier and masked-phone options, without sending account verification.

The operator's captured flow is described in TODO_next.md, section 7.3. Rechecked
against Samsung's public IAM scripts on 2026-12-19: /account validates an ID;
GET /phones lists hints. POST /phones validates a phone and is never called here.
RecaptchaRequired adds its interactive CAPTCHA assessment and one fresh identifier retry.
"""
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote

from services import anticaptcha_solver
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient, BrowserResponse, RequestError

ORIGIN = "https://account.samsung.com"
PAGE = ORIGIN + "/iam/sign-in/password"
APP_ID = "yj5i8j79cw"
CHALLENGES = ORIGIN + "/api/challenges/reset-password-entry"
HEADERS = {"Content-Type": "application/json", "Accept": "application/json", "x-app-id": APP_ID,
           "x-locale": "en-GB", "x-device-model": "Chrome", "Origin": ORIGIN, "Referer": PAGE,
           "x-page-name": "/sign-in/password"}

# These defaults describe the HTTP client's emulated browser. They cannot be
# carried over as claims about a different browser returned by the solver.
BROWSER_HINTS = ("sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform", "sec-fetch-site",
                 "sec-fetch-mode", "sec-fetch-user", "sec-fetch-dest", "upgrade-insecure-requests")


def _solution_headers(solution: anticaptcha_solver.RecaptchaSolution, fallback_user_agent: Optional[str] = None) -> dict:
    headers = dict(HEADERS)
    agent = solution.user_agent or fallback_user_agent
    if agent:
        headers["User-Agent"] = agent
        # curl_cffi interprets None as explicit removal, rather than an empty
        # header. Omit stale hints; do not invent replacements for the worker.
        headers.update({name: None for name in BROWSER_HINTS})
    return headers


@dataclass
class Lookup:
    registered: bool
    details: dict[str, Any] = field(default_factory=dict)
    warning: Optional[str] = None


# Identifier codes (HTTP 400) that mean the account does not exist, once the CAPTCHA has passed.
# "BadRequest" is Samsung's not-found at this step; the explicit ones are kept defensively.
NOT_FOUND = {"AccountNotFound", "UserNotFound", "AccountNotExist", "BadRequest"}


class _VerificationSent(CheckError):
    pass


def _json(response: BrowserResponse) -> dict:
    try:
        data = json.loads(response.content)
    except ValueError:
        raise _unexpected(response, "Samsung") from None
    if not isinstance(data, dict):
        raise CheckError("Samsung returned an unexpected answer")
    # If the protocol changes to send something at these steps, stop immediately.
    if _sent(data):
        raise _VerificationSent("Samsung unexpectedly reported sending a verification; lookup stopped")
    return data


def _sent(value: Any) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            name = re.sub(r"[^a-z]", "", str(key).lower())
            if (name.endswith("sent") or name in {"resendafter", "verificationid", "codelength"}) and item:
                return True
            if name == "status" and isinstance(item, str) and "sent" in item.lower():
                return True
            if _sent(item):
                return True
    elif isinstance(value, list):
        return any(_sent(item) for item in value)
    return False


def _key(response: BrowserResponse) -> str:
    data = _json(response)
    key = data.get("key")
    if response.status_code not in (200, 201) or not isinstance(key, str) or not key or key in (".", ".."):
        raise _unexpected(response, "Samsung")
    return key


def _error_code(data: dict) -> str:
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    return str(error.get("code") or "")


def _captcha_error(response: BrowserResponse, code: str, detail: str = "") -> CheckError:
    label = code if code in {"RecaptchaBlocked", "RecaptchaRequired"} else "a reCAPTCHA error"
    extra = "additional interactive verification is required; " if code == "RecaptchaRequired" else ""
    return CheckError(f"Samsung returned {label} (HTTP {response.status_code}); {extra}{detail}"
                      "account registration could not be determined")


async def _interactive_assessment(bundle: str, data: dict, previous: anticaptcha_solver.RecaptchaSolution,
                                   http: BrowserClient) -> None:
    error = data.get("error") or {}
    reference = error.get("message") if isinstance(error, dict) else None
    # Samsung supplies an opaque UUID for this assessment. Never use an error
    # description as a reference or send this reference to the CAPTCHA provider.
    if not isinstance(reference, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", reference):
        raise CheckError("Samsung returned RecaptchaRequired (HTTP 400); additional interactive verification "
                         "is required, but its assessment reference is missing; account registration could not be determined")
    start = bundle.find("renderRecaptcha:")
    keys = re.findall(r'\bsitekey:["\'](6L[\w-]{38})["\']', bundle[start:start + 2000]) if start >= 0 else []
    if len(set(keys)) != 1:
        raise CheckError("Samsung's interactive CAPTCHA site key could not be read; the check needs updating")
    solution = await anticaptcha_solver.solve_recaptcha_v2(PAGE, keys[0], enterprise=True,
                                                           api_domain="www.recaptcha.net")
    response = await http.request("POST", ORIGIN + "/api/captcha/assessment",
                                  headers=_solution_headers(solution, previous.user_agent),
                                  json={"token": solution.token, "assessmentId": reference})
    if response.status_code not in (200, 204):
        raise CheckError(f"Samsung did not accept the interactive CAPTCHA assessment (HTTP {response.status_code}); "
                         "no further CAPTCHA tasks were purchased")
    if response.content.strip():
        result = _json(response)
        if result.get("error") or result.get("success") is False:
            raise CheckError("Samsung did not accept the interactive CAPTCHA assessment; "
                             "no further CAPTCHA tasks were purchased")


async def lookup(account: str, http: BrowserClient) -> Lookup:
    """Use a fresh sticky browser session (Check.steps); only the solver's client sees its API key."""
    page = await http.get(PAGE)
    # Samsung serves the IAM shell with a 404 for this deep link too. Require the
    # actual app script so a generic 404 or bot wall cannot become an account result.
    script = re.search(r'<script\b[^<>]*\bsrc=["\'](/iam/index\.[\w.-]+\.js)["\']', page.text)
    if page.status_code not in (200, 404) or not script:
        raise _unexpected(page, "Samsung")
    bundle = await http.get(ORIGIN + script.group(1))
    # The score-based enterprise key is next to the script loader. Samsung also
    # has a different v2 key for its interactive fallback; do not select that one.
    loader = bundle.text.find('id:"google-recaptcha-script"')
    keys = re.findall(r'["\'](6L[\w-]{38})["\']', bundle.text[max(0, loader - 1500):loader]) if loader >= 0 else []
    if bundle.status_code != 200 or len(set(keys)) != 1:
        raise CheckError("Samsung's reCAPTCHA site key could not be read; the check needs updating")

    context = _key(await http.request("POST", ORIGIN + "/api/contexts/reset-password", headers=HEADERS, json={
        "clientId": APP_ID, "oauthParams": {
            "redirectUri": "https://v3.account.samsung.com/dashboard/authorize/redirect",
            "responseType": "code", "scope": "profile", "state": uuid.uuid4().hex,
            "replaceableClientId": "", "replaceableDevicePhysicalAddressText": "",
        }, "isForgotPasswordFlow": True,
    }))
    challenge = quote(_key(await http.request("POST", CHALLENGES, headers=HEADERS,
                                              json={"contextKey": context})), safe="")
    async def submit():
        solution = await anticaptcha_solver.solve_recaptcha_v3(PAGE, keys[0], "VERIFY_ID", enterprise=True,
                                                               api_domain="www.recaptcha.net")
        headers = _solution_headers(solution)
        response = await http.request("POST", f"{CHALLENGES}/{challenge}/account",
                                      headers={**headers, "x-recaptcha-token": solution.token,
                                               "x-recaptcha-action": "VERIFY_ID"},
                                      json={"account": account})
        return response, _json(response), solution, headers

    response, data, solution, headers = await submit()
    interactive_done = False
    if response.status_code == 400 and _error_code(data) == "RecaptchaRequired":
        await _interactive_assessment(bundle.text, data, solution, http)
        # Samsung's client calls the pending action again after assessment. Its
        # getRecaptchaHeader generates a new score token; the old one is single-use.
        response, data, solution, headers = await submit()
        interactive_done = True
    code = _error_code(data)
    if response.status_code == 429:
        raise CheckError("Rate limited by Samsung; try again later")
    if "recaptcha" in code.lower():
        # A reCAPTCHA error does not establish that the account is absent, nor
        # that the token itself was invalid: Samsung can reject its assessment.
        # Show only known protocol codes, never an upstream message that could
        # echo the queried identifier or credentials.
        detail = "stopped after one interactive attempt; " if interactive_done else ""
        raise _captcha_error(response, code, detail)
    # Account absence is negative. After the CAPTCHA is accepted, Samsung answers a known
    # account with status in_progress/completed and an unknown one with 400 "BadRequest":
    # its own sign-in client maps that same non-reCAPTCHA BadRequest to "No accounts found
    # with that ID". CAPTCHA codes are handled above; other new codes stay unknown.
    if response.status_code == 400 and code in NOT_FOUND:
        return Lookup(False)
    if response.status_code not in (200, 201) or data.get("status") not in ("in_progress", "completed"):
        raise _unexpected(response, "Samsung")
    result = Lookup(True)
    if data["status"] == "completed":
        # Do not follow the UI onward: later pages can start verification or a push.
        return result

    try:
        phones = await http.get(f"{CHALLENGES}/{challenge}/phones",
                                headers={**headers, "x-page-name": "/password/reset/verifications/phone-numbers"})
        hints = _json(phones)
    except _VerificationSent:
        raise
    except (RequestError, CheckError):
        result.warning = "Account found, but Samsung's masked phone options could not be read"
        return result
    if phones.status_code != 200 or not isinstance(hints.get("phones"), list):
        result.warning = "Account found, but Samsung's masked phone options could not be read"
        return result
    numbers = []
    for phone in hints["phones"]:
        if not isinstance(phone, dict):
            continue
        number = phone.get("phoneNumber")
        if not isinstance(number, str) or "*" not in number:
            continue
        country = phone.get("countryCode")
        label = f"{number} ({country})" if isinstance(country, str) and country else number
        if label not in numbers:
            numbers.append(label)
    if numbers:
        result.details["Phone (masked)"] = numbers
    return result
