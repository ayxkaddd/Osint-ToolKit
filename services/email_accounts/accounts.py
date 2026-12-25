"""Checks in code for services and mail providers: GitLab, Stripe's Link, Microsoft, AliExpress, npm, Google..."""
import asyncio
import base64
import hashlib
import json
import re
import time
import uuid
from typing import Any, Optional
from urllib.parse import quote

import pyaes

from services import mailbox_service
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient, RequestError
from utils.config import get_setting

from .base import Answer, NOT_REGISTERED, REGISTERED, SKIPPED, _as_date, _bearer, logger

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
    message = re.sub(r"<[^<>]+>", "", str(answer.get("message") or "")).strip()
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
