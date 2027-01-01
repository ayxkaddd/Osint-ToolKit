"""Phone accounts: the sites a phone number is registered on, the Email accounts engine for numbers.

Each site is asked the way its own sign-in page ("does this account exist?") or sign-up page
("is this number taken?") asks when a number is typed and Continue is pressed. Phone flows are
SMS-first, so the rules are stricter than for addresses: never a call that sends an SMS, a voice
or flash call, a messenger code or a push (send_code, otp, verify/start, "log in with a code",
magic links), never a password reset or a sign-up that could go through. Samsung reads only
recovery options, stopping before account verification or sending anything. A check
is added only once the site's script shows what the call does, and its whole answer is read for
signs that something went out (sms_sent, resend_after, code_length, verification_id).

Duolingo and FitOn reuse the email integrations' contact matching with a phone instead
of an address. They use the same sessions and settings, directly and never in a self-test.
Contact sync can suggest the operator's account to the owner, so these sessions should be
throwaways. Privacy-hidden or unmatched contacts say couldn't tell, never not registered.

The checks are data (services/phone_checks.yaml, the same format as services/email_checks.yaml,
read by email_accounts.data_check) or code (below). A data check's request can use the number in
the shapes sites take it (``number_values``): {e164} +380501234567, {digits} 380501234567,
{cc} 380, {nsn} 501234567, {national} 0501234567, {intl} +380 50 123 4567, {region} UA,
{md5}/{sha256} of {e164}, {ms} the time in ms, {random} a made-up name. ``countries: [UA, ...]``:
a number from elsewhere is not asked (skipped), never "not registered".

The number must carry its country code (+ or 00): a region is never guessed.

Self-test, as Email accounts': a made-up number in the US 555-0100..0199 range, which is kept
for fiction (Ofcom's UK drama numbers are turned down as not a mobile by the sites), and a
check's ``known`` number, only ever a fictional or public business one. Results in
assets/phone-check-health.json.

Microsoft and Zoho were found through watson (https://github.com/morvein/watson, by morvein,
ported with the author's permission; its Zoho lookup is from user-scanner, MIT, copyright Kaif),
tried live and written again here. Watson's Microsoft request lets Authenticator be asked
(isRemoteNGCSupported); here every prompt is off (email_accounts.MS_SILENT).

Run from the command line: python -m services.phone_accounts check +NUMBER [CHECK-ID...]
                           python -m services.phone_accounts selftest [CHECK-ID...]
                           python -m services.phone_accounts docs (writes docs/phone_modules.md)
"""
import asyncio
import hashlib
import json
import logging
import random
import re
import string
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Optional

import phonenumbers
import yaml

from services import email_accounts, facebook_accounts, lidl_accounts, okru_accounts, snapchat_accounts
from services.email_accounts.shops import life360_phone
from services.email_accounts import (BLOCKED, ERROR, MISSES, NOT_REGISTERED, OK, REGISTERED, SAYS_YES, SKIPPED,
                                     Answer, Check, CheckError, Health, _ask, _result)
from utils.browser_client import BrowserClient

logger = logging.getLogger(__name__)

CHECKS_FILE = Path(__file__).with_name("phone_checks.yaml")
HEALTH_FILE = Path("assets/phone-check-health.json")
DOCS_FILE = Path(__file__).parents[1] / "docs" / "phone_modules.md"
MAX_PARALLEL = 64

# US numbers 555-0100 through 555-0199 are kept for fiction in every area code; a made-up
# number takes one in a big area code (Ofcom's 07700 900xxx are turned down as invalid)
FICTIONAL_AREAS = ("212", "312", "415", "617", "713", "206", "305", "404", "503", "702")


def parse(value: str) -> Optional[phonenumbers.PhoneNumber]:
    """A number written with its country code (+ or 00), else None."""
    value = (value or "").strip()
    if value.startswith("00"):
        value = "+" + value[2:]
    if not value.startswith("+") or len(re.sub(r"\D", "", value)) > 15:
        return None
    try:
        number = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        return None
    return number if phonenumbers.is_possible_number(number) else None


def valid_phone(value: str) -> Optional[str]:
    """The number in E.164 (+380501234567), or None."""
    number = parse(value)
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164) if number else None


def number_values(e164: str) -> dict[str, str]:
    """What a check's request can use: the number in each shape sites take it."""
    number = phonenumbers.parse(e164, None)
    national = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL)
    return {"e164": e164, "digits": e164.lstrip("+"), "cc": str(number.country_code),
            "nsn": phonenumbers.national_significant_number(number),
            "national": re.sub(r"\D", "", national),
            "intl": phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
            "region": phonenumbers.region_code_for_number(number) or "",
            "md5": hashlib.md5(e164.encode()).hexdigest(), "sha256": hashlib.sha256(e164.encode()).hexdigest(),
            "ms": str(int(time.time() * 1000)), "random": "".join(random.choices(string.ascii_lowercase, k=10)),
            # the providers' templates (clerk:, cognito:) are written for an address: the number in its place
            "email": e164}


def made_up_number() -> str:
    return f"+1{random.choice(FICTIONAL_AREAS)}55501{random.randint(0, 99):02d}"


def phone_check(spec: dict[str, Any]) -> Check:
    """A YAML check, asked with the number's values; with ``countries``, only numbers from there."""
    spec = email_accounts.expand(spec)
    if spec.get("provider") == "clerk":
        # a user Clerk finds by number names the address it can send a code to, masked (the
        # phone factor is the number asked)
        details = {k: v for k, v in spec["details"].items() if k != "Phone (masked)"}
        spec["details"] = {"Email (masked)": "response.supported_first_factors[strategy=email_code].safe_identifier",
                           **details}
    check = email_accounts.data_check(spec, number_values)
    countries = sorted({str(c).upper() for c in spec.get("countries") or []})
    if countries:
        asked = check.run

        async def run(e164: str, http: BrowserClient) -> Answer:
            if number_values(e164)["region"] not in countries:
                return Answer(SKIPPED, "Only for numbers from " + ", ".join(countries))
            return await asked(e164, http)

        check.run = run
    return check


# ---------------------------------------------------------------------------
# Checks that need code
# ---------------------------------------------------------------------------

async def microsoft(e164: str, http: BrowserClient) -> Answer:
    """A Microsoft account that signs in with the number, from login.live.com's own question when
    a number is typed (GetCredentialType with checkPhones), every prompt off: no code, no
    Authenticator push, no passkey. Only that one silent answer is read; the masked sign-in
    addresses come only in the answer that may send a code, so they aren't asked."""
    d = await email_accounts.ms_credential_type(http, e164, phone=True)
    if d.get("ThrottleStatus") not in (0, None):
        raise CheckError("Rate limited by Microsoft - try again later")
    if d.get("ErrorHR"):
        raise CheckError(f"Microsoft didn't take the number (error {d['ErrorHR']})")
    exists = d.get("IfExistsResult")
    if exists == 1:
        return Answer(NOT_REGISTERED)
    if exists not in (0, 5, 6):
        raise CheckError(f"Unexpected answer from Microsoft (IfExistsResult {exists})")
    credentials = d.get("Credentials") if isinstance(d.get("Credentials"), dict) else {}
    # Display is the account's sign-in name as Microsoft shows it: an address (masked or not) is kept,
    # the number echoed back is not
    display = str(d.get("Display") or "").strip()
    email = display if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", display) else None
    details = {"Email": email, "Signs in with": email_accounts.ms_sign_in_ways(credentials),
               "Passwordless": True if credentials.get("IsPasswordDisabled") else None}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def siriusxm(e164: str, http: BrowserClient) -> Answer:
    """SiriusXM's sign-in identifier step with the number (email_accounts.siriusxm_status): a US
    account's masked recovery email and phone and how it signs in, or not registered. SiriusXM is a
    North American service, so a number from elsewhere is skipped, never called "not registered"."""
    if phonenumbers.region_code_for_number(phonenumbers.parse(e164, None)) not in ("US", "CA"):
        return Answer(SKIPPED, "SiriusXM is a US and Canada service")
    return await email_accounts.siriusxm_status(e164, http)


async def aliexpress(e164: str, http: BrowserClient) -> Answer:
    """AliExpress's login "next step" (email_accounts.aliexpress) with the number as the passport:
    log in (an account) or register (none). The code it sends an account is a separate call."""
    return await email_accounts.aliexpress(e164, http)


async def caratlane(e164: str, http: BrowserClient) -> Answer:
    from services.caratlane_accounts import phone_lookup
    return await phone_lookup(e164, http)


def _seen(status: Any) -> Optional[str]:
    """A Telegram user's last seen, as their privacy lets others see it."""
    name = type(status).__name__ if status is not None else ""
    if name == "UserStatusOnline":
        return "online"
    if name == "UserStatusOffline" and getattr(status, "was_online", None):
        return status.was_online.strftime("%Y-%m-%d %H:%M UTC")
    return {"UserStatusRecently": "recently", "UserStatusLastWeek": "within a week",
            "UserStatusLastMonth": "within a month"}.get(name)


async def telegram(e164: str, http: BrowserClient) -> Answer:
    """With the operator's Telegram session (the one Funstat and VK history use), the account a number
    belongs to, by contacts.resolvePhone: what a t.me/+<number> link resolves to. Nothing is added to
    the operator's contacts and nothing reaches the person. Telegram answers only for accounts whose
    "who can find me by my number" allows everybody, so no answer is "couldn't tell", never "not
    registered"."""
    from utils import telegram_client
    if not telegram_client.is_configured():
        return Answer(SKIPPED, "Needs Telegram: set TG_API_ID and TG_API_HASH in Settings and log in")
    try:
        client = await telegram_client.ensure_connected()
    except telegram_client.TelegramNotAuthorized:
        return Answer(SKIPPED, "Telegram isn't logged in (open the Telegram login page)")
    from telethon import errors
    from telethon.tl.functions.contacts import ResolvePhoneRequest
    try:
        resolved = await client(ResolvePhoneRequest(phone=e164.lstrip("+")))
    except errors.PhoneNotOccupiedError:
        raise CheckError("No Telegram account found: none on this number, or its owner lets only "
                         "contacts find them by number") from None
    except errors.FloodWaitError as e:
        raise CheckError(f"Telegram is limiting number lookups: try again in {max(1, e.seconds // 60)} min") from None
    except errors.RPCError as e:
        raise CheckError(f"Telegram didn't answer ({e.__class__.__name__})") from None
    user = next((u for u in resolved.users or [] if getattr(u, "id", None) == getattr(resolved.peer, "user_id", None)),
                (resolved.users or [None])[0])
    if user is None:
        raise CheckError("Telegram answered without an account")
    usernames = [u.username for u in getattr(user, "usernames", None) or [] if getattr(u, "username", None)]
    username = user.username or (usernames[0] if usernames else None)
    details = {
        "Name": " ".join(p for p in (user.first_name, user.last_name) if p) or None,
        "Username": username, "Other usernames": [u for u in usernames if u != username] or None,
        "User ID": str(user.id), "Last seen": _seen(user.status),
        "Profile photo": True if getattr(user, "photo", None) else None,
        "Premium": True if getattr(user, "premium", False) else None,
        "Verified": True if getattr(user, "verified", False) else None,
        "Bot": True if getattr(user, "bot", False) else None,
        "Marked as scam": True if getattr(user, "scam", False) or getattr(user, "fake", False) else None}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})},
                  url=f"https://t.me/{username}" if username else None)


async def teams(e164: str, http: BrowserClient) -> Answer:
    """With the operator's personal Teams session (TEAMS_TOKEN + TEAMS_SKYPE_TOKEN, teams.live.com),
    Teams' "new chat" people search by number: the name and account behind it. A directory lookup:
    nothing reaches the person, no chat is started. A work account's search (externalsearchv3)
    takes addresses only."""
    token = email_accounts._teams_token(email_accounts.get_setting("TEAMS_TOKEN"))
    skype = email_accounts._bearer(email_accounts.get_setting("TEAMS_SKYPE_TOKEN"))
    if not token or not skype:
        return Answer(SKIPPED, "Needs a personal Teams session: TEAMS_TOKEN and TEAMS_SKYPE_TOKEN from "
                               "teams.live.com (Settings, Sessions)")
    origin = "https://teams.live.com"
    headers = {"Authorization": f"Bearer {token}", "x-skypetoken": skype, "Accept": "application/json",
               "ms-ic3-product": "tfl", "ms-ic3-additional-product": "Sfl", "Origin": origin, "Referer": origin + "/"}
    response = await http.request("POST", email_accounts.TEAMS_LIVE_SEARCH, json={"emails": [], "phones": [e164]},
                                  headers=headers)
    if response.status_code == 401:
        raise CheckError("Your Teams token has expired (they last about a day): copy a new one into "
                         "TEAMS_TOKEN in Settings")
    if response.status_code != 200:
        raise email_accounts._unexpected(response, "Teams")
    try:
        users = json.loads(response.text)
    except ValueError:
        raise email_accounts._unexpected(response, "Teams") from None
    found = (next(iter(users.values()), None) if len(users) == 1 else users.get(e164)) if isinstance(users, dict) else None
    found = found if isinstance(found, dict) else {}
    if found.get("status") not in ("Success", "NotFound"):
        raise CheckError(f"Teams couldn't search ({found.get('status') or 'no answer'}): copy a new "
                         "TEAMS_SKYPE_TOKEN (x-skypetoken, it lasts 8 hours) into Settings")
    profiles = [u for u in found.get("userProfiles") or [] if isinstance(u, dict)]
    if not profiles:
        return Answer(NOT_REGISTERED)
    user = profiles[0]
    name = user.get("displayName") or " ".join(str(user[k]) for k in ("givenName", "surname") if user.get(k))
    upn = str(user.get("userPrincipalName") or user.get("email") or "")
    details = {"Name": name or None, "Email": upn if "@" in upn else None, "Account": user.get("type"),
               "Object ID": user.get("objectId"), "Picture": user.get("imageUri")}
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "", [], {})})


async def voxer(e164: str, http: BrowserClient) -> Answer:
    # Voxer's people search takes a number with its country code, as the web app sends it
    return await email_accounts.voxer_lookup(e164, http)


async def duolingo(e164: str, http: BrowserClient) -> Answer:
    return await email_accounts.duolingo(e164, http, phone=True)


async def fiton(e164: str, http: BrowserClient) -> Answer:
    if not email_accounts._bearer(email_accounts.get_setting("FITON_TOKEN")):
        return Answer(SKIPPED, "Needs your FitOn session (Settings > Email accounts, FitOn session)")
    details = await email_accounts.fiton_contact_profile(e164, http, phone=True)
    if not details:
        raise CheckError("No FitOn contact matched this number; the account may not allow phone discovery")
    return Answer(REGISTERED, details={k: v for k, v in details.items() if v not in (None, "")})


async def samsung(e164: str, http: BrowserClient) -> Answer:
    # Samsung's current IAM form accepts phone IDs only from these countries, as
    # national digits (its isValidPhoneNumber validates against KR, IN and CN).
    # A phone attached only as a security contact is not a phone sign-in ID.
    values = number_values(e164)
    if values["region"] not in {"KR", "IN", "CN"}:
        return Answer(SKIPPED, "Samsung phone sign-in IDs are supported only in South Korea, India and China")
    number = phonenumbers.parse(e164, None)
    if not phonenumbers.is_valid_number(number) or phonenumbers.number_type(number) not in (
            phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE):
        raise CheckError("Samsung requires a valid mobile phone sign-in ID")
    # libphonenumber includes India's domestic dialling prefix (0) in NATIONAL;
    # Samsung's phone ID is the ten-digit mobile number. Korea retains its 010.
    account = values["nsn"] if values["region"] == "IN" else values["national"]
    return await email_accounts.samsung(account, http)


CODE_CHECKS = [
    Check("caratlane_phone", "CaratLane", "caratlane.com", "shopping", "signin", caratlane,
          direct=True, self_test=False, timeout=75,
          returns="Registered or not, available sign-in methods",
          needs="Playwright and Lightpanda (python scripts/install_lightpanda.py)",
          note="Anonymous page bootstrap and one userExistence query, with separate national "
               "number and country code. All automatic page POSTs are blocked; no OTP or login"),
    Check("snapchat", "Snapchat", "snapchat.com", "social", "signin", snapchat_accounts.lookup,
          direct=True, self_test=False, timeout=90.0,
          returns="Registered or not, from an explicit password challenge or account-not-found response",
          needs="SNAPCHAT_BROWSER_ENABLED and Chrome/Chromium (optional SNAPCHAT_BROWSER_BIN)",
          note="Headless browser runs Snapchat's own CAPTCHA flow. Only one identifier lookup and "
               "up to two native CAPTCHA answers; final response withheld before password/OTP actions. "
               "Runs directly and serially; never automatically self-tested"),
    Check("lidl", "Lidl", "lidl.com", "shopping", "recovery_options", lidl_accounts.lookup,
          steps=True, self_test=False, follow_redirects=False,
          returns="Email/phone hints, available sign-in methods",
          note="Lidl ID sign-in-method lookup only, using the German storefront client; no code is "
               "requested. Goes through the proxy pool; availability can depend on the proxy's region"),
    Check("okru", "OK.ru", "ok.ru", "social", "recovery_options", okru_accounts.lookup,
          steps=True, self_test=False, follow_redirects=False,
          returns="Masked name, phone/email hints, age, join date when available",
          note="Anonymous account search and recovery-options page only; no code or password attempt. "
               "Goes through the proxy pool; a proxy is needed where OK.ru is blocked"),
    Check("facebook", "Facebook", "facebook.com", "social", "recovery_options", facebook_accounts.lookup,
          steps=True, self_test=False, follow_redirects=False,
          returns="Name, picture, number of matching accounts",
          note="Anonymous account search only. No recovery link is opened or delivery option selected; "
               "no code is requested. Hidden profiles can limit the details returned"),
    Check("duolingo", "Duolingo", "duolingo.com", "learning", "signin", duolingo,
          direct=True, self_test=False, timeout=90.0,
          returns="Username, name, picture, place, bio, join date, streak, total XP, courses, Super, user ID",
          needs="DUOLINGO_JWT or DUOLINGO_AUTOCREATE (shared with Email accounts)",
          note="Phone contact sync using the shared Duolingo session pool and optional auto-create. "
               "No match is couldn't tell; contact discovery can be disabled. "
               "The owner may see the session's account suggested"),
    Check("fiton", "FitOn", "fitonapp.com", "health", "signin", fiton, direct=True, self_test=False,
          returns="Username, picture, city, birthday, gender, FitOn ID",
          needs="FITON_TOKEN (shared with Email accounts)",
          note="Phone contact sync using your FitOn session. No match is couldn't tell; contact discovery "
               "can be disabled. The owner may see the session's account suggested"),
    Check("samsung", "Samsung", "account.samsung.com", "tech", "recovery_options", samsung,
          steps=True, self_test=False, timeout=600.0, follow_redirects=False,
          returns="Registered or not; masked phone options when available",
          needs="Samsung solver choice in Settings (shared with Email accounts): free headless, free headed, or paid Anti-captcha",
          note="Phone sign-in IDs in South Korea, India and China only, not security-only numbers; "
               "recovery options only, no account-verification code or reset; free browser modes use local "
               "audio solving and up to three saved proxy sessions, with no direct fallback when proxies are saved. "
               "Headed mode needs a display on the app host; paid mode needs an API key and up to three billed tasks. "
               "No automatic provider fallback or guaranteed success rate; "
               "never automatically self-tested"),
    Check("voxer", "Voxer", "voxer.com", "communication", "signin", voxer, direct=True, self_test=False,
          returns="Name, username, picture, user ID",
          needs="`VOXER_SESSION_KEY` + `VOXER_ROUTER` (your Voxer web session, set under Email accounts); "
                "optional `VOXER_COOKIES`; not asked without the key and router",
          note="With your Voxer session: the profile behind a number, from Voxer's people search"),
    Check("telegram", "Telegram", "telegram.org", "communication", "signin", telegram, direct=True, self_test=False,
          returns="Name, username, user ID, last seen, premium, verified",
          needs="The Telegram session (TG_API_ID, TG_API_HASH and the Telegram login)",
          note="contacts.resolvePhone with the operator's session (a t.me/+number link); only accounts that "
               "let everybody find them by number answer, so no answer is couldn't tell"),
    Check("teams", "Microsoft Teams", "teams.live.com", "work", "signin", teams, direct=True, self_test=False,
          returns="Name, sign-in address, account kind",
          needs="TEAMS_TOKEN and TEAMS_SKYPE_TOKEN (a personal Teams session)",
          note="Teams' people search by number with the operator's personal Teams session"),
    Check("aliexpress", "AliExpress", "aliexpress.com", "shopping", "signin", aliexpress, steps=True,
          returns="Registered or not",
          note="AliExpress's login next step with the number (LOGIN or REGISTER); the code it sends is a "
               "separate call, never made"),
    Check("microsoft", "Microsoft", "microsoft.com", "email", "signin", microsoft, steps=True,
          returns="The sign-in address when Microsoft shows it (masked or not), how the account signs in",
          note="A Microsoft account (Outlook, Skype, Xbox) with the number as a sign-in name; login.live.com's "
               "identifier step, every prompt off"),
    Check("life360", "Life360", "life360.com", "social", "signin", life360_phone, direct=True, self_test=False,
          returns="First letters of the name, Signs in with",
          note="Life360's own account-lookup endpoint (a public client credential, not a login of the operator's). "
               "Registered or not, the first letters of the name and whether the account signs in by phone or "
               "email. Not self-tested: some of the fictional 555-01xx test numbers are real Life360 accounts"),
    Check("siriusxm", "SiriusXM", "siriusxm.com", "music", "signin", siriusxm, steps=True, self_test=False,
          returns="Masked recovery email and phone, how the account signs in",
          note="SiriusXM's sign-in identifier step with the number, on the open edge gateway: an anonymous "
               "session, then identities/status. The OTP it can send is a separate call, never made"),
]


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
                    checks.append(phone_check(spec))
                except (KeyError, TypeError) as e:
                    logger.warning("Phone check %s can't be read: %s", spec.get("id") if isinstance(spec, dict) else spec, e)
        except (OSError, yaml.YAMLError) as e:
            logger.warning("Phone checks can't be read: %s", e)
        _loaded.update(mtime=mtime, checks=checks)
    return _loaded["checks"] + CODE_CHECKS


def find_checks(ids: Optional[list[str]]) -> list[Check]:
    checks = all_checks()
    if not ids:
        return checks
    wanted = {i.strip().lower() for i in ids}
    return [c for c in checks if c.id in wanted]


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

health = Health(HEALTH_FILE)


async def test_check(check: Check, http: BrowserClient) -> dict[str, Any]:
    """What the self-test says about one check: a made-up number, then its known ones."""
    email_accounts.SELF_TESTING.set(True)
    fake = await _ask(check, made_up_number(), http)
    if fake.status == REGISTERED:
        # testers sign up with 555 numbers too (Zoho has some): one more before calling it a liar
        fake = await _ask(check, made_up_number(), http)
    if fake.status == SKIPPED:
        return {"status": SKIPPED, "detail": fake.reason, "at": time.time()}
    known = None
    for number in check.known:
        known = await _ask(check, number, http)
        if known.status == REGISTERED:
            break
    if fake.status == REGISTERED:
        status, detail = SAYS_YES, "A made-up number came back as registered: every answer would be wrong"
    elif fake.status == ERROR or (known and known.status == ERROR):
        status, detail = BLOCKED, (fake.reason if fake.status == ERROR else known.reason if known else None)
    elif known is None:
        status, detail = OK, "No known number to test with: only made-up ones are checked"
    elif known.status != REGISTERED:
        status, detail = MISSES, "A number registered there came back as not registered"
    else:
        status, detail = OK, None
    return {"status": status, "at": time.time(), **({"detail": detail} if detail else {})}


async def self_test(ids: Optional[list[str]] = None, only_due: bool = False) -> dict[str, dict[str, Any]]:
    checks = [c for c in find_checks(ids) if c.self_test and (not only_due or health.due(c))
              and email_accounts.gate_ok(c)]
    if not checks:
        return {}
    results: dict[str, dict[str, Any]] = {}
    async with BrowserClient(timeout=15) as http, BrowserClient(timeout=15, direct=True) as direct:
        limit = asyncio.Semaphore(4)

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
    await asyncio.sleep(email_accounts.START_DELAY + 60)
    while True:
        if site_health.enabled():
            try:
                await self_test(only_due=True)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning("Phone checks self-test failed: %s", e)
        await asyncio.sleep(email_accounts.ROUND_EVERY)


def checks_status() -> list[dict[str, Any]]:
    out = []
    for check in all_checks():
        entry = health.get(check.id) or {}
        out.append({**check.info(), "health": entry.get("status"), "health_detail": entry.get("detail"),
                    "tested_at": entry.get("at")})
    return out


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

async def search(phone: str, ids: Optional[list[str]] = None) -> AsyncIterator[dict[str, Any]]:
    """Events as the sites answer: started, site_result (one per check), site_slow (a check that
    is taking long), completed. ``phone`` in E.164 (valid_phone); ``ids``: only these checks (a re-check)."""
    checks = find_checks(ids)
    if not ids:                                   # an opt-in family stays out unless its toggle is on
        checks = [c for c in checks if email_accounts.gate_ok(c)]
    left_out = [c for c in checks if not health.usable(c)]
    checks = sorted((c for c in checks if health.usable(c)), key=email_accounts.slow_first)
    started = time.monotonic()
    yield {"event_type": "started", "data": {"phone": phone, "checks": [c.id for c in checks],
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
                with email_accounts.tell_when_slow(check, lambda site: queue.put_nowait(("site_slow", site))):
                    answer = await _ask(check, phone, direct if check.direct else http)
                if answer.status == NOT_REGISTERED and (health.get(check.id) or {}).get("status") == MISSES:
                    answer = Answer(ERROR, "Says not registered, but its last self-test missed a number "
                                           "registered there, so that isn't trusted")
                await queue.put(("site_result", _result(check, answer, int((time.monotonic() - began) * 1000))))

        tasks = [asyncio.create_task(one(c)) for c in checks]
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
    yield {"event_type": "completed", "data": {**counts, "phone": phone,
                                               "duration": round(time.monotonic() - started, 1)}}


# ---------------------------------------------------------------------------
# Docs
# ---------------------------------------------------------------------------

def docs() -> str:
    """docs/phone_modules.md: every check, how it asks and what it returns (``docs`` on the command
    line writes it; a test keeps it in step with the checks)."""
    rows = []
    for c in sorted(all_checks(), key=lambda c: (c.category, c.name.lower())):
        spec = c.spec or {}
        if c.spec:
            returns = ", ".join(spec.get("details") or {}) or "Registered or not"
            asks = email_accounts.ASKS.get(spec.get("provider") or c.method, c.method)
        else:
            returns, asks = c.returns or "Registered or not", f"Code ({email_accounts.ASKS.get(c.method, c.method).lower()})"
        note = "; ".join(x for x in (c.note, "only numbers from " + ", ".join(spec["countries"])
                                     if spec.get("countries") else "") if x)
        rows.append(f"| [{email_accounts._cell(c.name)}](https://{c.site}) | `{c.id}` | {asks} | "
                    f"{email_accounts._cell(returns)} | {email_accounts._cell(note)} |")
    return "\n".join([
        "# Phone modules",
        "",
        "<!-- Made by `python -m services.phone_accounts docs` from services/phone_checks.yaml and the",
        "     code checks in services/phone_accounts.py. Don't edit by hand: a test fails when it's out of step. -->",
        "",
        f"The Phone accounts module (`/phone-accounts`) asks {len(rows)} sites whether a phone number is "
        "registered there, through sign-in, sign-up, read-only recovery options or contact matching. "
        "No verification code, call, password reset or target account sign-up is requested. Contact matching "
        "uses the same sessions as Email accounts and may suggest the session's account to the owner; "
        "use throwaways. An unmatched contact is couldn't tell, because privacy settings can hide it. Each "
        "answer is registered, not registered, couldn't tell (with why) or not asked. The number must "
        "carry its country code.",
        "",
        "| Site | ID | Asks | Returns | Note |",
        "|---|---|---|---|---|",
        *rows,
    ]) + "\n"


async def _cli(args: list[str]) -> None:
    if args[:1] == ["check"] and len(args) > 1 and valid_phone(args[1]):
        async for event in search(valid_phone(args[1]) or "", args[2:] or None):
            if event["event_type"] == "site_result":
                d = event["data"]
                print(f"{d['name']:22} {d['status']:15} {d.get('reason') or ''} {d.get('details') or ''}")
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
