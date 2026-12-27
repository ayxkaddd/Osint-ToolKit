"""Instagram's anonymous account-recovery search, before any recovery action.

This is the lookup step of the web "forgot password" flow: it says whether an
address (or username/phone) has an account and lists the account's masked recovery
options, and it sends nothing. Delivering a code or link is a separate,
reCAPTCHA-gated step (``useCAASubmitReCaptchaActionMutation``) that this check never
performs: no delivery option is selected, and the search response's
``email_send_deferred`` is false. Confirmed silent against a known account.

The request is the one instagram.com's own password-reset page makes
(``CAAIGAccountSearchViewQuery``), preceded by its ScriptedTimelock proof-of-work
challenge (a verifiable-delay puzzle: square ``base`` modulo ``modulus``
``iterations`` times). The page is reached through the normal proxy pool; the app's
``users/lookup`` / ``caa.ar.search`` API is heavily rate-limited and device-attested,
so the web GraphQL path is used instead. The doc_ids may change when Instagram
updates the page.
"""
import json
import re
import uuid

from services.email_accounts import NOT_REGISTERED, REGISTERED, Answer
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient

HOME = "https://www.instagram.com/"
REFERER = "https://www.instagram.com/accounts/password/reset/"
GRAPHQL = "https://www.instagram.com/api/graphql"
APP_ID = "936619743392459"
CHALLENGE_DOC = "27729863049988601"   # ScriptedTimelockChallengeQuery
SEARCH_DOC = "30587703484153380"      # CAAIGAccountSearchViewQuery
MAX_ITERATIONS = 100_000              # the page uses 2000; bound the puzzle so a changed answer can't hang
_LSD_RE = re.compile(r'"LSD",\[\],\{"token":"([^"\\]+)"')
_CSRF_RE = re.compile(r'"csrf_token":"([^"\\]+)"')
_HEX_RE = re.compile(r"\A[0-9a-f]+\Z")


def _solve_timelock(base: str, modulus: str, iterations: int) -> str:
    """base^(2^iterations) mod modulus, the puzzle's single sequential answer."""
    if not (_HEX_RE.match(base) and _HEX_RE.match(modulus)):
        raise CheckError("Instagram's recovery challenge was not in the expected form")
    if not isinstance(iterations, int) or not 1 <= iterations <= MAX_ITERATIONS:
        raise CheckError("Instagram's recovery challenge asked for an unreasonable amount of work")
    return format(pow(int(base, 16), 1 << iterations, int(modulus, 16)), "x")


def _tokens(http: BrowserClient, page: str) -> tuple[str, str]:
    lsd = _LSD_RE.search(page)
    csrf = http.cookie("csrftoken") or (_CSRF_RE.search(page) or [None, ""])[1]
    if not (lsd and csrf) or any(c in (lsd[1] + csrf) for c in "\r\n\x00"):
        raise CheckError("Instagram's recovery page changed or requires a browser challenge")
    return lsd[1], csrf


async def _graphql(http: BrowserClient, name: str, doc: str, variables: dict, lsd: str, csrf: str):
    body = {
        "av": "0", "__d": "www", "__user": "0", "__a": "1", "__comet_req": "7",
        "fb_api_caller_class": "RelayModern", "fb_api_req_friendly_name": name,
        "doc_id": doc, "server_timestamps": "true", "lsd": lsd,
        "variables": json.dumps(variables, separators=(",", ":")),
    }
    return await http.request("POST", GRAPHQL, data=body, headers={
        "Accept-Language": "en-US,en;q=0.9", "X-FB-Friendly-Name": name, "X-FB-LSD": lsd,
        "X-CSRFToken": csrf, "X-IG-App-ID": APP_ID, "X-ASBD-ID": "359341",
        "Origin": "https://www.instagram.com", "Referer": REFERER,
    })


def _first_json(text: str) -> dict:
    try:
        payload = json.loads(text.lstrip().removeprefix("for (;;);").split("\n", 1)[0])
    except ValueError:
        payload = None
    if not isinstance(payload, dict) or payload.get("errors"):
        raise ValueError
    return payload


async def lookup(identifier: str, http: BrowserClient) -> Answer:
    page = await http.get(HOME, headers={"Accept-Language": "en-US,en;q=0.9"})
    if page.status_code != 200:
        raise _unexpected(page, "Instagram")
    lsd, csrf = _tokens(http, page.text)

    challenge = await _graphql(http, "ScriptedTimelockChallengeQuery", CHALLENGE_DOC, {}, lsd, csrf)
    if challenge.status_code != 200:
        raise _unexpected(challenge, "Instagram")
    try:
        puzzle = _first_json(challenge.text)["data"]["caa_account_recovery_content"]["lox_pow_challenge"]
        base, modulus, iterations = puzzle["base"], puzzle["modulus"], puzzle["iterations"]
        mac, token = puzzle["mac"], puzzle["token"]
    except (ValueError, TypeError, KeyError):
        raise _unexpected(challenge, "Instagram") from None
    solution = _solve_timelock(base, modulus, iterations)

    variables = {"params": {
        "account_recovery_entry_point": None, "event_request_id": str(uuid.uuid4()),
        "is_threads": False, "lox_pow_mac": mac, "lox_pow_solution": solution, "lox_pow_token": token,
        "next_uri": "/", "search_query": identifier, "waterfall_id": str(uuid.uuid4()),
    }}
    response = await _graphql(http, "CAAIGAccountSearchViewQuery", SEARCH_DOC, variables, lsd, csrf)
    if response.status_code != 200:
        raise _unexpected(response, "Instagram")
    try:
        result = _first_json(response.text)["data"]["caa_ar_ig_account_search"]
        contacts = result.get("contact_points") or []
        profiles = result.get("profiles") or []
        if (not isinstance(contacts, list) or not isinstance(profiles, list)
                or any(not isinstance(x, dict) for x in contacts + profiles)):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "Instagram") from None

    if not contacts and not profiles:
        error = result.get("error_content")
        description = error.get("description_localized_text") if isinstance(error, dict) else None
        if isinstance(description, str) and description.startswith("No account found"):
            return Answer(NOT_REGISTERED)
        raise _unexpected(response, "Instagram")
    return Answer(REGISTERED, details=_hints(contacts, profiles))


def _hints(contacts: list, profiles: list) -> dict:
    """The masked recovery options Instagram shows, and the account picture when real."""
    details: dict = {}
    options = [c["title"].strip() for c in contacts
               if isinstance(c.get("title"), str) and c["title"].strip()]
    if options:
        details["Recovery options"] = list(dict.fromkeys(options))
    for kind, label in (("SMS", "Phone (masked)"), ("WHATSAPP", "Phone (masked)"), ("EMAIL", "Email (masked)")):
        for c in contacts:
            value = c.get("contact_point")
            if c.get("type") == kind and isinstance(value, str) and "*" in value and label not in details:
                details[label] = value.strip()
    for profile in profiles:
        picture = profile.get("profile_pic_url")
        if isinstance(picture, str) and picture.startswith("https://") and "Picture" not in details:
            details["Picture"] = picture
    return details
