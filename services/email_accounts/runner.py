"""The list of checks, their self-test, and a search with all of them."""
import asyncio
import contextlib
import json
import random
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

import yaml

from services import akamai_solver, cloudflare_solver, email_breaches
from services.mailbox_service import CheckError
from services.proxy_pool import other_addresses
from utils.browser_client import BROWSER, BrowserClient, RequestError, RequestTimeout
from utils.errors import describe

from .accounts import aliexpress, exploit_in, gitlab, google, microsoft, npm, stripe_link, vagaro
from .base import (Answer, BLOCKED, CHECKS_FILE, CHECK_TIMEOUT, Check, ERROR, HEALTH_FILE, MAX_PARALLEL, MISSES,
    NOT_REGISTERED, OK, REGISTERED, RETEST_DAYS, ROUND_EVERY, SAYS_YES, SELF_TESTING, SKIPPED, SLOW_AFTER,
    START_DELAY, data_check, logger, made_up_address, own_domains, setting_on)
from .contacts import duolingo
from .people import github, gravatar, libravatar, mapmywalk, notion, pandora, pgp_keys, teams, trello, voxer
from .profiles import computrabajo
from .shops import (amazon, apple, bbc, tripcom, caratlane, doordash, eighteen_birdies, facebook, instagram,
    lidl_email, runtastic, samsclub, samsung, siriusxm, snapchat_browser, trocvelo, typingcom, upwork,
    walmart, nytimes, rambler, yahoo, zillow)

CODE_CHECKS = [
    Check("caratlane", "CaratLane", "caratlane.com", "shopping", "signin", caratlane,
          direct=True, self_test=False, timeout=75, browser=True,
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
          direct=True, self_test=False, browser=True,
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
    Check("instagram", "Instagram", "instagram.com", "social", "recovery_options", instagram,
          steps=True, self_test=False,
          returns="Registered or not; the account's masked recovery options and picture when shown",
          note="The lookup step of Instagram's web password-recovery flow names whether an address has an "
               "account and lists its masked recovery options. Nothing is sent: selecting a delivery option "
               "and its reCAPTCHA are a separate step this never performs. Confirmed silent"),
    Check("apple", "Apple", "apple.com", "tech", "recovery_options", apple,
          direct=True, self_test=False,
          returns="Registered or not; with APPLE_PHONES on, the account's masked trusted phone numbers, "
                  "once found",
          needs="Nothing for existence. The masked phones need APPLE_PHONES on, Chrome, the patchright and "
                "rapidocr-onnxruntime packages, and a GPU for headless Chrome; a saved residential/mobile proxy helps",
          note="Existence comes fast and browser-free from the Sign in with Apple identifier step "
               "(idmsa federate), before any password or 2FA - nothing is sent. With APPLE_PHONES on and a "
               "registered account, the masked trusted phone numbers are then read from iforgot.apple.com's "
               "recovery lookup (a headless browser passes Apple's shield and a local CAPTCHA solve; a request "
               "guard blocks every send, and the flow stops at the listing - confirmed silent) in the "
               "background once this search is saved (services/apple_phones_auto.py), so the slow, not-"
               "always-successful phone step never holds up the search itself; the account shows as "
               "registered at once and the result updates with the phones (or why there weren't any) when "
               "that finishes. Never automatically self-tested"),
    Check("typingcom", "Typing.com", "typing.com", "education", "signin", typingcom,
          self_test=False,
          returns="A teacher's username, user ID, join and last-login dates",
          note="Any Typing.com account: teacher/school/district via the sign-in find endpoint, and "
               "students via the student sign-in's username step (existence before any password). No "
               "login is attempted and nothing is sent"),
    Check("doordash", "DoorDash", "doordash.com", "food", "signin", doordash,
          steps=True, self_test=False, follow_redirects=False,
          returns="Registered or not; masked phone's last two digits and sign-in providers when available",
          note="Only the email-first lookup in a fresh session; stops before entering a phone number, "
               "sending a code, authentication or sign-up; never automatically self-tested"),
    Check("samsung", "Samsung", "account.samsung.com", "tech", "recovery_options", samsung,
          steps=True, self_test=False, timeout=600.0, follow_redirects=False, browser=True,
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
    # waiting on silence confirmation: findUser only reads, but it was tried on the operator's own
    # address only as the session's own account, which shows nothing about notifying others
    Check("notion", "Notion", "notion.so", "work", "signin", notion, direct=True, self_test=False,
          returns="Name, picture, user ID",
          needs="`NOTION_TOKEN` (your Notion `token_v2` cookie); not asked without it",
          note="With your Notion session: the name and picture its invite box shows for an address"),
    Check("trello", "Trello", "trello.com", "work", "signin", trello, direct=True, self_test=False,
          returns="Name, username, picture, last active, user ID",
          needs="`TRELLO_SESSION` (your Trello `cloud.session.token` cookie); not asked without it",
          note="With your Trello session: the member behind an address, from the search its Share box makes"),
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
          returns="Masked phone and its country, masked email, name, how the account signs in",
          note="Sam's Club's sign-in GetLoginOptions step (Walmart identity): the account's masked phone, "
               "masked email and name. Asked on your own connection; when PerimeterX turns that down, through "
               "your saved proxies, in new sessions. "
               "The pass code it can send is a separate call, never made"),
    Check("walmart", "Walmart", "walmart.com", "shopping", "signin", walmart, direct=True, self_test=False,
          known=["test@gmail.com", "test@test.com"],
          returns="Masked phone and its country, masked email, name, how the account signs in, country",
          note="Walmart's sign-in GetLoginOptions step: the account's masked phone, masked email and name. "
               "Asked on your own connection; when PerimeterX turns that down, through your saved proxies, "
               "in new sessions. The code it can send is a separate call, never made"),
    Check("zillow", "Zillow", "zillow.com", "other", "signin", zillow, self_test=False,
          returns="Registered or not; how the account signs in (password, passwordless, or Facebook/Google) and whether it is Canadian",
          note="Zillow's mobile app pre-login status step (GetUserStatus): whether an address has a Zillow "
               "account and how it signs in. Nothing is sent. Zillow's website is behind PerimeterX, but the "
               "mobile web-services host answers from a clean US mobile IP, so it runs through the proxy pool; "
               "a US mobile or residential proxy is needed"),
    Check("trocvelo", "Troc-Vélo", "troc-velo.com", "shopping", "signup", trocvelo, steps=True,
          self_test=False,
          returns="Registered or not",
          note="The French second-hand bike marketplace's sign-up address check. Cloudflare challenges some "
               "connections, then it is asked through your saved proxies"),
    Check("amazon", "Amazon", "amazon.com", "shopping", "signin", amazon, self_test=False, timeout=60.0,
          browser=True, known=["test@gmail.com"],
          returns="Registered or not",
          needs="Chrome or Chromium",
          note="The sign-in page's first step (the address only), from a headless browser: AWS WAF turns "
               "plain requests down. Nothing is sent. Takes about 10 seconds"),
    Check("nytimes", "The New York Times", "nytimes.com", "news", "signin", nytimes, self_test=False, timeout=75.0,
          browser=True, returns="Registered or not, how the account signs in",
          needs="Chrome, and a display (Xvfb is started by the check)",
          note="The sign-in page's first step, from a headed Chrome on a private virtual display (DataDome turns "
               "plain requests down). Codes and links are separate calls that are never made"),
    Check("rambler", "Rambler Mail", "rambler.ru", "email", "signup", rambler, direct=True, self_test=False,
          returns="Whether the mailbox exists", needs="Outgoing port 25",
          note="Rambler's mail server is asked whether it takes mail for the address; the session ends before "
               "any message, so nothing is sent. Only for Rambler's own domains"),
    Check("tripcom", "Trip.com", "trip.com", "travel", "signin", tripcom, self_test=False, timeout=90.0,
          browser=True, known=["test@gmail.com"],
          returns="Registered or not, how the account signs in",
          needs="Chrome, and a display (Xvfb is started by the check)",
          note="The sign-in box's own identifier step, from a headed Chrome on a private virtual display "
               "(Trip.com's bot defence turns headless browsers down). Nothing is sent. Takes 15 to 30 seconds"),
    Check("bbc", "BBC", "bbc.com", "news", "signin", bbc, self_test=False, timeout=70.0, browser=True,
          returns="Registered or not, whether it has a password",
          needs="Chrome or Chromium",
          note="The sign-in page's own address check, asked from a headless browser: without the pass its "
               "bot protection gives a real browser, BBC says every address is free. Takes 10 to 20 seconds"),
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
          known=["test@gmail.com"], timeout=45.0,  # a slow Cloudflare solve shouldn't hold up a whole search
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


async def _elsewhere_run(check: Check, email: str, turned_down: Exception) -> Answer:
    """The whole check again through other saved proxies, all at once: the first that gets an answer.
    A site that challenges most addresses (Cloudflare) lets a few through."""
    prints = random.sample(check.fingerprints, len(check.fingerprints)) or [check.impersonate or BROWSER]

    async def through(proxy: str, fingerprint: str) -> Answer:
        async with BrowserClient(timeout=12, proxy=proxy, follow_redirects=check.follow_redirects,
                                 impersonate=fingerprint) as client:
            return await check.run(email, client)

    asking = [asyncio.create_task(through(proxy, prints[i % len(prints)]))
              for i, proxy in enumerate(other_addresses(check.elsewhere))]
    try:
        for done in asyncio.as_completed(asking):
            try:
                return await done
            except (CheckError, RequestError):
                continue
        raise turned_down
    finally:
        for task in asking:
            task.cancel()
        await asyncio.gather(*asking, return_exceptions=True)


async def _run(check: Check, email: str, http: BrowserClient) -> Answer:
    if check.elsewhere and isinstance(http, BrowserClient):
        try:
            return await _run_once(check, email, http)
        except (CheckError, RequestError) as e:
            return await _elsewhere_run(check, email, e)
    return await _run_once(check, email, http)


async def _run_once(check: Check, email: str, http: BrowserClient) -> Answer:
    if (check.steps or check.impersonate or check.fingerprints) and isinstance(http, BrowserClient):
        # a page's token, then the question: fresh cookies, and both through one proxy (or direct);
        # impersonate lets a check use a mobile fingerprint where the desktop one is turned down
        async with BrowserClient(timeout=15, sticky=not check.direct, direct=check.direct,
                                 follow_redirects=check.follow_redirects,
                                 impersonate=random.choice(check.fingerprints or (check.impersonate or BROWSER,))) as own:
            return await check.run(email, own)
    return await check.run(email, http)


async def _ask(check: Check, email: str, http: BrowserClient) -> Answer:
    started = time.monotonic()
    answer = await _answer(check, email, http)
    logger.debug("Check %s: %s%s, %d ms", check.id, answer.status, f" ({answer.reason})" if answer.reason else "",
                 (time.monotonic() - started) * 1000)
    return answer


async def _answer(check: Check, email: str, http: BrowserClient) -> Answer:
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
            # a browser check is slow and has its own queue: it neither waits for a slot nor holds one
            async with contextlib.nullcontext() if check.browser else limit:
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
