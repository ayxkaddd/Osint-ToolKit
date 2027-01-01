"""Checks in code for shops and apps: Sam's Club, Walmart, SiriusXM, Upwork, DoorDash, adidas Running..."""
import asyncio
import base64
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import quote, unquote, urlencode

import phonenumbers
import pyaes
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from services import cloudflare_solver, mailbox_service, samsung_solver
from services.mailbox_service import CheckError, _unexpected
from services.proxy_pool import other_addresses
from utils.browser_client import BrowserClient, BrowserResponse, RequestError

from .base import Answer, ERROR, NOT_REGISTERED, REGISTERED, SKIPPED, _as_date, setting_on

logger = logging.getLogger(__name__)

# SiriusXM's sign-in identifier step. The site mints an anonymous session with no login (register a
# throwaway device, then open an anonymous session), then GETs identities/status for the typed handle
# (an email or a phone): a known account comes back with its masked recovery email and phone and how it
# signs in, an unknown one is 404. The code it can send is a separate call (the OTP step), never made.
# care.siriusxm.com is behind Imperva, but this runs on the open edge gateway (api.edge-gateway...).
# Sam's Club sign-in "login options" (Walmart's identity GraphQL): typing an address and pressing
# Continue asks GetLoginOptions, which names how the account signs in and shows its masked phone,
# masked email and first/last name before any factor is chosen; the pass code it can send is a
# later, separate call, never made. Email only: a phone handle comes back CREATE_BLOCK even for a
# real number. NOTE (December 2026): both Sam's Club and Walmart hardened identity.{samsclub,walmart}.com
# behind PerimeterX/Akamai. The operator's own IP, once used a little, is turned down with HTTP 444
# "Request Rejected" (and in a browser gets PerimeterX's press-and-hold challenge), but a clean US
# mobile IP is not challenged and answers in ~2 s. So the call runs through the proxy pool in a fresh
# mobile session, trying a few until one gets through (see _shop_account / _elsewhere); no browser is
# used. Walmart no longer returns the options for a registered address - it answers STEP_UP_REQUIRED.
SAMS_GQL = "https://identity.samsclub.com/orchestra/idp/graphql"
SAMS_AT_ONCE, SAMS_ROUNDS = 3, 2     # proxies asked at once when this address is turned down, and how often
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


# Walmart's own sign-in is the same call on the same platform. It answers without its page too.
WALMART_CLIENT = "5f3fb121-076a-45f6-9587-249f0bc160ff"
WALMART_LOGIN = ("https://identity.walmart.com/account/login?client_id=" + WALMART_CLIENT +
                 "&redirect_uri=https%3A%2F%2Fwww.walmart.com%2Faccount%2FverifyToken"
                 "&scope=openid+email+offline_access&tenant_id=elh9ie&state=%2F")


@dataclass(frozen=True)
class Shop:
    """A shop on Walmart's identity platform, as its GetLoginOptions step wants it."""
    name: str
    url: str
    client: str
    callback: str
    headers: dict[str, str]


SAMS = Shop("Sam's Club", SAMS_GQL, SAMS_CLIENT, "https://www.samsclub.com/account/verifyToken", SAMS_HEADERS)
WALMART = Shop("Walmart", "https://identity.walmart.com/orchestra/idp/graphql", WALMART_CLIENT,
               "https://www.walmart.com/account/verifyToken",
               {**SAMS_HEADERS, "Origin": "https://identity.walmart.com", "Referer": WALMART_LOGIN,
                "tenant-id": "elh9ie", "x-o-bu": "WALMART-US", "WM_PAGE_URL": WALMART_LOGIN})


def _sams_blocked(r: BrowserResponse) -> bool:
    """A bot interstitial in place of the answer, so the address is asked from a fresh session
    instead: PerimeterX/Akamai turn a flagged IP down with 403/412/429, 444 "Request Rejected",
    or 456 Forbidden (and sometimes a PerimeterX JSON body)."""
    if r.status_code in (403, 412, 429, 444, 456):
        return True
    head = r.content[:400].lower()
    return any(m in head for m in (b'"appid"', b'"redirecturl"', b'_px', b'perimeterx', b'px-captcha',
                                   b'request rejected', b'support id'))


async def _login_options(email: str, shop: Shop, http: BrowserClient) -> Optional[BrowserResponse]:
    """The answer, or None when the bot check (or the connection) turned the request down."""
    variables = {"input": {"loginId": email.strip(), "loginIdType": "EMAIL", "ssoOptions": {
        "wasConsentCaptured": True, "callbackUrl": shop.callback,
        "clientId": shop.client, "scope": "openid email offline_access", "state": "/"}}}
    body = {"query": SAMS_QUERY, "variables": variables}
    try:
        r = await http.request("POST", shop.url, json=body, headers=shop.headers)
    except RequestError:
        return None
    return None if _sams_blocked(r) else r


async def _elsewhere(ask: Callable[[BrowserClient], Awaitable[Any]]) -> Any:
    """The first answer of ``ask`` among a few other addresses asked at once; None when none got one."""
    async def through(proxy: str) -> Any:
        async with BrowserClient(timeout=8, proxy=proxy) as client:
            return await ask(client)

    asking = [asyncio.create_task(through(proxy)) for proxy in other_addresses(SAMS_AT_ONCE)]
    try:
        for done in asyncio.as_completed(asking):
            if (answer := await done) is not None:
                return answer
        return None
    finally:
        for task in asking:
            task.cancel()
        await asyncio.gather(*asking, return_exceptions=True)


async def _shop_account(email: str, shop: Shop, http: BrowserClient) -> Answer:
    """Whether an account signs in with the address, with its masked phone, masked email,
    name and how it signs in, from the login page's own GetLoginOptions step. Nothing is sent.

    Both Sam's Club and Walmart sit behind PerimeterX/Akamai on their shared identity platform
    (December 2026: the operator's own IP, once used a little, gets HTTP 444 "Request Rejected" and,
    in a browser, a press-and-hold CAPTCHA). A clean US mobile IP is not challenged and answers in
    ~2 s, so the call is made through the proxy pool in a fresh mobile session, trying a few until
    one isn't turned down; the direct connection is only a fallback when no proxy is saved."""
    r = None
    for _ in range(SAMS_ROUNDS):
        if r is None:
            r = await _elsewhere(lambda client: _login_options(email, shop, client))
    if r is None:
        r = await _login_options(email, shop, http)    # no proxy pool: ask on the direct connection
    if r is None:
        raise CheckError(f"{shop.name}'s bot check (PerimeterX) turned every connection down - add a US mobile "
                         "or residential proxy in Settings, or try again in a few minutes")
    try:
        data = json.loads(r.content)
    except ValueError:
        raise _unexpected(r, shop.name) from None
    if r.status_code != 200 or not isinstance(data, dict) or "data" not in data:
        raise _unexpected(r, shop.name)
    gql = (data.get("data") or {}).get("getLoginOptions") or {}
    options = gql.get("loginOptions")
    if shop is WALMART and not isinstance(options, dict):
        # Walmart (December 2026) no longer returns options for a registered address: it answers
        # STEP_UP_REQUIRED (the account exists but needs extra verification before any factor or
        # hint is shown). A free address still comes back with loginOptions (signInPreference CREATE).
        # Anything else is "couldn't tell".
        codes = {e.get("code") for e in (gql.get("errors") or []) if isinstance(e, dict)}
        if "STEP_UP_REQUIRED" in codes:
            return Answer(REGISTERED)
        raise _unexpected(r, shop.name)
    if not isinstance(options, dict) or options.get("loginPreference") == "CREATE_BLOCK" \
            or options.get("signInPreference") == "CREATE":
        return Answer(NOT_REGISTERED)
    ways = (["password"] if options.get("canUsePassword") else []) \
        + (["phone code"] if options.get("canUsePhoneOTP") else []) \
        + (["email code"] if options.get("canUseEmailOTP") else []) \
        + (["passkey"] if options.get("hasPasskeyOnProfile") else [])
    phone = options.get("maskedPhoneNumberDetails") or {}
    last4 = options.get("loginPhoneLastFour") or phone.get("loginPhoneLastFour")
    # only +1 numbers all have one length, which the mask then shows
    mask = "+1 \u2022\u2022\u2022\u2022\u2022\u2022" if str(phone.get("countryCode")) == "1" else "\u2022\u2022\u2022\u2022 "
    prefill = options.get("prefillData") if isinstance(options.get("prefillData"), dict) else {}
    name = " ".join(str(prefill.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
    details = {"Name": name or None, "Phone (masked)": f"{mask}{last4}" if last4 else None,
               "Phone country": phone.get("isoCountryCode") if last4 else None,
               "Email (masked)": options.get("loginMaskedEmailId"), "Signs in with": ways,
               "Country": (options.get("residencyRegion") or {}).get("residencyCountryCode")}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def samsclub(email: str, http: BrowserClient) -> Answer:
    return await _shop_account(email, SAMS, http)


async def walmart(email: str, http: BrowserClient) -> Answer:
    return await _shop_account(email, WALMART, http)


# Troc-Vélo's sign-up form asks whether an address is taken with a token its page carries, padded
# with characters its script cuts off. Cloudflare challenges some addresses, so then others are asked.
# Found through user-scanner (https://github.com/kaifcodec/user-scanner, MIT License, copyright Kaif).
TROC_PAGE = "https://www.troc-velo.com/fr-fr/creation-de-compte/particulier"
TROC_CHECK = "https://api.troc-velo.com/api/users/check_email"


async def _troc_ask(email: str, http: BrowserClient) -> Optional[BrowserResponse]:
    """The answer, or None when Cloudflare (or the connection) turned the request down."""
    try:
        page = await http.request("GET", TROC_PAGE)
        if page.status_code in (403, 429, 503):
            return None
        found = [re.search(name + r'\\?"\s*:\s*\\?"([^"\\]+)', page.text)
                 for name in ("apiCsrfToken", "routeIdentifier", "clientIp")]
        if not all(found):
            raise CheckError("The sign-up page no longer hands out what the check needs: the check needs updating")
        padded, route, address = (m.group(1) for m in found)
        token = padded[24:-48]
        try:
            token = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        except ValueError:
            raise CheckError("The sign-up page's token has changed: the check needs updating") from None
        r = await http.request("POST", TROC_CHECK, json={"email": email.strip()}, headers={
            "Accept": "application/json",       # without it: 406
            "Origin": "https://www.troc-velo.com", "Referer": "https://www.troc-velo.com/",
            "token-signature": token, "route-identifier": route, "ip-forward": address})
    except RequestError:
        return None
    return None if r.status_code in (403, 429, 503) else r


async def trocvelo(email: str, http: BrowserClient) -> Answer:
    r = await _troc_ask(email, http)
    if r is None:
        r = await _elsewhere(lambda client: _troc_ask(email, client))
    if r is None:
        raise CheckError("Blocked by a bot check (Cloudflare) - try again, or save a proxy in Settings to ask through")
    try:
        exists = json.loads(r.content).get("exists")
    except (ValueError, AttributeError):
        exists = None
    if exists is True:
        return Answer(REGISTERED)
    if exists is False:
        return Answer(NOT_REGISTERED)
    raise _unexpected(r, "Troc-Vélo")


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


async def instagram(email: str, http: BrowserClient) -> Answer:
    from services.instagram_accounts import lookup
    return await lookup(email, http)


TYPING_TEACHER = "https://api.typing.com/teachers/auth/find"
TYPING_STUDENT = "https://www.typing.com/apiv1/student/login-username"


async def typingcom(email: str, http: BrowserClient) -> Answer:
    """Typing.com accounts of any kind. Teacher/school/district: the sign-in find endpoint.
    Students: the student sign-in's username step, which names whether an account exists before any
    password is entered (the only 'no account' answer is account_with_email_not_found; anything else
    means the username is taken). No login is attempted and nothing is sent."""
    details: dict[str, Any] = {}
    teacher_found = teacher_absent = False
    teachers = await http.request("POST", TYPING_TEACHER, json={"username": email},
                                  headers={"Origin": "https://teachers.typing.com", "Referer": "https://teachers.typing.com/"})
    try:
        td = json.loads(teachers.content)
    except ValueError:
        td = None
    if isinstance(td, dict):
        data = td.get("data") if isinstance(td.get("data"), dict) else {}
        users = td.get("users") if isinstance(td.get("users"), list) else []
        # the find returns any account on the address (teacher, school admin, student); take the
        # first real record, whatever its role
        record = None
        if data.get("teacher_id") or data.get("id"):
            record = data
        elif users:
            record = next((u for u in users if isinstance(u, dict) and (u.get("teacher_id") or u.get("id"))), None)
        if record:
            teacher_found = True
            if record.get("username"):
                details["Username"] = record["username"]
            uid = record.get("teacher_id") or record.get("id") or record.get("user_id")
            if uid:
                details["User ID"] = uid
            if record.get("role"):
                details["Role"] = record["role"]
            if record.get("login_type"):
                details["Signs in with"] = record["login_type"]
            if record.get("created_at"):
                details["Joined"] = _as_date(record["created_at"])
            if record.get("last_login"):
                details["Last login"] = _as_date(record["last_login"])
        elif td.get("message") == "validations.username_does_not_exists":
            teacher_absent = True

    student_found = student_absent = False
    sd = None
    status = None
    try:
        student = await http.request("POST", TYPING_STUDENT, json={"district_id": None, "username": email},
                                     headers={"Origin": "https://www.typing.com", "Referer": "https://www.typing.com/student/login"})
        sd = json.loads(student.content)
        status = student.status_code
    except (ValueError, RequestException):
        sd = None
    if isinstance(sd, dict):
        if sd.get("username") == "shared.login.account_with_email_not_found":
            student_absent = True
        elif status in (200, 422):     # any other answer means the username step accepted it
            student_found = True
            if not details:            # a student (the teacher find had nothing); keep its record
                if sd.get("username"):
                    details["Username"] = sd["username"]
                if sd.get("user_id"):
                    details["User ID"] = sd["user_id"]
                if sd.get("login_type"):
                    details["Signs in with"] = sd["login_type"]
                details["Account type"] = "student"

    if teacher_found or student_found:
        return Answer(REGISTERED, details=details)
    if teacher_absent and student_absent:
        return Answer(NOT_REGISTERED)
    raise CheckError("Typing.com didn't give a clear answer")


async def apple(email: str, http: BrowserClient) -> Answer:
    """Whether an Apple Account exists (fast, browser-free, via the sign-in identifier step).
    With APPLE_PHONES on, the masked trusted phones are fetched after the search is saved
    (services.apple_phones_auto): that flow is slow (a real browser, Apple's shield, a local
    CAPTCHA solve), so it never holds up this check or the rest of the search."""
    from services import apple_iforgot
    registered = await apple_iforgot.federate_exists(email, http)
    if not registered:
        return Answer(NOT_REGISTERED)
    details = {}
    if setting_on("APPLE_PHONES") and apple_iforgot.configured():
        from services.apple_phones_auto import PENDING
        details["Phone (masked)"] = PENDING
    return Answer(REGISTERED, details=details)


async def snapchat_browser(email: str, http: BrowserClient) -> Answer:
    from services.snapchat_accounts import lookup_email
    return await lookup_email(email, http)


async def lidl_email(email: str, http: BrowserClient) -> Answer:
    from services.lidl_accounts import email_lookup
    return await email_lookup(email, http)


async def bbc(email: str, http: BrowserClient) -> Answer:
    from services.bbc_accounts import lookup
    return await lookup(email, http)


async def amazon(email: str, http: BrowserClient) -> Answer:
    from services.amazon_accounts import lookup
    return await lookup(email, http)


async def tripcom(email: str, http: BrowserClient) -> Answer:
    from services.tripcom_accounts import lookup
    return await lookup(email, http)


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


# Zillow's mobile app (com.zillow.android.zillowmap) checks whether an address has an account
# before it shows the password or sign-up screen: POST /web-services/GetUserStatus with the
# address, which answers a small protobuf (GetUserStatusResult) naming the account's status and,
# for a social account, how it signs in. Nothing is sent - it is the pre-login status step.
# Zillow's website sits behind PerimeterX (every auth call 403s), but the mobile web-services host
# is not challenged from a clean US mobile IP, so the check runs through the proxy pool.
ZILLOW_URL = "https://zm.zillow.com/web-services/GetUserStatus"
ZILLOW_ZWSID = "X1-ZWz1c2fz2pfk7f_6r0dc"            # the app's embedded Zillow Web Services id
# GetUserStatusResult.UserStatus (from the app's auth/GetUserStatusResult.proto)
ZILLOW_STATUS = {1: "Zillow account (password)", 2: "Zillow account (passwordless)",
                 3: "External sign-in account"}
ZILLOW_EXTERNAL = {0: "Facebook", 1: "Google"}
ZILLOW_NO_ACCOUNT = 4                                # NO_ACCOUNT; 0 is STATUS_UNKNOWN


def _protobuf_fields(data: bytes) -> dict[int, list]:
    """A flat protobuf into {field_number: [values]}: varints as ints, length-delimited as bytes.
    Small and total - enough for GetUserStatusResult (a few varints and one packed enum list)."""
    out: dict[int, list] = {}
    i, n = 0, len(data)

    def varint() -> Optional[int]:
        nonlocal i
        val = shift = 0
        while i < n:
            b = data[i]
            i += 1
            val |= (b & 0x7F) << shift
            if not b & 0x80:
                return val
            shift += 7
        return None

    while i < n:
        tag = varint()
        if tag is None:
            break
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            v = varint()
            if v is None:
                break
            out.setdefault(field, []).append(v)
        elif wire == 2:
            ln = varint()
            if ln is None or i + ln > n:
                break
            out.setdefault(field, []).append(data[i:i + ln])
            i += ln
        elif wire == 5:
            i += 4
        elif wire == 1:
            i += 8
        else:
            break
    return out


async def zillow(email: str, http: BrowserClient) -> Answer:
    query = urlencode({"locale": "en_US", "zws-id": ZILLOW_ZWSID,
                       "client": "com.zillow.android.zillowmap",
                       "device": str(uuid.uuid4()), "deviceType": "gcm"})
    try:
        r = await http.request("POST", f"{ZILLOW_URL}?{query}", data={"email": email},
                               headers={"Accept": "application/x-protobuf",
                                        "User-Agent": "ZillowMap/9.10 (Android)"})
    except RequestError as e:
        raise CheckError(f"Zillow's mobile web-services host couldn't be reached ({e}) - a US "
                         "mobile or residential proxy is needed") from None
    if r.status_code != 200 or "protobuf" not in (r.headers.get("content-type") or ""):
        raise _unexpected(r, "Zillow")
    fields = _protobuf_fields(r.content)
    status = (fields.get(4) or [None])[0]            # userStatus enum
    if status is None or not isinstance(status, int):
        raise _unexpected(r, "Zillow")
    if status == ZILLOW_NO_ACCOUNT:
        return Answer(NOT_REGISTERED)
    if status not in ZILLOW_STATUS:                  # 0 STATUS_UNKNOWN or anything new: couldn't tell
        raise _unexpected(r, "Zillow")
    ways = ZILLOW_STATUS[status]
    external = []
    for item in fields.get(5, []):                   # externalAuthTypes: packed or repeated enum
        vals = [b for b in item] if isinstance(item, (bytes, bytearray)) else [item]
        external += [ZILLOW_EXTERNAL.get(v, f"type {v}") for v in vals]
    details = {"Signs in with": ways,
               "External sign-in": external or None,
               "Region": "Canada" if (fields.get(6) or [0])[0] else None}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def nytimes(email: str, http: BrowserClient) -> Answer:
    from services.nytimes_accounts import lookup
    return await lookup(email, http)


async def rambler(email: str, http: BrowserClient) -> Answer:
    from services.rambler_smtp import lookup
    return await lookup(email, http)


LIFE360_LOOKUP = "https://api-cloudfront.life360.com/v3/users/lookup"
# the public client credential baked into Life360's own sign-up page (not a login of the
# operator's): valid on its own, with no bearer token, for every address or number
LIFE360_BASIC = "Basic OWE5MDc4YTcxMjRkNjFkYjc1NGNjNzI4NjY2OTRkNWYwNDk2ODY2NDA6NjA2Nzk3MzkwODViYmMxZWY2ZjQyZjlmMDc3YjIwNTA"


def _life360_read(response: BrowserResponse, data: Any) -> Answer:
    if response.status_code == 200 and isinstance(data, dict) and isinstance(data.get("user"), dict):
        name = str(data["user"].get("firstName") or "").strip()
        return Answer(REGISTERED, details={k: v for k, v in {
            "First letters of the name": name or None, "Signs in with": data.get("loginMethod")}.items()
            if v is not None})
    if response.status_code == 404 and isinstance(data, dict) and "not found" in str(data.get("errorMessage") or "").lower():
        return Answer(NOT_REGISTERED)
    if response.status_code == 400 and isinstance(data, dict) and "not valid" in str(data.get("errorMessage") or "").lower():
        raise CheckError("Life360 didn't recognise this number's format")
    raise _unexpected(response, "Life360")


async def life360_phone(e164: str, http: BrowserClient) -> Answer:
    """Life360's own account-lookup endpoint (its sign-up page's public client credential, not a
    login of the operator's): registered or not, the first letters of the name and whether the
    account signs in by phone or email. Read-only; nothing is sent."""
    number = phonenumbers.parse(e164, None)
    query = urlencode({"countryCode": str(number.country_code),
                       "phone": phonenumbers.national_significant_number(number)})
    response = await http.request("GET", f"{LIFE360_LOOKUP}?{query}",
                                  headers={"Authorization": LIFE360_BASIC, "Accept": "application/json"})
    try:
        data = json.loads(response.content)
    except ValueError:
        data = None
    return _life360_read(response, data)
