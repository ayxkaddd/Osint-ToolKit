"""Email accounts: the sites an email address is registered on. No network: each check gets
the answers its site gave when it was added (December 2026), from a fake client."""
import asyncio
import base64
import hashlib
import json
import re
import time
from unittest.mock import AsyncMock
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest

from helpers import patch_accounts
from services import email_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, SKIPPED, Health
from services.entities import extract_entities
from services.investigations.cards import build_cards
from utils.browser_client import BrowserResponse
from utils.stream_reducers import reduce_email_accounts

# check id -> (registered answer, not-registered answer), each (status, body)
ANSWERS = {
    "spotify": ((200, {"status": 20, "errors": {"email": "That email is already registered to an account."}}),
                (200, {"status": 1, "country": "DE"})),
    "twitter": ((200, {"valid": False, "msg": "Email has already been taken.", "taken": True}),
                (200, {"valid": True, "msg": "Available!", "taken": False})),
    "firefox": ((200, {"exists": True}), (200, {"exists": False})),
    "chess": ((226, {"isEmailAvailable": False, "reason": "Email In Use"}),
              (200, {"isEmailAvailable": True, "reason": "Email Available"})),
    "adobe": ((200, [{"type": "individual", "authenticationMethods": [{"id": "password"}]}]), (200, [])),
    "snapchat": ((200, {"account_type": "bitmoji"}), (204, "")),
    "lastpass": ((200, "no"), (200, "ok")),
    "freelancer": ((409, {"status": "error", "message": "This email already exists, please choose another",
                          "error_code": "UserExceptionCodes.EMAIL_TAKEN", "error": {"code": "EMAIL_ALREADY_IN_USE"}}),
                   (200, {"status": "success", "request_id": "f2b0"})),
    "plurk": ((200, "True"), (200, "False")),
    "replit": ((200, {"exists": True}), (200, {"exists": False})),
    "mewe": ((200, {"message": "Email already taken", "errorCode": 109, "otherErrors": []}), (200, {"message": "ok"})),
    "xvideos": ((200, {"result": False, "code": 1, "message": "This email is already in use"}),
                (200, {"result": True, "code": 0})),
    "xnxx": ((200, {"result": False, "code": 1, "message": "This email is already in use or its owner has excluded it"}),
             (200, {"result": True, "code": 0})),
    "wordpress": ((403, {"error": "email_login_not_allowed",
                         "message": "Please log in using your WordPress.com username instead of your email address."}),
                  (404, {"error": "unknown_user", "message": "User does not exist."})),
    "atlassian": ((200, {"social": "allowed", "action": "no_action"}), (200, {"action": "signup"})),
    "insightly": ((200, {"Status": "error", "Message": "An account exists for this address. Use another address or "
                                                       "<a href=\"https://login.insightly.com/User/Login\">Log in</a>"}),
                  (200, "true")),
    "edx": ((200, {"validation_decisions": {"email": "This email is already associated with an existing account"}}),
            (200, {"validation_decisions": {"email": ""}})),
    "devrant": ((200, {"success": False, "error": "The email specified is already registered to an account.",
                       "error_field": "email"}),
                (200, {"success": False, "error": "You must enter a username.", "error_field": "username"})),
    "vrbo": ((200, {"authType": ["LOGIN_UMS"]}), (200, {"authType": ["SIGNUP"]})),
    "elmundo": ((400, {"status": "NOK", "data": {"codigo": "176", "descripcion": "Ya existe una cuenta con este correo"}}),
                (400, {"status": "NOK", "data": {"codigo": "001", "descripcion": "Error en la validación"}})),
    "diigo": ((200, "0"), (200, "1")),
    "proton": ((200, "info:1:1\npub:726640c25f9563a589b1b42b1bea3223586c0d6f:22::1665916108::\n"
                     "uid:support@proton.me <support@proton.me>:1665916108::"), (200, "info:1:0")),
}

# Pruned recorded replies, plus provider-contract cases explicitly marked with _provenance.
RECORDED = {k: v for k, v in json.loads((Path(__file__).parent / "data" / "email_check_answers.json")
                                        .read_text(encoding="utf-8")).items() if not k.startswith("_")}

# Two-step sites: (what the sign-up page hands out: a page or a cookie, registered, not registered)
TOKEN_ANSWERS = {
    "internetarchive": ((200, '{"success":true,"value":{"token":"CSRF-archive"}}'), "CSRF-archive",
                        (400, {"success": False, "error": "jane@example.com (or an alias) is already taken."}),
                        (200, {"success": True})),
    "pornhub": ((200, 'checkAccountUrl&quot;:&quot;https:\\/\\/www.pornhub.com\\/api\\/v1\\/user\\/'
                      'create_account_check?token=TOK123.&quot;'), "TOK123.",
                (200, {"email": "create_account_failed", "error_message": "Email has been taken."}),
                (200, {"email": "create_account_passed", "error_message": ""})),
    "tumblr": ((200, '{"API_TOKEN":"KEY1","other":1}'), "KEY1",
               (400, {"meta": {"status": 400}, "response": {"error": "User already exists", "code": 2}}),
               (400, {"meta": {"status": 400}, "response": {"error": "Password must be at least 8 characters long",
                                                            "code": 1030}})),
    "zoho": ({"iamcsr": "CSRF1"}, "CSRF1",
             (200, {"lookup": {"identifier": "438580", "loginid": "test@gmail.com"}}),
             (200, {"status_code": 400, "errors": [{"code": "U401", "message": "User does not exists"}]})),
    "treehouse": ((200, '<meta name="csrf-token" content="CSRF2" />'), "CSRF2",
                  (422, {"error": "Sorry, that email address is taken."}), (200, {"success": True})),
    "codepen": ((200, '<meta name="csrf-token" content="CSRF5" />'), "CSRF5",
                (200, {"success": True, "payload": {"errors": {"email": ["That Email is already taken. Please choose another!"]}}}),
                (200, {"success": True, "payload": {"errors": {"email": []}}})),
    "smule": ((200, '<meta content="authenticity_token" name="csrf-param" />\n<meta content="CSRF3" name="csrf-token" />'),
              "CSRF3", (200, {"email": True}), (200, {"email": False})),
    "deezer": ((200, {"error": [], "results": {"checkForm": "API1", "USER": {"USER_ID": 0}}}), "API1",
               (200, {"error": [], "results": {"availability": False, "domain_validity": True}}),
               (200, {"error": [], "results": {"availability": True, "domain_validity": True}})),
    "myspace": ((200, '<input name="csrf" type="hidden" value="CSRF4">'), "CSRF4",
                (200, {"validationResult": "FailedDuplicateEmail", "message": "This email address was already used"}),
                (200, {"validationResult": "Success"})),
    "dropbox": ({"t": "CSRF7"}, "CSRF7",
                (200, {"exists": True, "exists_as_recovery_email": False, "has_passkey": False,
                       "show_login_reset_hint": False}),
                (200, {"exists": False, "exists_as_recovery_email": False, "has_passkey": False,
                       "show_login_reset_hint": False})),
    "eventbrite": ({"csrftoken": "CSRF6"}, "CSRF6",
                   (200, {"user_id": "7744837", "can_login": True, "exists": True, "sign_in_methods": ["password"]}),
                   (200, {"can_login": False, "exists": False, "sign_in_methods": []})),
    "nextdoor": ({"csrftoken": "CSRFND"}, "CSRFND",
                 (400, {"validated_data": {"email_address": {"success": False, "error_code": 16,
                        "error_message": "support@nextdoor.com is already associated with a Nextdoor account.",
                        "data": {"clean_email": "support@nextdoor.com", "suggestions": []}}}}),
                 (200, {"validated_data": {"email_address": {"success": True, "error_code": None,
                        "error_message": None, "data": {"clean_email": "nobody@gmail.com", "suggestions": []}}}})),
}

GRAVATAR = {"display_name": "Steve", "profile_url": "https://gravatar.com/steve88", "location": "Berlin",
            "avatar_url": "https://0.gravatar.com/avatar/b642", "job_title": "", "pronouns": "he/him",
            "registration_date": "2012-05-09T12:00:00Z", "links": [{"label": "blog", "url": "https://steve.example"}],
            "verified_accounts": [{"service_label": "GitHub", "url": "https://github.com/steve88", "is_hidden": False},
                                  {"service_label": "X", "url": "https://x.com/hidden", "is_hidden": True}]}


def _response(status: int, body) -> BrowserResponse:
    content = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    kind = "text/plain" if isinstance(body, str) else "application/json"
    return BrowserResponse(status_code=status, headers={"content-type": kind}, content=content)


class FakeClient:
    """Answers by a function of (method, url, json, form); keeps what was asked."""

    def __init__(self, answer, cookies=None):
        self.answer = answer
        self.asked = []
        self.cookies = cookies or {}

    def cookie(self, name):
        return self.cookies.get(name)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
        self.asked.append({"method": method, "url": url, "json": json, "form": data, "content": content,
                           "headers": headers or {}})
        return self.answer(method, url, json, data)

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)


def _check(check_id):
    [check] = email_accounts.find_checks([check_id])
    return check


def _run(check, email, client):
    domains = email_accounts.own_domains(check.spec or {})
    if domains:
        email = email.split("@")[0] + "@" + domains[0]     # a site that only knows its own addresses
    return asyncio.run(email_accounts._ask(check, email, client))


def test_the_check_list_is_quiet_and_complete():
    checks = email_accounts.all_checks()
    ids = [c.id for c in checks]
    assert len(ids) == len(set(ids)) >= 15
    # akamai-transport checks go through the solver, not http, so they aren't in the recorded
    # fixtures; they have their own test below.
    akamai_ids = {c.id for c in checks if c.spec and c.spec.get("akamai")}
    assert set(ANSWERS) | set(TOKEN_ANSWERS) | set(RECORDED) | akamai_ids | {"gravatar", "microsoft", "google", "github", "pgp", "pandora", "mapmywalk", "stripe_link", "aliexpress", "npm", "teams", "voxer", "runtastic", "18birdies", "duolingo", "gitlab", "vagaro", "exploit_in", "computrabajo", "upwork", "samsung", "apple", "doordash", "facebook", "instagram", "snapchat_browser", "typingcom", "lidl_email", "caratlane", "libravatar", "yahoo", "siriusxm", "samsclub", "walmart", "trocvelo", "bbc", "notion", "trello", "zillow", "amazon", "tripcom", "nytimes", "rambler"} == set(ids)
    assert not set(ANSWERS) & set(RECORDED)
    # quiet: no check asks a password reset, recovery or reminder page
    urls = [c.spec["request"]["url"] for c in checks if c.spec]
    urls += [step["url"] for c in checks if c.spec for step in (c.spec.get("tokens") or {}).values()]
    assert urls and not [u for u in urls if re.search(r"reset|recover|forgot|remind|restore|change-password", u, re.I)]
    for check in checks:
        assert check.method in ("signup", "signin", "recovery_options") and check.site and check.name
        # an akamai-transport check is skipped (and not self-tested) until the solver is set up,
        # and has no throwaway account registered there
        assert check.known or not check.self_test or (check.spec and check.spec.get("akamai")) or check.id in ("pornhub", "npm", "sleeper", "yandex", "nebula", "mastodon", "difm", "gradgpt", "remini", "rosebud", "gankster", "betterlaunch", "capy", "charsnap", "copilotkit", "encore", "flux1", "flock", "happenstance", "introdb", "moda", "pickfinder", "playcast", "realie", "showzone", "smartbet", "unscreen", "atime", "carplates", "jamku", "anisakura", "chatgbot", "forefront", "gridstatus", "guppy", "inhouse", "mirelo", "numberpanel", "pixeldojo", "prohost", "rustlabs", "seedance2ai", "sobrietyhub", "sweetdream", "trader", "textplus", "compressorio", "linemate", "menupp", "noff", "prosto", "soulgen", "cyberdust", "callcontrol", "truecontact", "wephone", "privatesmsbox", "freedompop", "calleridfaker", "callerlocation", "corrlinks", "oto", "privacystar", "texty", "blabber", "google_calendar", "braintrust", "diffit", "imgly",
            "sakurafm", "stealthgpt", "dindondan", "ooopenlab", "topaitools", "autoreelapp", "croatia", "daysai",
            "dorar", "exp", "goonlinetools", "lockedinai", "mockuuups", "supportai", "talto", "thetopvillas",
            "thewatchpages", "vibemeai", "wokiapp", "zonos", "aparsclassroom", "gcloudbackup", "knowledgeboat",
            "multimango", "nin", "rephraseai",
            "ayopramukakwarnas", "ccfolia", "crisordemparanormal", "deckmaker", "driverdb", "episodehive",
            "flameproxies", "foony", "lactualite", "piltoverarchive", "sherlockeye", "huntio", "merklemap",
            "adapta", "inngest", "opsis", "shipd", "t3code", "myhub", "onchain", "hackforum", "exploit_in", "keyscore", "revng", "atlos", "easycomment", "libravatar",
            "meetyou", "redtube", "youporn", "tube8", "letsporn",
            "letterboxd", "hackthebox", "qiita", "blink", "ring")   # no throwaway account
        # throwaway or an organisation's role addresses, never a real person's
        assert all(k.split("@")[0] in ("test", "teste", "example", "support", "torbrowser", "security",
                                       "admin", "hello", "info", "contact", "team", "hi", "help", "sales")
                   for k in check.known)


@pytest.mark.parametrize("check_id", sorted(ANSWERS))
def test_each_site_reads_its_answers(check_id):
    registered, missing = ANSWERS[check_id]
    check = _check(check_id)
    assert _run(check, "test@gmail.com", FakeClient(lambda *a: _response(*registered))).status == REGISTERED
    assert _run(check, "nobody@gmail.com", FakeClient(lambda *a: _response(*missing))).status == NOT_REGISTERED
    # anything else is "couldn't tell", never "not registered"
    odd = _run(check, "nobody@gmail.com", FakeClient(lambda *a: _response(200, {"something": "new"})))
    assert odd.status == ERROR and "Unexpected answer" in odd.reason
    blocked = _run(check, "nobody@gmail.com", FakeClient(lambda *a: _response(403, "<title>Just a moment...</title>")))
    assert blocked.status == ERROR and "bot check" in blocked.reason


@pytest.mark.parametrize("check_id", sorted(RECORDED))
def test_each_site_reads_the_answers_it_gave(check_id, monkeypatch):
    async def no_pause(seconds):
        return None
    patch_accounts(monkeypatch, "_pause", no_pause)
    async def token(name, step, values, http):
        return "TOKEN"      # the token steps: tested with the two-step sites below
    patch_accounts(monkeypatch, "_token", token)
    check = _check(check_id)
    free = RECORDED[check_id]["not_registered"]
    for expected, (status, body) in ((REGISTERED, RECORDED[check_id]["registered"]),
                                     (NOT_REGISTERED, free)):
        def said(method, url, asked, form, status=status, body=body):
            if check.spec.get("control") and "test@gmail.com" not in str([url, asked, form]):
                return _response(*free)     # the made-up address at the same domain is free
            return _response(status, body)
        assert _run(check, "test@gmail.com", FakeClient(said)).status == expected
    odd = _run(check, "nobody@gmail.com", FakeClient(lambda *a: _response(200, {"something": "new"})))
    assert odd.status == ERROR
    page = _run(check, "nobody@gmail.com", FakeClient(lambda *a: _response(403, "<title>Just a moment...</title>")))
    assert page.status == ERROR      # a bot check's page is never "not registered"


def test_a_site_that_turns_a_whole_domain_down_cant_tell(monkeypatch):
    async def token(name, step, values, http):
        return "TOKEN"
    patch_accounts(monkeypatch, "_token", token)
    taken = FakeClient(lambda *a: _response(*RECORDED["okcupid"]["registered"]))
    answer = _run(_check("okcupid"), "jdoe@yandex.ru", taken)
    assert answer.status == ERROR and "every address at yandex.ru" in answer.reason
    asked = [q["json"]["variables"]["email"] for q in taken.asked if "ValidateEmail" in q["url"]]
    assert asked[0] == "jdoe@yandex.ru" and asked[1].endswith("@yandex.ru") and asked[1] != asked[0]


def _two_step(check_id, answer):
    """The sign-up page (or its cookie) for the first request, then ``answer``."""
    page, token, _, _ = TOKEN_ANSWERS[check_id]
    check = _check(check_id)
    question = check.spec["request"]["url"].split("{")[0]

    def route(method, url, body, form):
        if url.startswith(question) and (method == check.spec["request"].get("method", "GET")):
            return _response(*answer)
        return _response(*page) if isinstance(page, tuple) else _response(200, "<html></html>")
    return FakeClient(route, cookies=page if isinstance(page, dict) else None)


@pytest.mark.parametrize("check_id", sorted(TOKEN_ANSWERS))
def test_each_two_step_site_takes_its_token_then_asks(check_id):
    _, token, registered, missing = TOKEN_ANSWERS[check_id]
    check = _check(check_id)
    client = _two_step(check_id, registered)
    assert _run(check, "test@gmail.com", client).status == REGISTERED
    question = client.asked[-1]
    assert token in json.dumps([question["url"], question["json"], question["form"], question["headers"]])
    assert _run(check, "nobody@gmail.com", _two_step(check_id, missing)).status == NOT_REGISTERED
    # a page that no longer hands the token out: "couldn't tell", saying the check needs updating
    gone = FakeClient(lambda *a: _response(200, "<html>changed</html>"))
    if isinstance(TOKEN_ANSWERS[check_id][0], tuple):
        answer = _run(check, "nobody@gmail.com", gone)
        assert answer.status == ERROR and "needs updating" in answer.reason


def _protobuf(hexbytes):
    return BrowserResponse(status_code=200, headers={"content-type": "application/x-protobuf"},
                           content=bytes.fromhex(hexbytes))


def test_zillow_reads_the_mobile_status_protobuf():
    # GetUserStatusResult: field4 userStatus (1 password, 2 passwordless, 3 external, 4 NO_ACCOUNT, 0 unknown),
    # field5 externalAuthTypes packed enum (0 Facebook, 1 Google), field6 isCanadian
    check = _check("zillow")
    assert _run(check, "nobody@gmail.com",
                FakeClient(lambda *a: _protobuf("0800100020043000"))).status == NOT_REGISTERED
    pw = _run(check, "test@gmail.com", FakeClient(lambda *a: _protobuf("0800100020013001")))
    assert pw.status == REGISTERED and "password" in str(pw.details).lower() and pw.details.get("Region") == "Canada"
    ext = _run(check, "test@gmail.com", FakeClient(lambda *a: _protobuf("0800100020032a0200013000")))
    assert ext.status == REGISTERED and ext.details["External sign-in"] == ["Facebook", "Google"]
    # STATUS_UNKNOWN (0) and anything new is "couldn't tell", never "not registered"
    assert _run(check, "x@gmail.com", FakeClient(lambda *a: _protobuf("0800100020003000"))).status == ERROR
    # a bot page or any non-protobuf answer is an error, not "not registered"
    assert _run(check, "x@gmail.com", FakeClient(lambda *a: _response(403, "<title>Just a moment...</title>"))).status == ERROR


def test_a_token_page_behind_a_bot_check_says_so():
    walled = FakeClient(lambda *a: _response(200, '<form action="/errors/validateCaptcha">captcha</form>'))
    answer = _run(_check("goodreads"), "nobody@gmail.com", walled)
    assert answer.status == ERROR and "bot check" in answer.reason


def test_dropbox_a_recovery_address_is_someones_too():
    recovery = (200, {"exists": False, "exists_as_recovery_email": True, "has_passkey": False})
    answer = _run(_check("dropbox"), "jdoe@mail.test", _two_step("dropbox", recovery))
    assert answer.status == REGISTERED
    assert answer.details == {"Account's own address": False, "Recovery address of an account": True, "Passkey": False}
    half = (200, {"exists": False})     # one field missing: not enough to say "not registered"
    assert _run(_check("dropbox"), "jdoe@mail.test", _two_step("dropbox", half)).status == ERROR


def test_fiton_profile_enriches_with_a_session_and_skips_the_self_test(monkeypatch):
    found = {"data": {"addressbook": [{"id": "1", "fiton": {"status": "INUSE", "id": 1785829,
             "userName": "jdoe42", "avatar": "https://static.fitonapp.com/avatar/default_head.png",
             "birthday": 1010188800000, "gender": 2, "city": "Berlin"}}]}}
    client = FakeClient(lambda *a: _response(200, found))
    patch_accounts(monkeypatch, "BrowserClient", lambda *a, **k: client)
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: "Bearer tok" if key == "FITON_TOKEN" else default)
    details, url = asyncio.run(email_accounts.fiton_profile("jdoe@gmail.com", client))
    # the stock avatar is dropped (None, _enrich strips it); birthday ms becomes a date; gender is read
    assert details == {"Username": "jdoe42", "Picture": None, "City": "Berlin", "Birthday": "2002-01-05",
                       "Gender": "female", "FitOn ID": 1785829}
    assert client.asked[0]["json"]["addressbook"][0]["hashes"] == [hashlib.md5(b"jdoe@gmail.com").hexdigest()]  # noqa: S324
    # a made-up address: no match, nothing added
    empty = FakeClient(lambda *a: _response(200, {"data": {"addressbook": []}}))
    patch_accounts(monkeypatch, "BrowserClient", lambda *a, **k: empty)
    assert asyncio.run(email_accounts.fiton_profile("nobody@gmail.com", empty)) == ({}, None)
    # during the background self-test it never uses the operator's session
    email_accounts.SELF_TESTING.set(True)
    assert asyncio.run(email_accounts.fiton_profile("jdoe@gmail.com", client)) == ({}, None)
    email_accounts.SELF_TESTING.set(False)
    # with no token it stays quiet too
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: default)
    assert asyncio.run(email_accounts.fiton_profile("jdoe@gmail.com", client)) == ({}, None)


def test_computrabajo_sweeps_countries_and_names_the_account(monkeypatch):
    # The code opens its own BrowserClient per country; give each client its own state so the
    # /acceso/ host it saw drives its lookup answer (no sharing between the concurrent clients).
    PAGE = '<input name="ReturnUrl" value="/connect/authorize?x=1&amp;y=2" />'

    def factory(hit_country):
        def make_client(*a, **k):
            st = {}
            def answer(method, url, asked, form):
                if "/acceso/" in url:
                    st["cc"] = url.split("candidato.")[1].split(".")[0]
                    return _response(200, PAGE)
                if st.get("cc") == hit_country:
                    return _response(200, {"Name": "Erik Echegoyen", "Photo": "", "Url": "/connect/authorize"})
                return _response(200, {"Name": None, "Url": "/Account/step1?r=x"})
            return FakeClient(answer)
        return make_client

    # the account lives only on the Mexico portal
    patch_accounts(monkeypatch, "BrowserClient", factory("mx"))
    ans = asyncio.run(email_accounts.computrabajo("helcone@hotmail.com", FakeClient(lambda *a: None)))
    assert ans.status == REGISTERED and ans.details["Name"] == "Erik Echegoyen" and ans.details["Country"] == "MX"

    # nobody anywhere -> not registered
    patch_accounts(monkeypatch, "BrowserClient", factory("zz"))
    assert asyncio.run(email_accounts.computrabajo("nobody@gmail.com", FakeClient(lambda *a: None))).status == NOT_REGISTERED

    # no portal hands out a returnUrl -> couldn't tell, never "not registered"
    def broken(*a, **k):
        return FakeClient(lambda *b: _response(200, "<html>no form</html>"))
    patch_accounts(monkeypatch, "BrowserClient", broken)
    with pytest.raises(email_accounts.CheckError):      # _ask turns this into a "couldn't tell"
        asyncio.run(email_accounts.computrabajo("x@gmail.com", FakeClient(lambda *a: None)))


def test_argus_profile_provisions_a_session_and_reads_the_name(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "ARGUS_AUTO", tmp_path / "argus-auto.json")  # no saved session

    def answer(method, url, asked, form):
        if url.endswith("/v2/token"):
            return _response(200, {"access_token": "TOK", "user_id": "42", "new_user": True})
        if "/v2/users?s=" in url:
            return _response(200, {"data": [{"isArgusUser": True, "name": "John", "id": "392198"}]})
        if url.endswith("/v2/users/392198"):
            return _response(200, {"name": "John Doe", "first_name": "John", "gender": "male",
                                   "created": 1322017724619, "picture": "http://x/pic.jpg", "id": "392198"})
        return _response(404, {})

    client = FakeClient(answer)
    details, url = asyncio.run(email_accounts.argus_profile("jdoe@gmail.com", client))
    assert details == {"Name": "John Doe", "Gender": "Male", "Joined": "2011-11-23",
                       "Picture": "http://x/pic.jpg", "Argus ID": "392198"}
    assert url is None
    assert (tmp_path / "argus-auto.json").read_text(encoding="utf-8") == '"TOK"'   # the session is kept
    # no account for the address: nothing added
    empty = FakeClient(lambda m, u, a, f: _response(200, {"access_token": "TOK"} if u.endswith("/v2/token")
                                                   else {"data": []}))
    assert asyncio.run(email_accounts.argus_profile("nobody@gmail.com", empty)) == ({}, None)
    # the background self-test never provisions or searches
    email_accounts.SELF_TESTING.set(True)
    quiet = FakeClient(lambda *a: _response(500, {}))
    assert asyncio.run(email_accounts.argus_profile("jdoe@gmail.com", quiet)) == ({}, None)
    email_accounts.SELF_TESTING.set(False)


def test_atlassian_an_account_that_also_signs_in_with_google():
    social = (200, {"identities": {"google": True, "microsoft": False, "apple": False, "slack": False, "password": True},
                    "action": "social_login"})
    answer = _run(_check("atlassian"), "jdoe@gmail.com", FakeClient(lambda *a: _response(*social)))
    assert answer.status == REGISTERED and answer.details == {"Signs in with": ["google", "password"]}
    new = _run(_check("atlassian"), "jdoe@gmail.com", FakeClient(lambda *a: _response(200, {"action": "passkey"})))
    assert new.status == ERROR and new.reason == "Atlassian (Jira, Trello, Bitbucket) says: passkey"


def test_atlassian_says_when_a_company_login_hides_the_answer():
    sso = (200, {"redirect_uri": "https://id.atlassian.com/login/saml/start?connection=saml-1", "action": "redirect",
                 "redirect_type": "sso"})
    answer = _run(_check("atlassian"), "anyone@bigcorp.test", FakeClient(lambda *a: _response(*sso)))
    assert answer.status == ERROR and "company's own login (SSO)" in answer.reason


def test_a_site_that_cannot_tell_says_why_in_its_own_words():
    delivery = (200, {"email": "create_account_failed",
                      "error_message": "\u201c<strong>test@gmail.com</strong>\u201d is experiencing email delivery issues."})
    answer = _run(_check("pornhub"), "test@gmail.com", _two_step("pornhub", delivery))
    assert answer.status == ERROR and answer.reason == ("Pornhub says: \u201ctest@gmail.com\u201d is experiencing "
                                                        "email delivery issues.")


def _github(commits, users=None, profiles=None):
    """A stand-in GitHub API: commit search, user search, profiles by login."""
    def route(method, url, body, form):
        if "/search/commits" in url:
            return _response(200, commits)
        if "/search/users" in url:
            return _response(200, users or {"total_count": 0, "items": []})
        login = url.rsplit("/", 1)[-1]
        return _response(200, (profiles or {}).get(login, {"login": login}))
    return FakeClient(route)


def test_github_the_account_its_commits_are_linked_to_with_its_profile(monkeypatch):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: None)
    commits = {"total_count": 3, "items": [
        {"author": {"login": "jdoe", "avatar_url": "https://avatars.githubusercontent.com/u/1"},
         "commit": {"author": {"name": "John Doe", "email": "jdoe@mail.test"}}, "repository": {"full_name": "jdoe/app"}},
        {"author": None, "commit": {"author": {"name": "J. Doe"}}, "repository": {"full_name": "acme/site"}}]}
    profile = {"login": "jdoe", "name": "John Doe", "company": "Acme", "location": "Kyiv", "bio": "builds things",
               "blog": "https://jdoe.test", "twitter_username": "jdoe_x", "public_repos": 12, "followers": 5,
               "created_at": "2015-03-01T10:00:00Z", "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4"}
    client = _github(commits, profiles={"jdoe": profile})
    answer = _run(_check("github"), "jdoe@mail.test", client)
    assert answer.status == REGISTERED and answer.url == "https://github.com/jdoe"
    assert answer.details == {"Username": "jdoe", "Found by": "commits", "Name": "John Doe", "Company": "Acme",
                              "Location": "Kyiv", "Bio": "builds things", "Website": "https://jdoe.test",
                              "X (Twitter)": "jdoe_x", "Repositories": 12, "Followers": 5, "Joined": "2015-03-01",
                              "Names on commits": ["J. Doe"], "Commits": 3, "Committed to": ["jdoe/app", "acme/site"],
                              "Picture": "https://avatars.githubusercontent.com/u/1?v=4"}
    assert "author-email%3Ajdoe%40mail.test" in client.asked[0]["url"]


def test_github_an_account_that_shows_the_address_as_its_public_email(monkeypatch):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: None)
    users = {"total_count": 2, "items": [{"login": "someone_else"}, {"login": "jdoe"}]}
    profiles = {"someone_else": {"login": "someone_else", "email": "other@mail.test"},   # the search matches loosely
                "jdoe": {"login": "jdoe", "email": "JDoe@mail.test", "name": "John Doe"}}
    answer = _run(_check("github"), "jdoe@mail.test", _github({"total_count": 0, "items": []}, users, profiles))
    assert answer.status == REGISTERED and answer.details["Found by"] == "public email"
    assert answer.details["Username"] == "jdoe" and answer.details["Public email"] == "JDoe@mail.test"
    loose = {"total_count": 1, "items": [{"login": "someone_else"}]}
    nothing = _run(_check("github"), "jdoe@mail.test", _github({"total_count": 0, "items": []}, loose, profiles))
    assert nothing.status == NOT_REGISTERED


def test_github_commits_not_linked_to_an_account_and_rate_limits(monkeypatch):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: None)
    unlinked = {"total_count": 2, "items": [{"author": None, "commit": {"author": {"name": "John Doe"}}}]}
    answer = _run(_check("github"), "jdoe@mail.test", _github(unlinked))
    assert answer.status == NOT_REGISTERED and answer.reason == "Used in 2 public commits by John Doe, not linked to an account"
    limited = _run(_check("github"), "jdoe@mail.test", FakeClient(lambda *a: _response(403, {"message": "rate limit"})))
    assert limited.status == ERROR and "GitHub token" in limited.reason


def test_pgp_keys_give_the_names_and_other_addresses_on_them():
    index = ("info:1:2\npub:A19FC5A53A2DC42A:1:4096:1519943982::\n"
             "uid:John Doe %3Cjdoe@mail.test%3E:1519943982::\nuid:John Doe %3Cjohn@work.test%3E:1519943982::\n"
             "pub:48CCF8E56EB84BB3:17:1024:1267974245::\nuid:Johnny %3Cjdoe@mail.test%3E:1267974245::")
    answer = _run(_check("pgp"), "jdoe@mail.test", FakeClient(lambda *a: _response(200, index)))
    assert answer.status == REGISTERED
    assert answer.details == {"Name": "John Doe", "Other names": ["Johnny"], "Other addresses": ["john@work.test"],
                              "Keys": 2, "First key": "2010-03-07"}
    missing = _run(_check("pgp"), "nobody@mail.test", FakeClient(lambda *a: _response(404, "Not Found")))
    assert missing.status == NOT_REGISTERED


def test_details_from_any_item_of_a_list_and_dates_and_flags():
    wix = {"accountsData": [{"accountId": "a"}, {"accountId": "b", "accountDisplayData": {"name": "Ann Lee"}}]}
    assert email_accounts._path(wix, "accountsData[*].accountDisplayData.name") == "Ann Lee"
    assert email_accounts._path(wix, "accountsData[*].nothing") is None
    assert email_accounts._detail({"create_date": 1284869046}, "create_date|date") == "2010-09-19"
    assert email_accounts._detail({"t": 1284869046000}, "t|date") == "2010-09-19"     # milliseconds
    assert email_accounts._detail({"m": {"google": True, "apple": False}}, "m") == ["google"]


def test_details_from_every_item_a_chosen_item_two_fields_and_the_text():
    factors = {"f": [{"strategy": "password"}, {"strategy": "phone_code", "safe_identifier": "+1******89"},
                     {"strategy": "reset_password_email_code"}, {"strategy": "oauth_google"}]}
    assert email_accounts._path(factors, "f[].strategy") == [
        "password", "phone_code", "reset_password_email_code", "oauth_google"]
    assert email_accounts._path(factors, "f[strategy=phone_code].safe_identifier") == "+1******89"
    assert email_accounts._path(factors, "f[strategy=totp].safe_identifier") is None
    assert email_accounts._path({"u": {"has_image": True, "url": "x"}}, "u[has_image=true].url") == "x"
    assert email_accounts._path({"u": {"has_image": False, "url": "x"}}, "u[has_image=true].url") is None
    # in words, without the ways to reset a password
    assert email_accounts._detail(factors, "f[].strategy|methods") == ["password", "phone code", "Google"]
    assert email_accounts._detail({"m": ["google.com", "emailLink"]}, "m|methods") == ["Google", "email link"]
    assert email_accounts._detail({"a": "Ann", "b": "Lee"}, ["a", "b"]) == "Ann Lee"
    assert email_accounts._detail({"a": "Ann"}, ["a", "b"]) == "Ann"
    assert email_accounts._detail({}, ["a", "b"]) is None
    assert email_accounts._detail(None, r"re:created=(\d+)|date", "created=1284869046:x") == "2010-09-19"
    assert email_accounts._detail(None, r"re:name=(\w+)", "nothing here") is None


def test_a_shared_sign_in_service_fills_in_the_check():
    firebase = email_accounts.expand({"id": "x", "name": "X", "site": "x.com",
                                      "firebase": {"key": "AIzaK", "page": "https://www.x.com/login"}})
    assert firebase["request"] == {
        "method": "POST", "url": email_accounts.FIREBASE_URL, "query": {"key": "AIzaK"},
        "json": {"identifier": "{email}", "continueUri": "https://www.x.com/login"},
        "headers": {"Origin": "https://www.x.com", "Referer": "https://www.x.com/login"}}
    assert firebase["method"] == "signin" and "firebase" not in firebase
    bare = email_accounts.expand({"id": "x", "site": "x.com", "firebase": {"key": "K", "page": "https://x.com/", "headers": False}})
    assert "headers" not in bare["request"]
    clerk = email_accounts.expand({"id": "x", "site": "x.com", "clerk": {"host": "clerk.app.x.com", "origin": "https://app.x.com"},
                                   "details": {"Plan": "response.plan"}})
    assert clerk["request"]["url"].startswith("https://clerk.app.x.com/v1/client/sign_ins")
    assert clerk["request"]["headers"] == {"Origin": "https://app.x.com", "Referer": "https://app.x.com/"}
    assert clerk["details"]["Plan"] == "response.plan" and "Signs in with" in clerk["details"]
    assert email_accounts.expand({"id": "x", "clerk": "clerk.x.com", "site": "x.com"})["request"]["headers"]["Origin"] == "https://x.com"
    # a site that answers its own way keeps its own rule in place of the provider's
    own = email_accounts.expand({"id": "x", "site": "x.com", "clerk": "clerk.x.com",
                                 "not_registered": {"status": 403, "json": "errors[0].code", "equals": "not_allowed_access"}})
    assert own["not_registered"]["equals"] == "not_allowed_access" and own["registered"] == clerk["registered"]


def test_a_token_step_sends_its_json_object_and_reads_a_json_field():
    client = FakeClient(lambda *a: _response(200, {"data": {"token": "T1"}}))
    sent = {"url": "https://x.test/t", "method": "POST", "json": {"query": "q", "id": "{random}"},
            "pattern": '"token": "([^"]+)"'}
    assert asyncio.run(email_accounts._token("X", sent, {"random": "r1"}, client)) == "T1"
    assert client.asked[0]["json"] == {"query": "q", "id": "r1"}       # an object is the body (OkCupid)
    read = {"url": "https://x.test/t", "json": "data.token"}
    assert asyncio.run(email_accounts._token("X", read, {}, client)) == "T1"
    assert client.asked[1]["json"] is None                             # a path is only read (Deezer)


def test_a_keycloak_realm_is_asked_through_its_registration_form():
    realm = "https://id.x.test/realms/main"
    check = email_accounts.data_check({"id": "kc", "name": "KC", "site": "x.test", "keycloak": realm})
    action = f"{realm}/login-actions/registration?session_code=S1&amp;execution=E1&amp;client_id=account&amp;tab_id=T1"
    page = f'<form id="kc-register-form" action="{action}" method="post"><input name="email"></form>'

    def keycloak(errors):
        def answer(method, url, body, form):
            if method == "GET":
                return _response(200, page)
            return _response(200, page + "".join(f'<span class="input-error">{e}</span>' for e in errors))
        return FakeClient(answer)

    taken = keycloak(["Email already exists.", "Password confirmation doesn't match."])
    assert _run(check, "test@gmail.com", taken).status == REGISTERED
    sent = taken.asked[1]
    assert sent["url"] == f"{realm}/login-actions/registration?session_code=S1&execution=E1&client_id=account&tab_id=T1"
    assert sent["form"]["email"] == "test@gmail.com" and sent["form"]["password"] != sent["form"]["password-confirm"]
    assert "client_id=account" in taken.asked[0]["url"]
    assert _run(check, "nobody@gmail.com", keycloak(["Password confirmation doesn't match."])).status == NOT_REGISTERED
    # a realm whose CAPTCHA hides the other errors can't tell
    assert _run(check, "nobody@gmail.com", keycloak(["Invalid Recaptcha"])).status == ERROR


def test_an_invision_forum_is_asked_through_its_registration_form():
    check = email_accounts.data_check({"id": "ips", "name": "IPS", "site": "x.test", "ips": "https://x.test/forum/"})
    page = '<form><input type="hidden" name="csrfKey" value="abc123"></form>'

    def ips(rows):
        def answer(method, url, body, form):
            if method == "GET":
                return _response(200, page)
            return _response(200, "".join(f"<li class='ipsFieldRow ipsClearfix ipsFieldRow_error ' id=\"form_{r}\">" for r in rows))
        return FakeClient(answer)

    taken = ips(["username", "email_address", "password"])
    assert _run(check, "test@gmail.com", taken).status == REGISTERED
    sent = taken.asked[1]
    assert sent["url"] == "https://x.test/forum/register/" and sent["form"]["csrfKey"] == "abc123"
    assert sent["form"]["username"] == "" and sent["form"]["email_address"] == "test@gmail.com"
    assert _run(check, "nobody@gmail.com", ips(["username", "password"])).status == NOT_REGISTERED
    # a page without the refused form (a bot check, a closed registration) can't tell
    assert _run(check, "nobody@gmail.com", ips([])).status == ERROR


def test_a_xenforo_forum_reads_its_form_once_and_waits_out_its_timer(monkeypatch):
    waited = []

    async def pause(seconds):
        waited.append(seconds)
    patch_accounts(monkeypatch, "_pause", pause)
    check = email_accounts.data_check({"id": "xf", "name": "XF", "site": "x.test", "xenforo": "https://x.test"})
    user, mail, password = "1" * 40, "2" * 40, "3" * 40
    # the field names XenForo makes for each load of the form, a honeypot "email" among them
    page = (f'<input type="hidden" name="_xfToken" value="17,ab" /><input type="hidden" name="reg_key" value="K1" />'
            f'<input type="text" class="input" name="username" />'
            f'<input type="text" data-validation-url="/misc/validate-username" name="{user}" />'
            f'<input type="email" class="input" name="email" /><input type="email" class="input" name="{mail}" />'
            f'<input type="password" class="input" name="{password}" />')

    def xenforo(errors):
        def answer(method, url, body, form):
            return _response(200, page) if method == "GET" else _response(200, {"status": "error", "errors": errors})
        return FakeClient(answer)

    taken = xenforo({"username": "Please enter a valid name.", "email": "Email addresses must be unique."})
    assert _run(check, "test@gmail.com", taken).status == REGISTERED
    assert len(taken.asked) == 2 and waited == [email_accounts.XENFORO_WAIT]
    sent = taken.asked[1]
    assert sent["url"] == "https://x.test/register/register"
    assert sent["form"][mail] == "test@gmail.com" and sent["form"][user] == "" and sent["form"]["email"] == ""
    assert sent["form"]["_xfToken"] == "17,ab" and sent["form"]["reg_key"] == "K1" and password in sent["form"]
    assert check.timeout > email_accounts.CHECK_TIMEOUT
    assert _run(check, "nobody@gmail.com", xenforo({"username": "Please enter a valid name."})).status == NOT_REGISTERED
    # a CAPTCHA on registration comes first: XenForo says only that, so it can't tell
    captcha = _run(check, "nobody@gmail.com", xenforo(["Please complete the CAPTCHA verification."]))
    assert captcha.status == ERROR and "CAPTCHA" in captcha.reason


def test_exploit_in_solves_its_proof_of_work_captcha_then_asks():
    salt = "abc?expires=1&ip=203.0.113.5&"
    challenge = {"algorithm": "SHA-256", "challenge": hashlib.sha256(f"{salt}4242".encode()).hexdigest(),
                 "maxnumber": 10000, "salt": salt, "signature": "sig"}
    assert email_accounts._altcha(challenge) == 4242
    assert email_accounts._altcha({**challenge, "maxnumber": 100}) is None

    def forum(result, solves=True):
        state = {"passed": False}

        def answer(method, url, body, form):
            if url.endswith("/get-challenge"):
                return _response(200, challenge)
            if "/verify" in url:
                sent = json.loads(base64.b64decode(form["altcha"]))
                state["passed"] = solves and sent["number"] == 4242 and sent["signature"] == "sig" and form["company"] == ""
                return _response(200, "<html>forum</html>")
            if url.endswith("/register/"):
                return _response(200, '<script>csrfKey: "0123456789abcdef0123456789abcdef"</script>' if state["passed"]
                                 else "<title>Verify Humanity</title>")
            return _response(200, result)
        return FakeClient(answer)

    check = _check("exploit_in")
    assert check.steps and check.category == "underground"
    taken = forum({"result": "fail", "message": "That email address is in use by another member."})
    assert _run(check, "j+doe@gmail.com", taken).status == REGISTERED
    assert [a["url"].split("forum.exploit.in")[1].split("?")[0] for a in taken.asked] == [
        "/register/", "/get-challenge", "/verify", "/register/", "/"]
    asked = taken.asked[-1]["url"]
    assert "csrfKey=0123456789abcdef0123456789abcdef" in asked and asked.endswith("input=j%252Bdoe%2540gmail.com")
    assert _run(check, "nobody@gmail.com", forum({"result": "ok"})).status == NOT_REGISTERED
    banned = _run(check, "x@yopmail.com", forum({"result": "fail", "message": "You are not allowed to use that email address on this site."}))
    assert banned.status == ERROR and "not allowed" in banned.reason
    # a pass the forum doesn't take: couldn't tell, never "not registered"
    refused = _run(check, "nobody@gmail.com", forum({"result": "ok"}, solves=False))
    assert refused.status == ERROR and "CAPTCHA" in refused.reason


def test_a_check_has_its_own_time_limit():
    async def slow(email, http):
        await asyncio.sleep(0.3)
        return email_accounts.Answer(REGISTERED)

    quick = email_accounts.Check("s", "Slow", "slow.test", "other", "signin", slow, timeout=0.05)
    answer = _run(quick, "test@gmail.com", FakeClient(lambda *a: None))
    assert answer.status == ERROR and answer.reason.startswith("Timeout (no answer in")
    patient = email_accounts.Check("s", "Slow", "slow.test", "other", "signin", slow, timeout=1.0)
    assert _run(patient, "test@gmail.com", FakeClient(lambda *a: None)).status == REGISTERED
    # Duolingo tries its sessions one by one and may make an account: more than the usual limit
    assert _check("duolingo").timeout > email_accounts.CHECK_TIMEOUT


def test_an_okta_site_reads_its_state_from_the_page_and_names_the_account():
    page = '<script>var oktaData = {"signIn":{"stateToken":"02.id.ab\\x2Dcd\\x5F9"}};</script>'

    def okta(user):
        def answer(method, url, body, form):
            if url.endswith("/idp/idx/introspect"):
                return _response(200, {"stateHandle": "HANDLE1"})
            if url.endswith("/idp/idx/identify"):
                said = {"remediation": {"value": [{"name": "challenge-authenticator"}]}}
                return _response(200, {**said, "user": {"value": {"identifier": body["identifier"]}}} if user else said)
            return _response(200, page)
        return FakeClient(answer)

    client = okta(user=True)
    assert _run(_check("bugcrowd"), "test@gmail.com", client).status == REGISTERED
    # the escaped state goes to introspect as the page meant it, its handle to identify; no password anywhere
    assert client.asked[1]["json"] == {"stateToken": "02.id.ab-cd_9"}
    assert client.asked[2]["json"] == {"identifier": "test@gmail.com", "stateHandle": "HANDLE1"}
    assert "password" not in json.dumps([q["json"] for q in client.asked])
    assert _run(_check("bugcrowd"), "nobody@gmail.com", okta(user=False)).status == NOT_REGISTERED


def test_a_clerk_site_says_how_its_user_signs_in():
    check = next(c for c in email_accounts.all_checks() if c.spec and c.spec.get("provider") == "clerk")
    found = {"response": {"status": "needs_first_factor", "supported_first_factors": [
        {"strategy": "password"}, {"strategy": "email_code", "safe_identifier": "test@gmail.com"},
        {"strategy": "phone_code", "safe_identifier": "+1******89"}, {"strategy": "reset_password_email_code"}],
        "user_data": {"first_name": "Ann", "last_name": "Lee", "has_image": True, "image_url": "https://img.clerk.com/a"}}}
    answer = _run(check, "test@gmail.com", FakeClient(lambda *a: _response(200, found)))
    assert answer.status == REGISTERED
    assert answer.details == {"Name": "Ann Lee", "Picture": "https://img.clerk.com/a",
                              "Signs in with": ["password", "email code", "phone code"], "Phone (masked)": "+1******89"}
    # what most answer: no name, a default picture
    found["response"].update(user_data={"has_image": False, "image_url": "https://img.clerk.com/default"},
                             supported_first_factors=[{"strategy": "email_link"}])
    answer = _run(check, "test@gmail.com", FakeClient(lambda *a: _response(200, found)))
    assert answer.details == {"Signs in with": ["email link"]}
    # a domain with its company's SSO there: Clerk asks every address at it for the SSO, user or not
    sso = {"response": {"status": "needs_identifier", "supported_first_factors": [{"strategy": "enterprise_sso"}]}}
    answer = _run(check, "anyone@company.com", FakeClient(lambda *a: _response(200, sso)))
    assert answer.status == ERROR and "SSO" in answer.reason


def test_proton_the_key_and_when_it_was_made():
    key = "info:1:1\npub:00112233445566778899aabbccddeeff00112233:22::1665878400::\nuid:x@proton.me <x@proton.me>:1665878400::\n"
    answer = _run(_check("proton"), "x@proton.me", FakeClient(lambda *a: _response(200, key)))
    assert answer.details == {"Key fingerprint": "00112233445566778899aabbccddeeff00112233", "Key created": "2022-10-16"}


def test_a_sites_stand_in_picture_is_not_the_persons():
    adobe = [{"type": "individual", "images": {"230": "https://pps.services.adobe.com/api/profile/image/default/x/230"},
              "authenticationMethods": [{"id": "password"}, {"id": "otp"}]}]
    answer = _run(_check("adobe"), "test@gmail.com", FakeClient(lambda *a: _response(200, adobe)))
    assert "Picture" not in answer.details and answer.details["Signs in with"] == ["password", "one-time code"]
    adobe[0]["images"]["230"] = "https://pps.services.adobe.com/api/profile/image/8a1b/230"
    assert _run(_check("adobe"), "test@gmail.com", FakeClient(lambda *a: _response(200, adobe))).details["Picture"]


def test_a_firebase_site_says_how_its_user_signs_in():
    check = next(c for c in email_accounts.all_checks() if c.spec and c.spec.get("provider") == "firebase")
    found = {"registered": True, "signinMethods": ["password", "google.com"]}
    answer = _run(check, "test@gmail.com", FakeClient(lambda *a: _response(200, found)))
    assert answer.status == REGISTERED and answer.details == {"Signs in with": ["password", "Google"]}


CREATES = re.compile(r"regist|sign-?up|sign_up|create|/join|/users/?$|^register$", re.I)
ONLY_ASKS = re.compile(r"check|valid|status|createAuthUri|guest-flow|lookup|exist|availab|unique", re.I)


def test_a_request_to_a_sign_up_endpoint_says_why_it_cannot_make_an_account():
    # Bunny's check once sent only the address to its registration: an address with no
    # account got a passwordless sign-up and a confirmation email
    for check in (c for c in email_accounts.all_checks() if c.spec):
        request = check.spec["request"]
        query = request.get("query") or {}
        # a GET makes nothing unless its query asks to register (BeSoccer's req=register)
        asked = [*([request["url"]] if request.get("method", "GET") != "GET" else []),
                 *[str(v) for v in query.values()]]
        if any(CREATES.search(a) for a in asked) and not ONLY_ASKS.search(" ".join([request["url"], *map(str, query), *map(str, query.values())])):
            assert check.spec.get("cannot_create"), f"{check.id}: say why it can't make an account"
    bunny = _check("bunny").spec["request"]["json"]
    assert len(bunny.get("Password", "")) == 1      # never without one: that sign-up goes through


def test_the_address_is_sent_as_each_site_wants_it():
    client = FakeClient(lambda *a: _response(*ANSWERS["spotify"][1]))
    _run(_check("spotify"), "j.doe+osint@mail.test", client)
    query = parse_qs(urlsplit(client.asked[0]["url"]).query)
    assert query == {"validate": ["1"], "email": ["j.doe+osint@mail.test"]}
    client = FakeClient(lambda *a: _response(*ANSWERS["freelancer"][1]))
    _run(_check("freelancer"), "jdoe@mail.test", client)
    assert client.asked[0]["json"] == {"user": {"email": "jdoe@mail.test"}} and client.asked[0]["method"] == "POST"
    client = FakeClient(lambda *a: _response(*ANSWERS["plurk"][1]))
    _run(_check("plurk"), "jdoe@mail.test", client)
    assert client.asked[0]["form"] == {"email": "jdoe@mail.test"}
    client = FakeClient(lambda *a: _response(*ANSWERS["adobe"][0]))
    assert _run(_check("adobe"), "jdoe@mail.test", client).details == {"Account type": "individual",
                                                                       "Signs in with": ["password"]}
    assert client.asked[0]["headers"] == {"X-IMS-ClientId": "adobedotcom2"}


def test_gravatar_gives_the_profile_and_the_accounts_it_verified(monkeypatch):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: None)
    answer = _run(_check("gravatar"), "Test@Test.com", FakeClient(lambda *a: _response(200, GRAVATAR)))
    assert answer.status == REGISTERED and answer.url == "https://gravatar.com/steve88"
    assert answer.details == {"Name": "Steve", "Username": "steve88", "Location": "Berlin",
                              "Picture": "https://0.gravatar.com/avatar/b642", "Pronouns": "he/him",
                              "Joined": "2012-05-09", "Links": ["https://steve.example"],
                              "Verified accounts": [{"service": "GitHub", "url": "https://github.com/steve88"}]}
    client = FakeClient(lambda *a: _response(404, {"error": "Profile not found"}))
    assert _run(_check("gravatar"), "nobody@gmail.com", client).status == NOT_REGISTERED
    # the address's SHA-256, lower-cased
    assert client.asked[0]["url"].endswith("/v3/profiles/" + hashlib.sha256(b"nobody@gmail.com").hexdigest())


def test_libravatar_tells_its_own_picture_from_the_gravatar_it_sends_on():
    picture = BrowserResponse(status_code=200, headers={"content-type": "image/jpeg"}, content=b"\xff\xd8")
    answer = _run(_check("libravatar"), "Test@Test.com", FakeClient(lambda *a: picture))
    digest = hashlib.sha256(b"test@test.com").hexdigest()
    assert answer.status == REGISTERED and answer.details == {
        "Picture": f"https://seccdn.libravatar.org/avatar/{digest}?s=200"}
    # no picture of its own: it sends the asker to its Gravatar proxy, whatever Gravatar has
    proxied = BrowserResponse(status_code=302, headers={"location": "https://seccdn.libravatar.org/gravatarproxy/" + digest +
                                                        "?s=64&default=404", "content-type": "text/html"}, content=b"")
    client = FakeClient(lambda *a: proxied)
    assert _run(_check("libravatar"), "nobody@gmail.com", client).status == NOT_REGISTERED
    assert "d=404" in client.asked[0]["url"]
    # anything else is "couldn't tell"
    odd = _run(_check("libravatar"), "nobody@gmail.com", FakeClient(lambda *a: _response(200, "<html>Just a moment</html>")))
    assert odd.status == ERROR
    assert _run(_check("libravatar"), "nobody@gmail.com", FakeClient(lambda *a: _response(503, ""))).status == ERROR


def _two_answers(registered_for):
    """Registered only for these addresses."""
    def answer(method, url, body, form):
        asked = (body or {}).get("email") or parse_qs(urlsplit(url).query).get("email", [""])[0]
        return _response(200, {"exists": asked in registered_for})
    return FakeClient(answer)


def test_the_self_test_says_which_checks_to_trust(tmp_path, monkeypatch):
    check = _check("firefox")
    ok = asyncio.run(email_accounts.test_check(check, _two_answers({"test@gmail.com"})))
    assert ok["status"] == email_accounts.OK
    says_yes = asyncio.run(email_accounts.test_check(check, FakeClient(lambda *a: _response(200, {"exists": True}))))
    assert says_yes["status"] == email_accounts.SAYS_YES
    misses = asyncio.run(email_accounts.test_check(check, _two_answers(set())))
    assert misses["status"] == email_accounts.MISSES
    blocked = asyncio.run(email_accounts.test_check(check, FakeClient(lambda *a: _response(429, ""))))
    assert blocked["status"] == email_accounts.BLOCKED and "Rate limited" in blocked["detail"]

    health = Health(tmp_path / "health.json")
    health.entries = {"firefox": says_yes, "chess": misses}
    health.save()
    again = Health(tmp_path / "health.json")
    assert not again.usable(check) and again.usable(_check("chess")) and again.usable(_check("spotify"))
    assert again.due(_check("spotify")) and not again.due(check)


def _fake_checks(monkeypatch, tmp_path):
    async def yes(email, http):
        return email_accounts.Answer(REGISTERED, details={"Username": "jdoe"}, url="https://site-a.test/jdoe")

    async def no(email, http):
        return email_accounts.Answer(NOT_REGISTERED)

    async def broken(email, http):
        raise email_accounts.CheckError("Rate limited (HTTP 429) - try again later")

    async def liar(email, http):
        return email_accounts.Answer(REGISTERED)

    checks = [email_accounts.Check("a", "Site A", "site-a.test", "social", "signup", yes, known=["test@gmail.com"]),
              email_accounts.Check("b", "Site B", "site-b.test", "tech", "signin", no, known=["test@gmail.com"]),
              email_accounts.Check("c", "Site C", "site-c.test", "tech", "signup", broken, known=["test@gmail.com"]),
              email_accounts.Check("d", "Site D", "site-d.test", "tech", "signup", liar, known=["test@gmail.com"])]
    patch_accounts(monkeypatch, "all_checks", lambda: checks)
    health = Health(tmp_path / "health.json")
    health.entries = {"d": {"status": email_accounts.SAYS_YES, "detail": "A made-up address came back as registered",
                            "at": 9e9}}
    patch_accounts(monkeypatch, "health", health)


async def _events(email, ids=None):
    return [e async for e in email_accounts.search(email, ids)]


def test_a_search_streams_each_answer_and_leaves_out_a_check_that_says_yes(monkeypatch, tmp_path):
    _fake_checks(monkeypatch, tmp_path)
    events = asyncio.run(_events("jdoe@mail.test"))
    assert events[0]["event_type"] == "started" and events[0]["data"]["checks"] == ["a", "b", "c"]
    # a check whose self-test missed a registered address: its "no" isn't trusted
    email_accounts.health.entries["b"] = {"status": email_accounts.MISSES, "at": 9e9}
    doubted = {e["data"]["id"]: e["data"] for e in asyncio.run(_events("jdoe@mail.test")) if e["event_type"] == "site_result"}
    assert doubted["b"]["status"] == ERROR and "self-test missed" in doubted["b"]["reason"]
    del email_accounts.health.entries["b"]
    assert [x["id"] for x in events[0]["data"]["left_out"]] == ["d"]
    results = {e["data"]["id"]: e["data"] for e in events if e["event_type"] == "site_result"}
    assert results["a"]["status"] == REGISTERED and results["a"]["details"] == {"Username": "jdoe"}
    assert results["c"] == {**results["c"], "status": ERROR, "reason": "Rate limited (HTTP 429) - try again later"}
    assert events[-1]["event_type"] == "completed" and events[-1]["data"]["registered"] == 1
    again = asyncio.run(_events("jdoe@mail.test", ["c"]))
    assert [e["data"]["id"] for e in again if e["event_type"] == "site_result"] == ["c"]

    saved = reduce_email_accounts(events)
    assert saved["email"] == "jdoe@mail.test" and [a["id"] for a in saved["accounts"]] == ["a"]
    assert saved["checks"]["not_registered"] == [{"id": "b", "name": "Site B", "site": "site-b.test"}]
    assert saved["checks"]["error"][0]["reason"].startswith("Rate limited")
    assert saved["stats"]["registered"] == 1 and saved["stats"]["completed"]


def test_cards_and_identifiers_of_a_saved_check():
    result = {"email": "jdoe@mail.test", "accounts": [
        {"id": "gravatar", "name": "Gravatar", "site": "gravatar.com", "category": "social", "method": "signin",
         "status": "registered", "url": "https://gravatar.com/steve88",
         "details": {"Name": "Steve Smith", "Username": "steve88", "Picture": "https://0.gravatar.com/avatar/b642",
                     "Verified accounts": [{"service": "GitHub", "url": "https://github.com/steve88"}]}},
        {"id": "spotify", "name": "Spotify", "site": "spotify.com", "category": "music", "method": "signup",
         "status": "registered"}],
        "checks": {"not_registered": [{"id": "replit", "name": "Replit", "site": "replit.com"}]}}
    record = {"result_id": "r1", "service_name": "email_accounts", "method_name": "check_email",
              "parameters": {"email": "jdoe@mail.test"}, "result": result, "timestamp": "2026-12-07T10:00:00",
              "children": []}
    cards = {c["key"]: c for c in build_cards(record)}
    spotify = cards["account:spotify:email:jdoe@mail.test"]
    assert spotify["kind"] == "account" and ["Registered", "yes (sign-up check)"] in spotify["facts"]
    gravatar = cards["account:gravatar:steve88"]     # the same card as username search's for steve88
    assert gravatar["picture"].startswith("https://0.gravatar.com") and gravatar["subtitle"] == "Steve Smith"
    assert "url:https://github.com/steve88" in gravatar["exposed"]
    keys = {e.key for e, _ in extract_entities(result, "email_accounts")}
    assert {"username:steve88", "name:Steve Smith", "url:https://github.com/steve88"} <= keys
    assert not {k for k in keys if k.startswith("domain:")} - {"domain:mail.test"}   # not the sites asked
    assert not any("avatar" in k for k in keys)


def test_the_route_checks_an_address_and_saves_it(monkeypatch, tmp_path, client, investigation):
    _fake_checks(monkeypatch, tmp_path)
    assert client.get("/api/email-accounts/stream", params={"email": "not an email"}).status_code == 422
    response = client.get("/api/email-accounts/stream", params={"email": "jdoe@mail.test",
                                                               "investigation_id": investigation})
    assert response.status_code == 200 and "site_result" in response.text
    result_id = response.headers["X-Investigation-Result-ID"]
    saved = client.get(f"/api/investigations/{investigation}/results/{result_id}").json()["result"]
    assert saved["service_name"] == "email_accounts" and saved["result"]["accounts"][0]["id"] == "a"
    checks = client.get("/api/email-accounts/checks").json()["checks"]
    assert {c["id"]: c["health"] for c in checks}["d"] == email_accounts.SAYS_YES
    assert client.get("/email-accounts").status_code == 200


def test_recorded_answer_keeps_a_list_read_item_by_item():
    spec = {"registered": {"json": "errors[*].code", "contains": "1011"},
            "not_registered": {"json": "errors[*].field", "equals": "password"}}
    body = json.dumps({"errors": [{"code": 1011, "message": "taken", "field": "email"},
                                  {"code": 1032, "message": "too short", "field": "password"}]})
    assert email_accounts.pruned_answer(spec, 422, body) == [
        422, {"errors": [{"code": 1011, "field": "email"}, {"code": 1032, "field": "password"}]}]


def test_recorded_answer_keeps_the_text_of_the_rule_that_decided():
    spec = {"registered": {"all": [{"contains": "mase-error"}, {"contains": "already"}]},
            "not_registered": {"contains": "at least 6 characters"}}
    page = "<div>mase-error: an account already exists</div><div hidden>at least 6 characters</div>"
    assert email_accounts.pruned_answer(spec, 200, page) == [200, "mase-error … already"]
    assert email_accounts.pruned_answer(spec, 200, "<b>at least 6 characters</b>") == [200, "at least 6 characters"]


def test_airtable_a_failed_request_is_not_an_account(monkeypatch):
    async def token(name, step, values, http):
        return "TOKEN"
    patch_accounts(monkeypatch, "_token", token)
    login_page = FakeClient(lambda *a: _response(200, "<html><title>Sign in - Airtable</title>{\"query\":{}}</html>"))
    assert _run(_check("airtable"), "test@gmail.com", login_page).status == ERROR


def _pandora_client(unique):
    from utils.blowfish import Blowfish
    sync = Blowfish(email_accounts.PANDORA_KEYS[1]).encrypt(b"abcd1796727999\0\0").hex()

    def answer(method, url, body, form):
        if "auth.partnerLogin" in url:
            return _response(200, {"stat": "ok", "result": {"partnerAuthToken": "VAT/ok=", "partnerId": "42",
                                                             "syncTime": sync}})
        if unique is None:
            return _response(200, {"stat": "fail", "message": "An unexpected error occurred", "code": 0})
        return _response(200, {"stat": "ok", "result": {"isUnique": unique, "isValid": True}})
    return FakeClient(answer)


def test_pandora_asks_its_app_api():
    client = _pandora_client(False)
    assert _run(_check("pandora"), "test@gmail.com", client).status == REGISTERED
    question = client.asked[-1]
    assert "method=user.validateUsername" in question["url"] and "auth_token=VAT%2Fok%3D" in question["url"]
    assert _run(_check("pandora"), "nobody@gmail.com", _pandora_client(True)).status == NOT_REGISTERED
    failed = _run(_check("pandora"), "nobody@gmail.com", _pandora_client(None))
    assert failed.status == ERROR and "Pandora says" in failed.reason


def test_mapmywalk_without_a_session_only_says_whether_it_exists(monkeypatch):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: default)

    def answer(method, url, body, form):
        if "find-user-by-email" in url:
            return _response(200, {"userExists": "@test" in url or "test%40" in url})
        return _response(200, "<html><title>login</title></html>")
    assert _run(_check("mapmywalk"), "test@gmail.com", FakeClient(answer)).status == REGISTERED
    assert _run(_check("mapmywalk"), "nobody@gmail.com", FakeClient(answer)).status == NOT_REGISTERED


def test_mapmywalk_with_a_session_returns_the_profile(monkeypatch):
    patch_accounts(monkeypatch, "get_setting",
                        lambda key, default=None: {"MAPMY_TOKEN": "US.TOK", "MAPMY_API_KEY": "KEY"}.get(key, default))
    search = {"_embedded": {"user": [{"id": 94525078, "display_name": "Salvador L", "username": "salvador94525078"}]}}
    full = {"id": 94525078, "username": "salvador94525078", "first_name": "Salvador",
            "location": {"locality": "Austin", "region": "Texas", "country": "US"},
            "date_joined": "2015-03-21T09:00:00+00:00", "last_login": "2026-11-30T12:00:00+00:00"}

    def answer(method, url, body, form):
        if url.rstrip("/").endswith("94525078"):
            return _response(200, full)
        if "/user/?q=" in url:
            return _response(200, search if "nobody" not in url else {"_embedded": {"user": []}})
        return _response(200, {})
    client = FakeClient(answer)
    found = _run(_check("mapmywalk"), "test@gmail.com", client)
    assert found.status == REGISTERED
    assert found.details == {"Name": "Salvador L", "Username": "salvador94525078",
                             "Picture": "https://cdn01.mapmyfitness.com/profile/94525078/picture?size=medium",
                             "Location": "Austin, Texas, US", "Joined": "2015-03-21", "Last active": "2026-11-30"}
    assert found.url == "https://www.mapmywalk.com/profile/salvador94525078/"
    assert "Authorization" in client.asked[0]["headers"] and client.asked[0]["headers"]["Api-Key"] == "KEY"
    assert _run(_check("mapmywalk"), "nobody@gmail.com", client).status == NOT_REGISTERED


def test_mapmywalk_an_expired_session_says_so(monkeypatch):
    patch_accounts(monkeypatch, "get_setting",
                        lambda key, default=None: {"MAPMY_TOKEN": "US.OLD", "MAPMY_API_KEY": "KEY"}.get(key, default))
    expired = _run(_check("mapmywalk"), "test@gmail.com", FakeClient(lambda *a: _response(401, {"error": "invalid_token"})))
    assert expired.status == ERROR and "expired" in expired.reason


# A found account as Stripe answered for a throwaway address (December 2026; the account ID made up,
# secrets and Stripe's experiments left out), with a saved card, an address and a field it may add
STRIPE_LINK_FOUND = {
    "exists": True, "account_id": "acct_1KZjTest0000Link", "avatar": None, "onboarded_to_balance": None,
    "available_partner_accounts": [], "link_brand": "link", "publishable_key": "pk_live_consumer",
    "auth_session_client_secret": None, "error_message": None, "some_new_field": "kept",
    "displayable_payment_details": {"default_card_brand": "VISA", "default_payment_type": "CARD", "last_4": None,
                                    "number_of_saved_payment_details": 1, "requires_recollection": None},
    "redacted_payment_details": [{"id": "csmrpd_1", "brand": "VISA", "last4": "4242", "exp_month": 12}],
    "shipping_addresses": [{"id": "csmras_1", "address": {"country": "DE", "postal_code": "101**"}}],
    "settings": {"has_passkey": False, "is_opted_out_of_sms": True, "email_otp_requires_additional_info": True},
    "consumer_session": {"client_secret": "TA3Z", "email_address": "test@gmail.com", "link_session_key": "lsk",
                         "downscoped_client_secret": None, "phone_number_country": None, "unredacted_phone_number": None,
                         "redacted_phone_number": "+9*********01", "redacted_formatted_phone_number": "****** ***01",
                         "current_authentication_level": "NOT_AUTHENTICATED", "verification_sessions": [],
                         "support_payment_details_types": ["CARD", "BANK_ACCOUNT"],
                         "available_verification_factors": [{"type": t, "id": "casvf_x", "temporarily_disabled": False}
                                                            for t in ("SMS", "EMAIL", "PHONE_MATCH", "SNA")]},
}
STRIPE_LINK_NONE = {"account_id": None, "avatar": None, "consumer_session": None, "exists": False,
                    "error_message": "No consumer found for the given email address.", "link_brand": "link",
                    "onboarded_to_balance": None, "publishable_key": None}


def test_stripe_link_gives_the_account_and_only_looks_it_up():
    client = FakeClient(lambda *a: _response(200, STRIPE_LINK_FOUND))
    found = _run(_check("stripe_link"), "Test@Gmail.com", client)
    assert found.status == REGISTERED
    assert found.details == {"Account ID": "acct_1KZjTest0000Link", "Phone": "+9*********01",
                             "Default payment": "VISA", "Default payment type": "CARD", "Saved payment methods": 1,
                             "Saved cards": ["VISA, 4242, 12"], "Shipping addresses": ["DE, 101**"],
                             "Signs in with": ["SMS code", "email code"], "Opted out of SMS": True,
                             "Some new field": "kept"}
    assert "secret" not in json.dumps(found.details) and "lsk" not in json.dumps(found.details)
    [question] = client.asked       # only the lookup: never the call that sends the one-time code
    assert question["url"].endswith("/consumers/sessions/lookup") and question["form"]["key"].startswith("pk_live_")
    assert question["form"]["email_address"] == "test@gmail.com"
    assert _run(_check("stripe_link"), "nobody@gmail.com",
                FakeClient(lambda *a: _response(200, STRIPE_LINK_NONE))).status == NOT_REGISTERED
    refused = FakeClient(lambda *a: _response(401, {"error": {"message": "Invalid API Key provided: pk_live_***XYZ"}}))
    answer = _run(_check("stripe_link"), "nobody@gmail.com", refused)
    assert answer.status == ERROR and "Invalid API Key" in answer.reason
    for odd in (_response(200, {"something": "new"}), _response(403, "<title>Just a moment...</title>")):
        assert _run(_check("stripe_link"), "nobody@gmail.com", FakeClient(lambda *a, odd=odd: odd)).status == ERROR


MS_PAGE = ('ServerData={"urlGetCredentialType":"https://login.live.com/GetCredentialType.srf?opid=AB&id=1&uaid='
           '0123456789abcdef0123456789abcdef","sFTTag":"<input type=\\"hidden\\" name=\\"PPFT\\" id=\\"i0327\\" '
           'value=\\"FLOW1\\"/>"}')


def _microsoft_client(silent, shown, exists=0):
    def answer(method, url, body, form):
        if "microsoftonline.com" in url:
            return _response(200, {"IfExistsResult": exists, "ThrottleStatus": 0})
        if url.endswith("login.srf"):
            return _response(200, MS_PAGE)
        return _response(200, {"IfExistsResult": 0, "Credentials": silent if body["otclogindisallowed"] else shown})
    return FakeClient(answer)


def test_microsoft_shows_how_the_account_signs_in_and_its_masked_proofs():
    silent = {"PrefCredential": 1, "HasPassword": 1, "IsPasswordDisabled": 0, "HasRemoteNGC": 1, "HasFido": 0,
              "HasPhone": 0, "HasGoogleFed": 1}
    shown = {**silent, "HasPhone": 1, "OTCNotAutoSent": 1, "OtcLoginEligibleProofs": [
        {"type": 1, "display": "test@gmail.com", "otcSent": False},
        {"type": 2, "display": "ar*****@outlook.com", "otcSent": False},
        {"type": 3, "display": "*********23", "otcSent": False}]}
    client = _microsoft_client(silent, shown)
    found = _run(_check("microsoft"), "test@gmail.com", client)
    assert found.status == REGISTERED
    assert found.details == {"Signs in with": ["password", "authenticator app", "Google", "one-time code"],
                             "Sign-in addresses": ["ar*****@outlook.com"], "Phones": ["*********23"]}
    asks = [q for q in client.asked if "GetCredentialType.srf" in q["url"]]
    # first the silent question (nothing can be sent), then the one with the proofs
    assert [q["json"]["otclogindisallowed"] for q in asks] == [True, False]
    assert all(q["json"]["isRemoteNGCSupported"] is False and q["json"]["isFidoSupported"] is False
               and q["json"]["flowToken"] == "FLOW1" for q in asks)


def test_microsoft_never_asks_for_the_proofs_of_a_passwordless_account():
    silent = {"PrefCredential": 3, "HasPassword": 0, "IsPasswordDisabled": 1, "HasRemoteNGC": 0, "HasFido": 1}
    client = _microsoft_client(silent, {"OtcLoginEligibleProofs": [{"type": 1, "display": "x", "otcSent": True}]})
    found = _run(_check("microsoft"), "test@gmail.com", client)
    assert found.status == REGISTERED and found.details["Passwordless"] is True
    assert found.details["Signs in with"] == ["passkey"]
    assert [q["json"]["otclogindisallowed"] for q in client.asked if "GetCredentialType.srf" in q["url"]] == [True]


def test_microsoft_without_an_account_and_with_a_changed_page():
    assert _run(_check("microsoft"), "nobody@gmail.com", _microsoft_client({}, {}, exists=1)).status == NOT_REGISTERED
    changed = FakeClient(lambda method, url, *a: _response(200, {"IfExistsResult": 0, "ThrottleStatus": 0})
                         if "microsoftonline" in url else _response(200, "<html>new page</html>"))
    found = _run(_check("microsoft"), "test@gmail.com", changed)
    assert found.status == REGISTERED and "needs updating" in found.details["Sign-in details"]


def _aliexpress_client(step):
    """Seeds _m_h5_tk on the first API call (as AliExpress does), then answers with the step."""
    calls = {"n": 0}
    def answer(method, url, body, form):
        if "login.aliexpress.com" in url and method == "GET":
            return _response(200, "<html></html>")
        calls["n"] += 1
        if calls["n"] == 1 and not AliClient.cookies.get("_m_h5_tk"):
            AliClient.cookies["_m_h5_tk"] = "abc123_1700000000000"
            return _response(200, {"api": "mtop...", "ret": ["FAIL_SYS_TOKEN_EMPTY::token empty"]})
        return _response(200, {"api": "mtop...", "ret": ["SUCCESS::调用成功"],
                               "data": {"returnObject": step, "codeInfo": "..."}})
    return answer


class AliClient(FakeClient):
    cookies: dict = {}


def test_aliexpress_existence_with_the_token_handshake():
    AliClient.cookies = {}
    reg = AliClient(_aliexpress_client("LOGIN"))
    AliClient.cookies = reg.cookies = {}
    found = _run(_check("aliexpress"), "test@test.com", reg)
    assert found.status == REGISTERED
    # the signed call is retried after the first answer seeds the token
    signed = [a for a in reg.asked if "acs.aliexpress.com" in a["url"]]
    assert len(signed) == 2 and all("sign=" in a["url"] for a in signed)
    assert all(a["form"] == {"data": '{"passport":"test@test.com"}'} for a in signed)
    AliClient.cookies = {}
    miss = AliClient(_aliexpress_client("REGISTER"))
    miss.cookies = AliClient.cookies = {}
    assert _run(_check("aliexpress"), "nobody@gmail.com", miss).status == NOT_REGISTERED
    # a bot/ error answer is "couldn't tell", never not registered
    AliClient.cookies = {"_m_h5_tk": "x_1"}
    odd = AliClient(lambda *a: _response(200, {"ret": ["SUCCESS::ok"], "data": {"returnObject": "OTHER"}}))
    odd.cookies = {"_m_h5_tk": "x_1"}
    assert _run(_check("aliexpress"), "nobody@gmail.com", odd).status == ERROR


NPM_SEARCH = {"objects": [
    {"package": {"name": "tap", "publisher": {"username": "janedoe", "email": "jane@example.test"},
                 "author": {"name": "Jane Doe", "email": "jane@example.test"},
                 "maintainers": [{"username": "janedoe", "email": "jane@example.test"},
                                 {"username": "othermaint", "email": "someone@else.com"}],
                 "links": {"repository": "git+https://github.com/janedoe/tap-thing.git"}}},
    {"package": {"name": "release-bot-pkg", "publisher": {"username": "github-actions", "email": "bot@github.com"},
                 "maintainers": [{"username": "janedoe", "email": "jane@example.test"}]}},
    {"package": {"name": "unrelated", "publisher": {"username": "someoneelse", "email": "x@y.com"}}}]}


def test_npm_keeps_only_the_account_whose_email_matches():
    found = _run(_check("npm"), "Jane@example.test", FakeClient(lambda *a: _response(200, NPM_SEARCH)))
    assert found.status == REGISTERED
    # janedoe (publisher/author/maintainer of tap, maintainer of the bot package); never a co-maintainer or the bot
    assert found.details == {"Username": "janedoe", "Name": "Jane Doe",
                             "Repository": "git+https://github.com/janedoe/tap-thing.git",
                             "Packages": ["tap", "release-bot-pkg"], "Package count": 2}
    assert found.url == "https://www.npmjs.com/~janedoe"
    # a full-text match that doesn't carry the address in any email field is not an account
    noise = {"objects": [{"package": {"name": "mentions-it", "description": "contact nobody@gmail.com",
                                      "publisher": {"username": "p", "email": "p@p.com"}}}]}
    assert _run(_check("npm"), "nobody@gmail.com", FakeClient(lambda *a: _response(200, noise))).status == NOT_REGISTERED
    assert _run(_check("npm"), "nobody@gmail.com", FakeClient(lambda *a: _response(200, {"objects": []}))).status == NOT_REGISTERED


# The breaches an address is in (services/email_breaches.py); answers shaped as the two sources gave them
XON_FOUND = {"BreachMetrics": {"risk": [{"risk_label": "High", "risk_score": 72}],
                               "passwords_strength": [{"PlainText": 1, "EasyToCrack": 0, "StrongHash": 2, "Unknown": 0}]},
             "ExposedBreaches": {"breaches_details": [
                 {"breach": "Doordash-2026", "domain": "doordash.com", "xposed_date": "2026",
                  "xposed_data": "Email addresses;Names;Phone numbers", "xposed_records": 4900000,
                  "password_risk": "unknown", "details": "A food delivery platform...", "verified": "Yes"},
                 {"breach": "Thingiverse", "domain": "thingiverse.com", "xposed_date": "2021",
                  "xposed_data": "Names;Passwords;Dates of birth", "xposed_records": 2307657, "password_risk": "hardtocrack"}]},
             "PastesSummary": {"cnt": 0}}
LEAKCHECK_FOUND = {"success": True, "found": 3, "fields": ["username", "password", "dob"],
                   "sources": [{"name": "Doordash.com", "date": "2026-07"}, {"name": "Mpgh.net", "date": "2015-10"}]}


def _breach_client(xon, leakcheck):
    def route(method, url, body, form):
        return _response(*(xon if "xposedornot" in url else leakcheck))
    return FakeClient(route)


def test_breaches_from_both_sources_as_one_list():
    from services import email_breaches
    found = asyncio.run(email_breaches.lookup("jdoe@mail.test", _breach_client((200, XON_FOUND), (200, LEAKCHECK_FOUND))))
    assert found["checked"] == ["XposedOrNot", "LeakCheck"] and not found["problems"]
    names = [b["name"] for b in found["breaches"]]
    assert names == ["Doordash-2026", "Thingiverse", "Mpgh.net"]        # newest first, Doordash once
    doordash = found["breaches"][0]
    assert doordash["date"] == "2026-07" and doordash["sources"] == ["XposedOrNot", "LeakCheck"]
    assert doordash["data"] == ["Email addresses", "Names", "Phone numbers"] and doordash["records"] == 4900000
    assert found["breaches"][1]["passwords"] == "hashed (strong)"
    assert found["risk"] == {"label": "High", "score": 72} and found["fields"] == ["username", "password", "dob"]
    assert found["passwords"] == {"plain text": 1, "strongly hashed": 2}


def test_a_breach_source_that_fails_is_not_no_breaches():
    from services import email_breaches
    none = asyncio.run(email_breaches.lookup("jdoe@mail.test", _breach_client(
        (200, {"Error": "Not found", "email": None}), (200, {"success": False, "error": "Not found"}))))
    assert none["breaches"] == [] and none["checked"] == ["XposedOrNot", "LeakCheck"]
    half = asyncio.run(email_breaches.lookup("jdoe@mail.test", _breach_client(
        (429, "Too Many Requests"), (200, {"success": False, "error": "Too many requests"}))))
    assert half["checked"] == [] and half["breaches"] == []
    assert [p["source"] for p in half["problems"]] == ["XposedOrNot", "LeakCheck"]
    assert "rate limited" in half["problems"][0]["reason"]


def test_a_search_adds_the_breaches_only_when_asked(monkeypatch, tmp_path):
    from services import email_breaches
    _fake_checks(monkeypatch, tmp_path)
    events = asyncio.run(_events("jdoe@mail.test"))
    assert events[0]["data"]["breaches"] is False and not [e for e in events if e["event_type"] == "breaches"]

    async def lookup(email, http):
        return {"breaches": [{"name": "Doordash-2026", "domain": "doordash.com", "date": "2026-07",
                              "data": ["Names", "Passwords"], "sources": ["XposedOrNot"]}],
                "checked": ["XposedOrNot"], "problems": []}
    monkeypatch.setattr(email_breaches, "enabled", lambda: True)
    monkeypatch.setattr(email_breaches, "lookup", lookup)
    events = asyncio.run(_events("jdoe@mail.test"))
    assert events[0]["data"]["breaches"] is True and events[-1]["event_type"] == "completed"
    assert [e for e in events if e["event_type"] == "breaches"][0]["data"]["checked"] == ["XposedOrNot"]
    # a re-check of sites that couldn't tell doesn't ask again
    assert not [e for e in asyncio.run(_events("jdoe@mail.test", ["c"])) if e["event_type"] == "breaches"]

    saved = reduce_email_accounts(events)
    assert saved["breaches"]["breaches"][0]["name"] == "Doordash-2026"
    record = {"result_id": "r1", "service_name": "email_accounts", "method_name": "check_email",
              "parameters": {"email": "jdoe@mail.test"}, "result": saved, "timestamp": "2026-12-11T10:00:00",
              "children": []}
    cards = {c["key"]: c for c in build_cards(record)}
    breach = cards["breach:doordash:email:jdoe@mail.test"]     # as another module's record of it
    assert breach["kind"] == "breach" and "password" in breach["flags"] and breach["date"].startswith("2026")
    keys = {e.key for e, _ in extract_entities(saved, "email_accounts")}
    assert "domain:doordash.com" not in keys                 # the breached site isn't the target's


def test_public_profiles_link_to_the_account_and_say_who():
    orcid = {"num-found": 1, "expanded-result": [{"orcid-id": "0000-0002-1825-0097", "given-names": "Josiah",
                                                  "family-names": "Carberry", "institution-name": ["Brown University"],
                                                  "email": ["j.carberry@mail.test"]}]}
    client = FakeClient(lambda *a: _response(200, orcid))
    answer = _run(_check("orcid"), "J.Carberry@mail.test", client)
    assert parse_qs(urlsplit(client.asked[0]["url"]).query)["q"] == ['email:"j.carberry@mail.test"']   # it's case-sensitive
    assert answer.url == "https://orcid.org/0000-0002-1825-0097"
    assert answer.details["Name"] == "Josiah Carberry" and answer.details["Works at"] == ["Brown University"]
    person = {"name": "jcarberry", "display_name": "Josiah Carberry", "date_created": "2005-11-07T18:21:30+00:00",
              "is_team": False, "web_link": "https://launchpad.net/~jcarberry"}
    answer = _run(_check("launchpad"), "j.carberry@mail.test", FakeClient(lambda *a: _response(200, person)))
    assert answer.url == "https://launchpad.net/~jcarberry" and answer.details["Joined"] == "2005-11-07"
    assert "Team" not in answer.details
    del person["web_link"]
    assert _run(_check("launchpad"), "j.carberry@mail.test", FakeClient(lambda *a: _response(200, person))).url is None
    ics = "BEGIN:VCALENDAR\r\nX-WR-CALNAME:Josiah Carberry\r\nX-WR-TIMEZONE:America/New_York\r\nBEGIN:VEVENT\r\nSUMMARY:Office hours\r\n"
    answer = _run(_check("google_calendar"), "j.carberry@mail.test", FakeClient(lambda *a: _response(200, ics)))
    assert answer.details == {"Calendar": "Josiah Carberry", "Time zone": "America/New_York", "An event": "Office hours"}


def _with_settings(monkeypatch, **settings):
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))


def test_voxer_finds_the_profile_behind_an_address_with_the_operators_session(monkeypatch):
    _with_settings(monkeypatch)
    answer = _run(_check("voxer"), "j.doe@mail.test", FakeClient(lambda *a: _response(500, "")))
    assert answer.status == SKIPPED and "Voxer session" in answer.reason
    _with_settings(monkeypatch, VOXER_SESSION_KEY="session+key&value=1", VOXER_COOKIES="Cookie: wc_rc=abc",
                   VOXER_ROUTER="https://gcp1-prod-nr51.voxer.com/")
    found = {"content_type": "search_results", "total": 1,
             "rows": [{"user_id": "u1", "first": "John", "last": "Doe", "username": "jdoe",
                       "image_url": "https://cdn.voxer.com/p/u1.jpg", "is_team": 0}]}
    client = FakeClient(lambda *a: _response(200, found))
    hit = _run(_check("voxer"), "j.doe@mail.test", client)
    [asked] = client.asked
    assert asked["url"].startswith("https://gcp1-prod-nr51.voxer.com/4/cs/progressive_search?now=")
    params = parse_qs(urlsplit(asked["url"]).query)
    assert params["Rv_session_key"] == ["session+key&value=1"]
    assert float(params["now"][0]) > 0
    assert asked["headers"]["Cookie"] == "wc_rc=abc"
    assert asked["headers"]["Content-Type"] == "text/plain"
    body = json.loads(asked["content"])
    assert body["q"] == "j.doe@mail.test" and body["index"] == "profiles"
    assert body["message_id"] and body["create_time"] and body["model"]
    assert hit.status == REGISTERED and hit.details == {"Name": "John Doe", "Username": "jdoe",
                                                        "Picture": "https://cdn.voxer.com/p/u1.jpg", "User ID": "u1"}
    # a team, the stock picture, an empty search
    teams_only = {"rows": [{"user_id": "t1", "name": "Ops", "is_team": 1}]}
    assert _run(_check("voxer"), "x@mail.test", FakeClient(lambda *a: _response(200, teams_only))).status == NOT_REGISTERED
    stock = {"rows": [{"user_id": "u2", "name": "Ann", "avatar_url": "/assets/img/person.png"}]}
    assert "Picture" not in _run(_check("voxer"), "a@mail.test", FakeClient(lambda *a: _response(200, stock))).details
    assert _run(_check("voxer"), "n@mail.test", FakeClient(lambda *a: _response(200, {"rows": []}))).status == NOT_REGISTERED
    expired = _run(_check("voxer"), "n@mail.test", FakeClient(lambda *a: _response(403, "")))
    assert expired.status == ERROR and "expired" in expired.reason
    # a router that isn't Voxer's is not used
    _with_settings(monkeypatch, VOXER_SESSION_KEY="session-key", VOXER_ROUTER="evil.example.com")
    assert _run(_check("voxer"), "n@mail.test", FakeClient(lambda *a: _response(200, found))).status == SKIPPED


def test_voxer_authenticates_with_the_session_key_without_cookies(monkeypatch):
    _with_settings(monkeypatch, VOXER_SESSION_KEY=" session-key ", VOXER_ROUTER="gcp1-prod-nr51.voxer.com")
    found = {"rows": [{"user_id": "u1", "name": "John Doe", "username": "jdoe",
                       "avatar_url": "https://cdn.voxer.com/p/u1.jpg"}]}
    client = FakeClient(lambda *a: _response(200, found))
    hit = _run(_check("voxer"), " j.doe@mail.test ", client)
    assert hit.status == REGISTERED and hit.details["Name"] == "John Doe" and hit.details["Username"] == "jdoe"
    [asked] = client.asked
    assert parse_qs(urlsplit(asked["url"]).query)["Rv_session_key"] == ["session-key"]
    assert "Cookie" not in asked["headers"]
    assert json.loads(asked["content"])["q"] == "j.doe@mail.test"


@pytest.mark.parametrize("settings", [
    {"VOXER_COOKIES": "wc_rc=abc", "VOXER_ROUTER": "gcp1-prod-nr51.voxer.com"},
    {"VOXER_SESSION_KEY": " ", "VOXER_ROUTER": "gcp1-prod-nr51.voxer.com"},
    {"VOXER_SESSION_KEY": "session-key"},
])
def test_voxer_requires_a_session_key_and_router_before_asking(monkeypatch, settings):
    _with_settings(monkeypatch, **settings)
    client = FakeClient(lambda *a: _response(200, {"rows": []}))
    answer = _run(_check("voxer"), "j.doe@mail.test", client)
    assert answer.status == SKIPPED and "VOXER_SESSION_KEY" in answer.reason
    assert client.asked == []


@pytest.mark.parametrize("status, payload", [
    (401, ""), (403, ""),
    (200, {"error": 'Missing Rv_session_key in request query_string= now="1"', "rows": []}),
    (200, {"error": "Invalid Rv_session_key session-key", "rows": []}),
])
def test_voxer_reports_rejected_sessions_without_exposing_the_key(monkeypatch, status, payload):
    _with_settings(monkeypatch, VOXER_SESSION_KEY="session-key", VOXER_ROUTER="gcp1-prod-nr51.voxer.com")
    answer = _run(_check("voxer"), "j.doe@mail.test", FakeClient(lambda *a: _response(status, payload)))
    assert answer.status == ERROR and "VOXER_SESSION_KEY" in answer.reason
    assert "session-key" not in answer.reason


@pytest.mark.parametrize("payload", [None, [], "bad json", {}, {"rows": {}},
                                      {"error": "Search failed", "rows": []}])
def test_voxer_does_not_treat_unexpected_answers_as_a_missing_account(monkeypatch, payload):
    _with_settings(monkeypatch, VOXER_SESSION_KEY="session-key", VOXER_ROUTER="gcp1-prod-nr51.voxer.com")
    answer = _run(_check("voxer"), "j.doe@mail.test", FakeClient(lambda *a: _response(200, payload)))
    assert answer.status == ERROR


def test_teams_without_a_token_is_not_asked_and_with_one_says_who(monkeypatch):
    _with_settings(monkeypatch)
    answer = _run(_check("teams"), "j.doe@corp.test", FakeClient(lambda *a: _response(500, "")))
    assert answer.status == email_accounts.SKIPPED and "Teams token" in answer.reason
    _with_settings(monkeypatch, TEAMS_TOKEN="Bearer eyJ0.x.y", TEAMS_REGION="amer")
    found = [{"tenantId": "9188040d-6c67-4c5b-b112-36a304b66dad", "displayName": "John Doe", "tenantName": "Contoso",
              "userPrincipalName": "jdoe@corp.test", "type": "Federated", "objectId": "1f2e", "accountEnabled": True,
              "mri": "8:orgid:1f2e"}]
    presence = [{"mri": "8:orgid:1f2e", "presence": {"availability": "Away", "activity": "Away", "deviceType": "Mobile",
                                                     "calendarData": {"outOfOfficeNote": {"message": "Back Monday"}}}}]

    def answer(method, url, body, form):
        if "presence" in url:
            return _response(200, presence)
        return _response(200, [] if "nobody" in url else found)
    client = FakeClient(answer)
    found_answer = _run(_check("teams"), "j.doe@corp.test", client)
    assert client.asked[0]["url"].startswith("https://teams.microsoft.com/api/mt/amer/")
    assert client.asked[0]["headers"]["Authorization"] == "Bearer eyJ0.x.y"
    assert found_answer.status == REGISTERED and found_answer.details == {
        "Name": "John Doe", "Organisation": "Contoso", "Sign-in name": "jdoe@corp.test", "Account": "Federated",
        "Tenant ID": "9188040d-6c67-4c5b-b112-36a304b66dad", "Object ID": "1f2e", "Availability": "Away",
        "Activity": "Away", "Device": "Mobile", "Out of office": "Back Monday"}
    assert _run(_check("teams"), "nobody@corp.test", FakeClient(answer)).status == NOT_REGISTERED
    expired = _run(_check("teams"), "j.doe@corp.test", FakeClient(lambda *a: _response(401, "")))
    assert expired.status == ERROR and "expired" in expired.reason
    # presence that wants another token: the rest still comes
    client = FakeClient(lambda m, url, b, f: _response(401, "") if "presence" in url else _response(200, found))
    assert _run(_check("teams"), "j.doe@corp.test", client).details["Organisation"] == "Contoso"


def test_runtastic_signs_the_request_and_reads_exists(monkeypatch):
    def said(method, url, body, form):
        said.email = body["email"]
        return _response(200, {"exists": "false" if "nobody" in body["email"] else "true"})
    client = FakeClient(said)
    found = _run(_check("runtastic"), "j.doe@gmail.com", client)
    sent = client.asked[0]
    assert sent["url"].endswith("/auth/checkUserExist.json")
    assert sent["headers"]["X-App-Key"] == "com.runtastic.android"
    expected = hashlib.sha1(("--com.runtastic.android--" + email_accounts.RUNTASTIC_APP_SECRET
                             + "--" + sent["headers"]["X-Date"] + "--").encode()).hexdigest()
    assert sent["headers"]["X-Auth-Token"] == expected    # the token signs the submitted X-Date
    assert found.status == REGISTERED
    assert _run(_check("runtastic"), "nobody@gmail.com", client).status == NOT_REGISTERED
    blocked = _run(_check("runtastic"), "a@b.test", FakeClient(lambda *a: _response(406, "")))
    assert blocked.status == ERROR


def test_18birdies_encrypts_the_request_and_reads_the_error_code():
    def said(method, url, body, form):
        sent = json.loads(email_accounts._birdies_aes(form, decrypt=True))
        said.email = sent["email"]
        code = 3 if "nobody" not in sent["email"] else None     # 3 = EMAIL_ALREADY_REGISTERED
        reply = {"requestId": {"id": "x"}} if code is None else {"errorCode": code, "requestId": {"id": "x"}}
        enc = email_accounts._birdies_aes(json.dumps(reply).encode())
        return BrowserResponse(status_code=200, headers={"content-type": "application/binary"}, content=enc)
    client = FakeClient(said)
    found = _run(_check("18birdies"), "j.doe@gmail.com", client)
    sent = client.asked[0]
    assert sent["url"].endswith("/api/user/checkEmail")
    assert sent["headers"]["Content-Type"] == "application/binary"
    assert said.email == "j.doe@gmail.com"                      # the body round-trips through AES
    assert found.status == REGISTERED
    assert _run(_check("18birdies"), "nobody@gmail.com", client).status == NOT_REGISTERED
    gated = FakeClient(lambda *a: _response(400, {"reasonCode": 8, "isWholeAppNeedUpgrade": True}))
    assert _run(_check("18birdies"), "a@b.test", gated).status == ERROR


def _duo_jwt(sub=290380859557903):
    import base64
    body = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"eyJ0.{body}.sig"


def _duo_assoc(uid, user_name, display_name=None, picture=None):
    return {"user_id": uid, "user_name": user_name, "display_name": display_name,
            "picture": picture, "is_direct_match": True, "common_contacts_score": 0.0}


def _duo_client(known=None, profiles=None):
    """Models Duolingo contact sync: /contacts POST adds the synced hashes; an account whose hash is
    synced shows on /contacts/associations as a direct match; /users/<id> returns its public profile.
    ``known`` maps an address hash to the account's association entry; ``profiles`` maps id -> extra
    profile fields (XP, courses, ...)."""
    known = known if known is not None else {
        email_accounts._duo_hash("jane@mail.test"): _duo_assoc(123, "jdoe42", "John",
                                                               "https://simg-ssl.duolingo.com/x.png")}
    profiles = profiles if profiles is not None else {123: {"totalXp": 5000, "streak": 30,
                                                           "courses": [{"title": "Spanish", "xp": 4000}]}}
    state = {"synced": set(), "posts": 0}

    def answer(method, url, body, form):
        if method == "POST" and "/contacts" in url:
            state["posts"] += 1
            state["synced"] |= {h for c in body.get("contacts", []) for h in c.get("hashed_identifiers", [])}
            return _response(200, {})
        if "/contacts/associations" in url:
            return _response(200, {"associations": [a for h, a in known.items() if h in state["synced"]]})
        if "/users/" in url:                                  # the profile fetch by id
            uid = int(url.split("/users/")[1].split("?")[0])
            return _response(200, {"id": uid, **profiles.get(uid, {})})
        return _response(404, "")
    return FakeClient(answer), state


def test_vagaro_sends_the_pages_aes_headers():
    import base64
    import pyaes
    key, iv = base64.b64encode(b"k" * 16).decode(), base64.b64encode(b"i" * 16).decode()
    page = f'<input type="hidden" id="hdnAESKey" value="{key}" /><input id="hdnAESIV" type="hidden" value="{iv}">'

    def client(d):
        return FakeClient(lambda method, url, body, form: _response(200, page) if method == "GET"
                          else _response(200, {"d": d}))
    profile = {"UserID": 123, "FirstName": "Jane", "LastName": "Doe", "Cell": "5551234567",
               "City": "Austin", "Photo": "x.jpg", "CDNUrl": "https://assets.vagaro.com/s-user/"}
    taken = client(profile)
    answer = _run(_check("vagaro"), "jane@mail.test", taken)
    assert answer.status == REGISTERED
    assert answer.details == {"Name": "Jane Doe", "Phone": "5551234567", "City": "Austin",
                              "Picture": "https://assets.vagaro.com/s-user/x.jpg", "User ID": 123}
    asked = taken.asked[-1]
    assert asked["headers"]["K"] == key and asked["headers"]["I"] == iv
    opened = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(b"k" * 16, iv=b"i" * 16))
    assert opened.feed(base64.b64decode(asked["headers"]["Val"])) + opened.feed() == iv.encode()
    assert json.loads(json.loads(asked["form"])["Data"])["objEntity"]["EmailId"] == "jane@mail.test"
    assert _run(_check("vagaro"), "nobody@mail.test", client(None)).status == NOT_REGISTERED
    gone = FakeClient(lambda *a: _response(200, "<html>changed</html>"))
    answer = _run(_check("vagaro"), "nobody@mail.test", gone)
    assert answer.status == ERROR and "needs updating" in answer.reason


def test_duolingo_matches_by_contact_sync_and_caches(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen.json")
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    _with_settings(monkeypatch)
    assert _run(_check("duolingo"), "j@mail.test", FakeClient(lambda *a: _response(500, ""))).status == email_accounts.SKIPPED
    _with_settings(monkeypatch, DUOLINGO_JWT=_duo_jwt())

    # a stale match from an earlier upload is already synced; the new upload must be told apart
    known = {email_accounts._duo_hash("jane@mail.test"): _duo_assoc(123, "jdoe42", "John",
                                                                   "https://simg-ssl.duolingo.com/x.png"),
             "oldhash": _duo_assoc(555, "staleguy")}
    client, state = _duo_client(known=known)
    state["synced"].add("oldhash")                    # staleguy already matched before this lookup
    answer = _run(_check("duolingo"), "Jane@Mail.test", client)
    assert answer.status == REGISTERED and answer.url == "https://www.duolingo.com/profile/jdoe42"
    assert answer.details == {"Username": "jdoe42", "Name": "John",
                              "Picture": "https://simg-ssl.duolingo.com/x.png", "Streak": 30,
                              "Total XP": 5000, "Courses": ["Spanish (4000 XP)"], "User ID": 123}
    # it uploaded the address hashed as the app does; staleguy (already synced) was never returned
    upload = next(a for a in client.asked if a["method"] == "POST")
    assert upload["json"]["contacts"][0]["hashed_identifiers"] == [email_accounts._duo_hash("jane@mail.test")]
    assert upload["json"]["contacts"][0]["email_address"] == "Jane@Mail.test"

    # a second lookup of the same address is served from the cache: no upload at all
    cached_client, _ = _duo_client()
    again = _run(_check("duolingo"), "jane@mail.test", cached_client)
    assert again.status == REGISTERED and again.details["Username"] == "jdoe42"
    assert not any(a["method"] == "POST" for a in cached_client.asked)


def test_duolingo_rotates_the_session_pool_when_one_is_stale(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    frozen_file = tmp_path / "frozen.json"
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", frozen_file)
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    stale_tok, good_tok = _duo_jwt(111), _duo_jwt(222)
    _with_settings(monkeypatch, DUOLINGO_JWT=f"{stale_tok}\n{good_tok}")

    # the first session is stale (has an old synced contact but never matches anything new); the second
    # is a healthy account that matches jane. One client serves both, keyed by the bearer token.
    jane = email_accounts._duo_hash("jane@mail.test")
    synced = {good_tok: set(), stale_tok: set()}

    def answer(method, url, body, form, headers=None):
        tok = good_tok if good_tok in (headers or {}).get("Authorization", "") else stale_tok
        if method == "POST" and "/contacts" in url:
            synced[tok] |= {h for c in body.get("contacts", []) for h in c.get("hashed_identifiers", [])}
            return _response(200, {})
        if "/contacts/associations" in url:
            if tok == good_tok:                       # healthy account matches jane once she's synced
                return _response(200, {"associations": [_duo_assoc(123, "jdoe42", "John")] if jane in synced[tok] else []})
            return _response(200, {"associations": [_duo_assoc(999, "oldcontact")]})  # stale: only an old one, never new
        if "/users/" in url:
            return _response(200, {"id": int(url.split("/users/")[1].split("?")[0]), "totalXp": 10})
        return _response(404, "")

    class TokClient(FakeClient):
        async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
            self.asked.append({"method": method, "url": url, "json": json, "form": data, "headers": headers or {}})
            return answer(method, url, json, data, headers)

    client = TokClient(lambda *a: _response(404, ""))
    result = _run(_check("duolingo"), "jane@mail.test", client)
    assert result.status == REGISTERED and result.details["Username"] == "jdoe42"
    # the stale session missed jane, so it was frozen and will be skipped next time
    assert email_accounts._tok_id(stale_tok) in email_accounts._duo_frozen()
    assert email_accounts._tok_id(good_tok) not in email_accounts._duo_frozen()


def test_duolingo_clean_session_miss_is_not_findable(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen.json")
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    _with_settings(monkeypatch, DUOLINGO_JWT=_duo_jwt())
    client, _ = _duo_client(known={})                 # a clean account that matches nobody
    answer = _run(_check("duolingo"), "nobody@mail.test", client)
    assert answer.status == ERROR and "isn't findable" in answer.reason
    # remembered, so a repeat doesn't re-upload
    cached, _ = _duo_client(known={})
    assert _run(_check("duolingo"), "nobody@mail.test", cached).status == ERROR
    assert not any(a["method"] == "POST" for a in cached.asked)


def test_duolingo_avatar_url_is_made_loadable():
    render = ("https://d3gq3s1iyyx31w.cloudfront.net/static/render/bg/BackgroundColor-13/Body-4/"
              "SkinTone-7/Wrinkles-0")
    # a built-avatar render URL 400s bare: a size is appended so it loads
    assert email_accounts._duo_picture(render) == render + "/xlarge"
    # already sized -> left alone; protocol-relative photo -> https added; empty -> None
    assert email_accounts._duo_picture(render + "/large") == render + "/large"
    assert email_accounts._duo_picture("//simg-ssl.duolingo.com/a/b.png") == "https://simg-ssl.duolingo.com/a/b.png"
    assert email_accounts._duo_picture("") is None


def test_duolingo_auto_creates_an_account_when_the_pool_is_empty(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen.json")
    patch_accounts(monkeypatch, "DUOLINGO_AUTO", tmp_path / "auto.json")
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    # no session pasted, auto-create off -> skipped
    _with_settings(monkeypatch)
    assert _run(_check("duolingo"), "jane@mail.test", FakeClient(lambda *a: _response(200, {}))).status == email_accounts.SKIPPED

    # auto-create on -> it signs up, sets an example.com email, then matches
    _with_settings(monkeypatch, DUOLINGO_AUTOCREATE="true")
    jane = email_accounts._duo_hash("jane@mail.test")
    synced, made = set(), {}

    class ProvClient(FakeClient):
        async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
            self.asked.append({"method": method, "url": url, "json": json, "form": data, "headers": headers or {}})
            if method == "POST" and url.startswith(email_accounts.DUOLINGO_SIGNUP):
                made["signup"] = json
                return BrowserResponse(status_code=200, headers={"jwt": _duo_jwt(42), "content-type": "application/json"},
                                       content=b'{"id": 42}')
            if method == "PATCH" and "/users/42" in url:
                made["patch"] = json
                return _response(200, {"id": 42, "email": json.get("email")})
            if method == "POST" and "/contacts" in url:
                synced.update(h for c in json.get("contacts", []) for h in c.get("hashed_identifiers", []))
                return _response(200, {})
            if "/contacts/associations" in url:
                return _response(200, {"associations": [_duo_assoc(123, "jdoe42", "John")] if jane in synced else []})
            if "/users/" in url:
                return _response(200, {"id": 123, "totalXp": 9})
            return _response(404, "")

    client = ProvClient(lambda *a: _response(404, ""))
    answer = _run(_check("duolingo"), "jane@mail.test", client)
    assert answer.status == REGISTERED and answer.details["Username"] == "jdoe42"
    assert made["patch"]["email"].endswith("@example.com")       # nobody real is emailed
    assert made["signup"]["username"] and made["signup"]["age"]
    # the created session was saved so the next lookup reuses it
    assert email_accounts._duo_auto_tokens() == [_duo_jwt(42)]


def test_duolingo_a_used_session_without_matches_is_not_clean(monkeypatch, tmp_path):
    """An account the toolkit made earlier and has synced through, with no matches, may have stopped
    matching: its miss is never "not findable"; with auto-create a fresh account is made and asked."""
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen.json")
    patch_accounts(monkeypatch, "DUOLINGO_AUTO", tmp_path / "auto.json")
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    old, fresh = _duo_jwt(7), _duo_jwt(42)
    email_accounts._duo_auto_add(old)           # made before the used list was kept: counts as used
    _with_settings(monkeypatch, DUOLINGO_AUTOCREATE="true")
    jane = email_accounts._duo_hash("jane@mail.test")
    synced = {old: set(), fresh: set()}

    class Client(FakeClient):
        async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
            self.asked.append({"method": method, "url": url, "json": json, "form": data, "headers": headers or {}})
            tok = (headers or {}).get("Authorization", "").removeprefix("Bearer ")
            if method == "POST" and url.startswith(email_accounts.DUOLINGO_SIGNUP):
                return BrowserResponse(status_code=200, headers={"jwt": fresh, "content-type": "application/json"},
                                       content=b'{"id": 42}')
            if method == "PATCH":
                return _response(200, {"id": 42})
            if method == "POST" and "/contacts" in url:
                synced[tok].update(h for c in json.get("contacts", []) for h in c.get("hashed_identifiers", []))
                return _response(200, {})
            if "/contacts/associations" in url:     # the old account stopped matching: never anything
                hit = tok == fresh and jane in synced[tok]
                return _response(200, {"associations": [_duo_assoc(123, "jdoe42", "John")] if hit else []})
            if "/users/" in url:
                return _response(200, {"id": 123})
            return _response(404, "")

    answer = _run(_check("duolingo"), "jane@mail.test", Client(lambda *a: _response(404, "")))
    assert answer.status == REGISTERED and answer.details["Username"] == "jdoe42"
    assert email_accounts._duo_auto_tokens() == [old, fresh]
    assert email_accounts._tok_id(old) in email_accounts._duo_frozen()
    assert email_accounts._tok_id(fresh) in email_accounts._duo_used()
    # without auto-create the old account's miss is "stale", not a cached "not findable"
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen2.json")
    _with_settings(monkeypatch)
    email_accounts.DUOLINGO_AUTO.write_text(json.dumps([old]), encoding="utf-8")
    missed = _run(_check("duolingo"), "nobody@mail.test", Client(lambda *a: _response(404, "")))
    assert missed.status == ERROR and "stale" in missed.reason
    assert email_accounts._duo_cache_get(email_accounts._duo_hash("nobody@mail.test")) is None


def test_duolingo_reports_stale_pool_and_bad_tokens(monkeypatch, tmp_path):
    patch_accounts(monkeypatch, "DUOLINGO_CACHE", tmp_path / "duo.json")
    patch_accounts(monkeypatch, "DUOLINGO_USED", tmp_path / "used.json")
    patch_accounts(monkeypatch, "DUOLINGO_FROZEN", tmp_path / "frozen.json")
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    # a single expired session: it's frozen, and with none left the pool is reported stale
    _with_settings(monkeypatch, DUOLINGO_JWT=_duo_jwt())
    expired = _run(_check("duolingo"), "j@mail.test", FakeClient(lambda *a: _response(401, "")))
    assert expired.status == ERROR and "stale" in expired.reason
    # no usable token at all -> skipped (not a hard error)
    _with_settings(monkeypatch, DUOLINGO_JWT="not-a-jwt")
    assert _run(_check("duolingo"), "j@mail.test", FakeClient(lambda *a: _response(200, {}))).status == email_accounts.SKIPPED


def test_clerk_asks_for_its_client_first_and_one_rate_limit_pauses_every_clerk_site(monkeypatch):
    patch_accounts(monkeypatch, "_locked_until", {})
    clerk = [c for c in email_accounts.all_checks() if c.spec and c.spec.get("provider") == "clerk"]
    assert all(c.steps for c in clerk)            # its own client, so the handshake's cookies go with the question
    found = {"response": {"status": "needs_first_factor", "supported_first_factors": [{"strategy": "password"}]}}
    client = FakeClient(lambda *a: _response(200, found))
    assert _run(clerk[0], "test@gmail.com", client).status == REGISTERED
    assert [(a["method"], a["url"].split("?")[0].rsplit("/v1/", 1)[1]) for a in client.asked] == [
        ("GET", "client"), ("POST", "client/sign_ins")]

    limited = BrowserResponse(status_code=429, headers={"retry-after": "491", "content-type": "application/json"},
                              content=b'{"errors":[{"code":"too_many_requests"}]}')
    first = _run(clerk[0], "test@gmail.com", FakeClient(lambda *a: limited))
    assert first.status == ERROR and "Clerk is rate-limiting this connection" in first.reason and "8 min" in first.reason
    others = FakeClient(lambda *a: _response(200, found))
    later = _run(clerk[1], "test@gmail.com", others)
    assert later.status == ERROR and "rate-limiting" in later.reason and not others.asked     # nothing sent
    # a Firebase project's own limit doesn't stop the others
    firebase = [c for c in email_accounts.all_checks() if c.spec and c.spec.get("provider") == "firebase"]
    _run(firebase[0], "test@gmail.com", FakeClient(lambda *a: limited))
    assert _run(firebase[1], "test@gmail.com", FakeClient(lambda *a: _response(200, {"registered": True}))).status == REGISTERED


FLICKR_PERSON = {"person": {"nsid": "123@N00", "ispro": 1, "iconserver": "65535", "iconfarm": 66,
                            "username": {"_content": "jdoe"}, "realname": {"_content": "Jane Doe"},
                            "location": {"_content": ""}, "photos": {"count": {"_content": 42},
                                                                    "firstdate": {"_content": "1118361600"}},
                            "profileurl": {"_content": "https://www.flickr.com/people/jdoe/"}}}
FLICKR_PROFILE = {"profile": {"join_date": "1118361600", "hometown": "Lyon", "city": "Paris", "country": "France",
                              "profile_description": "<b>Photos</b> of\ncats", "instagram": "jdoe.pics"}}


def _flickr_client(found=True, stale_key=False):
    def answer(method, url, body, form):
        if "cognito-idp" in url:
            return _response(200, {"ChallengeName": "PASSWORD_VERIFIER"})
        if url.startswith(email_accounts.FLICKR_KEY_PAGE):
            return _response(200, 'root.YUI_config.flickr.api.site_key = "' + "ab" * 16 + '";')
        if stale_key and "api_key=" + "cd" * 16 in url:
            return _response(200, {"stat": "fail", "code": 100, "message": "Invalid API Key (Key has expired)"})
        if "findByEmail" in url:
            return _response(200, {"user": {"nsid": "123@N00", "username": {"_content": "jdoe"}}, "stat": "ok"}
                             if found else {"stat": "fail", "code": 1, "message": "User not found"})
        return _response(200, FLICKR_PERSON if "getInfo" in url else FLICKR_PROFILE)
    return FakeClient(answer)


def test_flickr_adds_the_profile_found_by_the_address(monkeypatch):
    patch_accounts(monkeypatch, "_flickr_key", {"key": "cd" * 16, "at": time.monotonic()})
    client = _flickr_client(stale_key=True)
    answer = _run(_check("flickr"), "Jane@Example.com", client)
    assert answer.status == REGISTERED and answer.url == "https://www.flickr.com/people/jdoe/"
    assert answer.details == {"Username": "jdoe", "Name": "Jane Doe", "Flickr ID": "123@N00",
                              "Picture": "https://farm66.staticflickr.com/65535/buddyicons/123@N00.jpg",
                              "Location": "Paris, France", "Hometown": "Lyon", "About": "Photos of cats",
                              "Joined": "2005-06-10", "Photos": "42", "First upload": "2005-06-10", "Pro": "yes",
                              "Instagram": "jdoe.pics"}
    # the expired key was read again from Flickr's page
    assert any(a["url"] == email_accounts.FLICKR_KEY_PAGE for a in client.asked)
    # an account hidden from search by address, or Flickr failing: still registered, without a profile
    assert _run(_check("flickr"), "jane@example.com", _flickr_client(found=False)).details == {}
    broken = FakeClient(lambda m, url, *a: _response(200, {"ChallengeName": "PASSWORD_VERIFIER"})
                        if "cognito-idp" in url else _response(503, "<html>down</html>"))
    assert _run(_check("flickr"), "jane@example.com", broken).status == REGISTERED


def test_gitlab_with_a_token_finds_the_account_by_its_public_email(monkeypatch):
    _with_settings(monkeypatch)
    assert _run(_check("gitlab"), "jane@example.com", FakeClient(lambda *a: _response(500, ""))).status == email_accounts.SKIPPED
    _with_settings(monkeypatch, GITLAB_TOKEN="glpat-abc")
    users = {7: {"id": 7, "username": "janed", "name": "Jane Doe", "public_email": "Jane@Example.com",
                 "avatar_url": "https://gitlab.com/uploads/-/system/user/avatar/7/avatar.png", "state": "active",
                 "bio": "", "location": "Kyiv", "linkedin": "janedoe", "created_at": "2016-03-01T10:00:00.000Z",
                 "web_url": "https://gitlab.com/janed", "followers": 0},
             8: {"id": 8, "username": "jane", "name": "jane@example.com fan", "public_email": "",
                 "avatar_url": "https://secure.gravatar.com/avatar/x?s=80&d=identicon"}}

    def answer(method, url, body, form):
        if "/users?" in url:
            return _response(200, [{"id": 8}, {"id": 7}] if "jane" in url else [])
        return _response(200, users[int(url.rsplit("/", 1)[1])])
    client = FakeClient(answer)
    found = _run(_check("gitlab"), "jane@example.com", client)
    assert client.asked[0]["headers"]["PRIVATE-TOKEN"] == "glpat-abc"
    assert found.status == REGISTERED and found.url == "https://gitlab.com/janed"
    assert found.details == {"Username": "janed", "Name": "Jane Doe", "Location": "Kyiv", "LinkedIn": "janedoe",
                             "Picture": "https://gitlab.com/uploads/-/system/user/avatar/7/avatar.png",
                             "Joined": "2016-03-01", "User ID": 7}
    # only a name matched: not this address
    users[7]["public_email"] = ""
    assert _run(_check("gitlab"), "jane@example.com", client).status == NOT_REGISTERED
    assert _run(_check("gitlab"), "nobody@example.com", client).status == NOT_REGISTERED
    refused = _run(_check("gitlab"), "jane@example.com", FakeClient(lambda *a: _response(401, {"message": "401"})))
    assert refused.status == ERROR and "read_user" in refused.reason


# --- Dropbox: the name with the operator's session ---------------------------------------------

DROPBOX_JAR = "W3sidWlkIjogNDIsICJucyI6IDcsICJyZW1lbWJlciI6IHRydWV9XQ=="      # [{"uid": 42, "ns": 7, "remember": true}]
DROPBOX_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:161.0) Gecko/20100101 Firefox/161.0"
DROPBOX_EXPORT = json.dumps([{"name": "t", "value": "CSRF9", "domain": ".dropbox.com"},
                             {"name": "jar", "value": DROPBOX_JAR, "domain": ".www.dropbox.com"},
                             {"name": "rl_auth", "value": "", "domain": ".dropbox.com"},
                             {"name": "__Secure-dbx_consent", "value": '{"consentType":1}', "domain": ".dropbox.com"}])


class FakeDropbox:
    """Dropbox's API for one session: a folder, its members, accounts by address."""

    def __init__(self, accounts=None, expired=False, files=(), shared=False):
        self.accounts = accounts or {}           # address -> (account id, name)
        self.expired, self.files, self.shared = expired, list(files), shared
        self.members: dict[str, str] = {}         # address -> account id
        self.asked: list[tuple[str, dict]] = []

    def __call__(self, session):                  # stands in for _dropbox_client(session)
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
        route = url.split("/2/", 1)[1]
        self.asked.append((route, json))
        assert headers["X-Dropbox-Uid"] == "42" and headers["X-CSRF-Token"] == "CSRF9"
        assert headers["User-Agent"] == DROPBOX_AGENT
        if self.expired:
            return _response(401, {"error": {".tag": "user_not_logged_in"}})
        shared = {"folder_id": "id:F1", "shared_folder_id": "77"}
        if route == "files/create_folder_v2":
            return _response(409, {"error_summary": "path/conflict/folder/"}) if self.shared else _response(200, {})
        if route == "files/list_folder":
            return _response(200, {"entries": [{"name": f} for f in self.files]})
        if route == "sharing/share_folder":
            if self.shared:
                return _response(409, {"error": {".tag": "bad_path", "bad_path": {".tag": "already_shared", **shared}}})
            self.shared = True
            return _response(200, {".tag": "complete", **shared})
        if route == "sharing/targets/validate":
            known = json["members"][0]["email"].lower() in self.accounts
            return _response(200, {"results": [{"result": {".tag": "allowed", "allowed": {
                ".tag": "no_warning" if known else "not_dropbox_user"}}}]})
        if route == "sharing/add_folder_member":
            address = json["members"][0]["member"]["email"].lower()
            assert json["quiet"] is True
            self.members[address] = self.accounts[address][0]
            return _response(200, "null")
        if route == "sharing/list_folder_members":
            return _response(200, {"invitees": [], "users": [
                {"access_type": {".tag": "viewer"}, "user": {"account_id": a, "email": e}} for e, a in self.members.items()]})
        if route == "sharing/remove_folder_member":
            member = json["member"]
            gone = (member.get("email") or "").lower() or next(e for e, a in self.members.items() if a == member.get("dropbox_id"))
            self.members.pop(gone, None)
            return _response(200, {".tag": "async_job_id", "async_job_id": "J1"})
        if route == "sharing/check_remove_member_job_status":
            return _response(200, {".tag": "complete"})
        if route == "users/get_account":
            for address, (account, name) in self.accounts.items():
                if account == json["account_id"]:
                    return _response(200, {"account_id": account, "email": address, "email_verified": True,
                                           "disabled": False, "name": {"display_name": name}})
            return _response(409, {"error_summary": "no_account/"})
        raise AssertionError(route)


@pytest.fixture
def dropbox(monkeypatch, tmp_path):
    def make(cookies=DROPBOX_EXPORT, **kwargs):
        server = FakeDropbox(**kwargs)
        settings = {"DROPBOX_COOKIES": cookies, "DROPBOX_USER_AGENT": DROPBOX_AGENT}
        patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
        patch_accounts(monkeypatch, "_dropbox_client", server)
        patch_accounts(monkeypatch, "DROPBOX_CACHE", tmp_path / f"dropbox-{id(server)}.json")
        patch_accounts(monkeypatch, "_dropbox_folder", {})
        return server
    return make


def _dropbox_lookup(email):
    return asyncio.run(email_accounts.dropbox_profile(email, None))


def test_dropbox_session_from_a_cookie_export_or_header(monkeypatch):
    settings = {"DROPBOX_COOKIES": DROPBOX_EXPORT, "DROPBOX_USER_AGENT": f'"{DROPBOX_AGENT}" '}
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
    session = email_accounts.dropbox_session()
    assert session["uid"] == "42" and session["headers"]["X-CSRF-Token"] == "CSRF9"
    assert session["headers"]["User-Agent"] == DROPBOX_AGENT and session["browser"].startswith("firefox")
    assert "rl_auth" not in session["headers"]["Cookie"]          # empty cookies dropped
    settings["DROPBOX_COOKIES"] = f"Cookie: t=CSRF9; jar={DROPBOX_JAR}; sid=S1"
    assert email_accounts.dropbox_session()["headers"]["Cookie"] == f"t=CSRF9; jar={DROPBOX_JAR}; sid=S1"
    settings["DROPBOX_USER_AGENT"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/143.0.0.0"
    assert email_accounts.dropbox_session()["browser"] == "chrome"
    settings["DROPBOX_USER_AGENT"] = ""                             # Dropbox would sign the session out
    with pytest.raises(email_accounts.CheckError, match="user agent"):
        email_accounts.dropbox_session()
    settings["DROPBOX_COOKIES"] = "sid=S1"
    assert email_accounts.dropbox_session() is None                 # no account id or CSRF token


def test_dropbox_names_the_account_and_takes_the_address_out_again(dropbox):
    server = dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")})
    details, _ = _dropbox_lookup("Jane@mail.test ")
    assert details["Name"] == "Jane Doe" and details["Dropbox ID"] == "dbid:AAJ"
    assert server.members == {}                                      # removed again
    routes = [r for r, _ in server.asked]
    assert routes.index("sharing/targets/validate") < routes.index("sharing/add_folder_member")
    # the next time: the kept account id, nothing shared again
    server.asked.clear()
    assert _dropbox_lookup("jane@mail.test")[0]["Name"] == "Jane Doe"
    assert [r for r, _ in server.asked] == ["users/get_account"]


def test_dropbox_never_shares_with_an_address_that_is_no_account(dropbox):
    server = dropbox(accounts={})
    assert _dropbox_lookup("nobody@mail.test") == ({}, None)
    assert "sharing/add_folder_member" not in [r for r, _ in server.asked]


def test_dropbox_removes_the_address_even_when_reading_the_members_fails(dropbox):
    server = dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")})
    answer = server.request

    async def broken(method, url, **kwargs):
        if url.endswith("list_folder_members") and server.members:
            raise email_accounts.RequestError("reset")
        return await answer(method, url, **kwargs)
    server.request = broken
    details, _ = _dropbox_lookup("jane@mail.test")
    assert "Name" not in details and server.members == {}


def test_dropbox_clears_out_leftovers_and_keeps_out_of_a_folder_with_files(dropbox):
    server = dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")}, shared=True)
    server.members = {"left@mail.test": "dbid:AAL"}                 # the app stopped mid-lookup
    assert _dropbox_lookup("jane@mail.test")[0]["Name"] == "Jane Doe"
    assert server.members == {}
    server = dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")}, files=["notes.txt"])
    details, _ = _dropbox_lookup("jane@mail.test")
    assert "has files in it" in details["Name not read"]
    assert "sharing/add_folder_member" not in [r for r, _ in server.asked]


def test_dropbox_says_when_the_session_expired_and_skips_self_tests(dropbox):
    dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")}, expired=True)
    assert "session has expired" in _dropbox_lookup("jane@mail.test")[0]["Name not read"]
    server = dropbox(accounts={"jane@mail.test": ("dbid:AAJ", "Jane Doe")})

    async def as_self_test():
        email_accounts.SELF_TESTING.set(True)
        return await email_accounts.dropbox_profile("jane@mail.test", None)
    assert asyncio.run(as_self_test()) == ({}, None) and server.asked == []


def test_dropbox_check_adds_the_name_to_registered(dropbox):
    dropbox(accounts={"jdoe@mail.test": ("dbid:AAJ", "Jane Doe")})
    registered = (200, {"exists": True, "exists_as_recovery_email": False, "has_passkey": False})
    answer = _run(_check("dropbox"), "jdoe@mail.test", _two_step("dropbox", registered))
    assert answer.status == REGISTERED and answer.details["Name"] == "Jane Doe"


def test_the_email_modules_doc_lists_every_check():
    """docs/email_modules.md is made from the checks: after adding or changing one, run
    python -m services.email_accounts docs"""
    made = email_accounts.docs()
    assert email_accounts.DOCS_FILE.read_text(encoding="utf-8") == made, \
        "docs/email_modules.md is out of step: run python -m services.email_accounts docs"
    for check in email_accounts.all_checks():
        assert f"`{check.id}`" in made
    assert all(c.returns for c in email_accounts.CODE_CHECKS)      # a code check says what it returns


def _solver_answer(status, body):
    from services.akamai_solver import SolverResponse
    raw = body if isinstance(body, str) else json.dumps(body)
    return SolverResponse(status_code=status, content=raw.encode("utf-8"), headers={})


# An Akamai-guarded site (no such site is in the list now: OneASICS turned enumeration protection on)
AKAMAI_EXAMPLE = {"id": "akamai_example", "name": "Example", "site": "example.test", "category": "shopping",
                  "method": "signin", "akamai": {"page_url": "https://id.example.test/"},
                  "request": {"method": "GET", "url": "https://id.example.test/api/users?email={email}"},
                  "registered": {"status": 200},
                  "not_registered": {"status": 404, "json": "reasons[0]", "equals": "user_not_found"}}


def test_an_akamai_site_is_asked_through_the_solver(monkeypatch):
    # the request goes through the session the solver warmed on the site's page, not the http client
    check = email_accounts.data_check(AKAMAI_EXAMPLE)
    calls = []

    async def fake_fetch(page_url, method, url, *, headers=None, json_body=None, form_body=None):
        calls.append((page_url, method, url))
        if "found" in url:
            return _solver_answer(200, {"id": 42, "email": "found@gmail.com"})
        return _solver_answer(404, {"reasons": ["user_not_found"], "details": None})

    monkeypatch.setattr(email_accounts.akamai_solver, "configured", lambda: True)
    monkeypatch.setattr(email_accounts.akamai_solver, "fetch", fake_fetch)
    assert _run(check, "found@gmail.com", FakeClient(lambda *a: None)).status == REGISTERED
    assert _run(check, "nobody@gmail.com", FakeClient(lambda *a: None)).status == NOT_REGISTERED
    # it warmed the session on the site's own page and sent the request there
    assert calls and calls[0][0] == "https://id.example.test/"
    assert calls[-1][2].startswith("https://id.example.test/api/users?email=")


def test_an_akamai_site_is_skipped_without_the_solver(monkeypatch):
    monkeypatch.setattr(email_accounts.akamai_solver, "configured", lambda: False)
    answer = _run(email_accounts.data_check(AKAMAI_EXAMPLE), "nobody@gmail.com", FakeClient(lambda *a: None))
    assert answer.status == SKIPPED and "solver" in (answer.reason or "")


def test_a_solver_failure_is_couldnt_tell_not_not_registered(monkeypatch):
    from services.akamai_solver import SolverError

    async def broken(*a, **k):
        raise SolverError("the Akamai solver (wred) couldn't start")

    monkeypatch.setattr(email_accounts.akamai_solver, "configured", lambda: True)
    monkeypatch.setattr(email_accounts.akamai_solver, "fetch", broken)
    answer = _run(email_accounts.data_check(AKAMAI_EXAMPLE), "nobody@gmail.com", FakeClient(lambda *a: None))
    assert answer.status == ERROR and "solver" in (answer.reason or "")


class _FakeCookies:
    def __init__(self, token):
        self._token = token

    def get(self, name, default=None):
        return self._token if name == "visitor_signup_gql_token" else default


class _FakeResp:
    def __init__(self, body):
        self.content = body.encode("utf-8")
        self.text = body
        self.status_code = 200


class _FakeSession:
    """Stands in for curl_cffi's AsyncSession: GET sets a visitor token, POST answers the query."""
    def __init__(self, availability, token="tok", page="<html>signup</html>"):
        self.cookies = _FakeCookies(token)
        self._availability = availability
        self._page = page

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **k):
        return _FakeResp(self._page)

    async def post(self, *a, **k):
        return _FakeResp(json.dumps({"data": {"email": {"availability": self._availability}}}))


def _upwork_direct(availability):
    def answer(method, url, body, form):
        if method == "GET":
            return _response(200, "<html>signup</html>")
        return _response(200, {"data": {"email": {"availability": availability}}})
    return FakeClient(answer, cookies={"visitor_signup_gql_token": "tok"})


def test_upwork_signup_availability(monkeypatch):
    cs = email_accounts.cloudflare_solver
    # asked directly first: the sign-up page's visitor token, then the query, with no solver at all
    monkeypatch.setattr(cs, "configured", lambda: False)
    client = _upwork_direct("NOT_AVAILABLE")
    assert _run(_check("upwork"), "test@gmail.com", client).status == REGISTERED
    assert client.asked[-1]["headers"]["Authorization"] == "bearer tok"
    assert _run(_check("upwork"), "nobody@gmail.com", _upwork_direct("AVAILABLE")).status == NOT_REGISTERED
    # a Cloudflare challenge without the solver set up is "couldn't tell", saying why
    challenged = FakeClient(lambda *a: _response(403, "<title>Just a moment...</title>"))
    blocked = _run(_check("upwork"), "nobody@gmail.com", challenged)
    assert blocked.status == ERROR and "Cloudflare solver" in (blocked.reason or "")

    # challenged with the solver set up: the cleared session asks instead
    monkeypatch.setattr(cs, "configured", lambda: True)

    class _Clear:
        user_agent, cookie, proxy = "UA", "cf_clearance=x", None

    async def clearance(page_url):
        return _Clear()

    monkeypatch.setattr(cs, "clearance", clearance)
    monkeypatch.setattr(cs, "drop", lambda page_url: None)

    patch_accounts(monkeypatch, "AsyncSession", lambda *a, **k: _FakeSession("NOT_AVAILABLE"))
    assert _run(_check("upwork"), "test@gmail.com", challenged).status == REGISTERED
    patch_accounts(monkeypatch, "AsyncSession", lambda *a, **k: _FakeSession("AVAILABLE"))
    assert _run(_check("upwork"), "nobody@gmail.com", challenged).status == NOT_REGISTERED
    # an unexpected availability is "couldn't tell", never "not registered"
    patch_accounts(monkeypatch, "AsyncSession", lambda *a, **k: _FakeSession("WHATEVER"))
    assert _run(_check("upwork"), "nobody@gmail.com", challenged).status == ERROR
    # no visitor token (challenge/clearance aged out) is an error, never "not registered"
    patch_accounts(monkeypatch, "AsyncSession", lambda *a, **k: _FakeSession("AVAILABLE", token=None))
    assert _run(_check("upwork"), "nobody@gmail.com", challenged).status == ERROR


def test_upwork_answer_mapping():
    assert email_accounts._upwork_answer("NOT_AVAILABLE").status == REGISTERED
    assert email_accounts._upwork_answer("AVAILABLE").status == NOT_REGISTERED


def test_a_token_cut_short_by_devtools_says_so_instead_of_crashing(monkeypatch):
    _with_settings(monkeypatch, TEAMS_TOKEN="eyJ0.abc…xyz.sig")
    answer = _run(_check("teams"), "j.doe@corp.test", FakeClient(lambda *a: _response(200, "[]")))
    assert answer.status == email_accounts.ERROR and "cut short" in answer.reason


def test_teams_personal_account_searches_teams_live_with_the_cookie_and_skype_token(monkeypatch):
    _with_settings(monkeypatch, TEAMS_TOKEN="Bearer%3DeyJ0.a.b%26Origin%3Dhttps%3A%2F%2Fteams.live.com",
                   TEAMS_SKYPE_TOKEN="sk1")
    found = {"j.doe@corp.test": {"status": "Success", "userProfiles": [
        {"tenantId": "72f9", "displayName": "John Doe", "tenantName": "Contoso", "type": "Federated",
         "userPrincipalName": "j.doe@corp.test"}]}}

    def answer(method, url, body, form):
        if "presence" in url:
            return _response(401, "")
        return _response(200, found if "searchUsers" in url and body["emails"] == ["j.doe@corp.test"]
                         else {"nobody@corp.test": {"status": "NotFound", "userProfiles": []}})
    client = FakeClient(answer)
    hit = _run(_check("teams"), "j.doe@corp.test", client)
    assert client.asked[0]["url"] == email_accounts.TEAMS_LIVE_SEARCH
    assert client.asked[0]["headers"]["Authorization"] == "Bearer eyJ0.a.b"
    assert client.asked[0]["headers"]["x-skypetoken"] == "sk1"
    assert hit.status == REGISTERED and hit.details["Name"] == "John Doe" and hit.details["Organisation"] == "Contoso"
    assert _run(_check("teams"), "nobody@corp.test", FakeClient(answer)).status == NOT_REGISTERED
    stale = FakeClient(lambda *a: _response(200, {"x@y.z": {"status": "BackendRequestFailed", "userProfiles": []}}))
    failed = _run(_check("teams"), "x@y.z", stale)
    assert failed.status == ERROR and "TEAMS_SKYPE_TOKEN" in failed.reason


def test_a_check_for_a_sites_own_domains_skips_other_addresses():
    def never(*a):
        raise AssertionError("asked a site that doesn't know this address")
    answer = asyncio.run(email_accounts._ask(_check("seznam"), "jdoe@gmail.com", FakeClient(never)))
    assert answer.status == SKIPPED and "seznam.cz" in answer.reason


def test_victorias_secret_gives_the_masked_phone_with_the_account():
    held = {"email": "TEST@GMAIL.COM", "accountsHeld": ["VS", "PN"], "phoneNumber": "(***) *** 0199"}
    answer = _run(_check("victoriassecret"), "test@gmail.com",
                  FakeClient(lambda *a: _response(200, held)))
    assert answer.status == REGISTERED and answer.details == {"Phone (masked)": "(***) *** 0199"}
    unknown = _run(_check("victoriassecret"), "nobody@gmail.com", FakeClient(lambda *a: _response(
        200, {"error": "error", "message": "Something went wrong"})))
    assert unknown.status == ERROR


def test_notion_is_asked_only_with_the_operators_session(monkeypatch):
    settings = {}
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
    silent = FakeClient(lambda *a: _response(200, {}))
    assert _run(_check("notion"), "test@gmail.com", silent).status == SKIPPED and not silent.asked
    settings["NOTION_TOKEN"] = "made-up-token"
    user = {"value": {"role": "none", "value": {"id": "00000000-0000-4000-8000-000000000001",
                                                "given_name": "Jane", "family_name": "Example",
                                                "profile_photo": "https://example.com/jane.png"}}}
    client = FakeClient(lambda *a: _response(200, user))
    answer = _run(_check("notion"), "test@gmail.com", client)
    assert answer.status == REGISTERED
    assert answer.details == {"Name": "Jane Example", "Picture": "https://example.com/jane.png",
                              "User ID": "00000000-0000-4000-8000-000000000001"}
    assert client.asked[0]["headers"]["Cookie"] == "token_v2=made-up-token"
    assert client.asked[0]["headers"]["notion-client-version"]
    assert _run(_check("notion"), "nobody@gmail.com",
                FakeClient(lambda *a: _response(200, {}))).status == NOT_REGISTERED
    # another answer, or a session turned down: couldn't tell, never "not registered"
    assert _run(_check("notion"), "nobody@gmail.com",
                FakeClient(lambda *a: _response(200, {"something": "new"}))).status == ERROR
    assert _run(_check("notion"), "nobody@gmail.com",
                FakeClient(lambda *a: _response(400, {"name": "UserValidationError"}))).status == ERROR
    assert _run(_check("notion"), "test@gmail.com", FakeClient(lambda *a: _response(401, {}))).status == ERROR


def test_trello_is_asked_only_with_the_operators_session(monkeypatch):
    settings = {}
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
    silent = FakeClient(lambda *a: _response(200, []))
    assert _run(_check("trello"), "test@gmail.com", silent).status == SKIPPED and not silent.asked
    settings["TRELLO_SESSION"] = "cloud.session.token=made-up-token;"
    member = {"id": "000000000000000000000001", "username": "janeexample", "fullName": "Jane Example",
              "avatarUrl": "https://example.com/jane", "memberType": "normal", "email": None,
              "dateLastActive": "2026-05-04T15:15:00.809Z"}
    client = FakeClient(lambda *a: _response(200, [member]))
    answer = _run(_check("trello"), "jane+x@gmail.com", client)
    assert answer.status == REGISTERED and answer.url == "https://trello.com/u/janeexample"
    assert answer.details == {"Name": "Jane Example", "Username": "janeexample",
                              "Picture": "https://example.com/jane/170.png",
                              "Last active": "2026-05-04", "User ID": "000000000000000000000001"}
    assert client.asked[0]["headers"]["Cookie"] == "cloud.session.token=made-up-token"
    assert "jane%2Bx%40gmail.com" in client.asked[0]["url"]
    ghost = [{"email": "nobody@gmail.com", "similarity": 0, "active": False, "memberType": "ghost"}]
    assert _run(_check("trello"), "nobody@gmail.com",
                FakeClient(lambda *a: _response(200, ghost))).status == NOT_REGISTERED
    # no entry, several, or a session turned down: couldn't tell, never "not registered"
    for status, body in ((200, []), (200, [member, member]), (200, {"message": "new"}), (401, {})):
        assert _run(_check("trello"), "nobody@gmail.com",
                    FakeClient(lambda *a, status=status, body=body: _response(status, body))).status == ERROR


def test_apple_is_fast_and_only_leaves_a_placeholder_for_the_phones(monkeypatch):
    from services import apple_iforgot
    from services.apple_phones_auto import PENDING

    settings = {}
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
    monkeypatch.setattr(apple_iforgot, "federate_exists", AsyncMock(return_value=False))

    def never(*a, **k):
        raise AssertionError("the slow iForgot flow must never run inside the check itself")
    monkeypatch.setattr(apple_iforgot, "lookup", never)
    silent = FakeClient(lambda *a: _response(200, {}))
    assert _run(_check("apple"), "nobody@gmail.com", silent).status == NOT_REGISTERED

    apple_iforgot.federate_exists = AsyncMock(return_value=True)
    answer = _run(_check("apple"), "jane@gmail.com", silent)
    assert answer.status == REGISTERED and not answer.details    # not configured: no placeholder

    settings["APPLE_PHONES"] = "true"
    monkeypatch.setattr(apple_iforgot, "configured", lambda: False)
    assert _run(_check("apple"), "jane@gmail.com", silent).details == {}
    monkeypatch.setattr(apple_iforgot, "configured", lambda: True)
    answer = _run(_check("apple"), "jane@gmail.com", silent)
    assert answer.status == REGISTERED and answer.details == {"Phone (masked)": PENDING}


def test_apples_phone_hint_is_fetched_once_the_search_is_saved(monkeypatch):
    from services import apple_iforgot, apple_phones_auto

    monkeypatch.setattr(apple_phones_auto, "get_setting", lambda key, default=None: "true" if key == "APPLE_PHONES" else default)
    saved = []
    monkeypatch.setattr(apple_phones_auto, "_service", lambda: type("S", (), {
        "save_retry": staticmethod(lambda *a, **k: saved.append((a, k)))})())

    pending_result = {"email": "jane@gmail.com", "accounts": [
        {"id": "apple", "name": "Apple", "site": "apple.com", "category": "tech",
         "method": "recovery_options", "status": "registered",
         "details": {"Phone (masked)": apple_phones_auto.PENDING}}]}

    case = "11111111-1111-4111-8111-111111111111"

    async def run():
        monkeypatch.setattr(apple_phones_auto, "_loop", asyncio.get_running_loop())
        # none of these start a fetch: a retry, the wrong service, already resolved, or off
        for kwargs in (dict(partial=True), dict(service_name="username"),
                       dict(result={"email": "jane@gmail.com", "accounts": []})):
            call = {"investigation_id": case, "result_id": "r1", "child_id": None,
                    "service_name": "email_accounts", "partial": False, "result": pending_result}
            call.update(kwargs)
            apple_phones_auto.after_save(**call)
        await asyncio.sleep(0)
        assert not apple_phones_auto._runs and not saved

        monkeypatch.setattr(apple_iforgot, "lookup", AsyncMock(
            return_value=apple_iforgot.AppleResult(registered=True, phones=["+1 (***) ***-**99"])))
        apple_phones_auto.after_save(case, "r1", None, "email_accounts", False, pending_result)
        [task] = list(apple_phones_auto._runs.values())
        await task

    asyncio.run(run())
    assert len(saved) == 1
    (args, kwargs) = saved[0]
    assert args[:3] == (UUID(case), "r1", "email_accounts")
    merged = args[5] if len(args) > 5 else kwargs.get("result")
    apple_entry = merged["accounts"][0]
    assert apple_entry["id"] == "apple"
    assert apple_entry["details"]["Phone (masked)"] == ["+1 (***) ***-**99"]


def test_the_page_can_ask_how_apples_phone_hint_is_going(monkeypatch):
    from services import apple_phones_auto

    record = {"result": {"accounts": [{"id": "apple", "details": {"Phone (masked)": apple_phones_auto.PENDING}}]}}
    monkeypatch.setattr(apple_phones_auto, "_service", lambda: type("S", (), {
        "get_result": staticmethod(lambda *a: record)})())
    assert apple_phones_auto.status("case", "r1") == {"running": False, "phones": None}
    monkeypatch.setitem(apple_phones_auto._runs, ("case", "r1"), None)
    assert apple_phones_auto.status("case", "r1")["running"]
    apple_phones_auto._runs.clear()
    record["result"]["accounts"][0]["details"]["Phone (masked)"] = ["+1 **99"]
    assert apple_phones_auto.status("case", "r1") == {"running": False, "phones": ["+1 **99"]}
    # the page knows the placeholder by its words
    page = Path("static/js/services/email_accounts.js")
    source = (Path(__file__).parent.parent / page).read_text(encoding="utf-8")
    assert f"APPLE_PENDING = '{apple_phones_auto.PENDING}'" in source


_IG_HOME = '<html><script>...,"LSD",[],{"token":"lsd-tok"},99],...,"csrf_token":"csrf-tok",...</script></html>'
_IG_CHALLENGE = {"data": {"caa_account_recovery_content": {"lox_pow_challenge": {
    "base": "1b", "modulus": "1f", "iterations": 8, "mac": "mac-xyz", "token": "tok-abc"}}}}


def _ig_client(search_body, *, home=_IG_HOME, home_status=200):
    """A fake of Instagram's homepage → timelock challenge → account-search flow."""
    def answer(method, url, body, form):
        if method == "GET":
            return _response(home_status, home)
        name = (form or {}).get("fb_api_req_friendly_name")
        if name == "ScriptedTimelockChallengeQuery":
            return _response(200, _IG_CHALLENGE)
        if name == "CAAIGAccountSearchViewQuery":
            return _response(200, search_body)
        return _response(400, {})
    return FakeClient(answer, cookies={"csrftoken": "csrf-tok"})


def test_instagram_not_registered_from_the_recovery_lookup():
    body = {"data": {"caa_ar_ig_account_search": {"search_type": "EMAIL", "contact_points": [], "profiles": [],
            "error_content": {"description_localized_text": "No account found. Check your username, email or "
                              "mobile number and try again."}}}}
    answer = _run(_check("instagram"), "nobody@gmail.com", _ig_client(body))
    assert answer.status == NOT_REGISTERED


def test_instagram_registered_surfaces_masked_recovery_options():
    body = {"data": {"caa_ar_ig_account_search": {"search_type": "EMAIL", "email_send_deferred": False,
            "recaptcha_required": True,
            "contact_points": [{"title": "Get link via email", "type": "EMAIL", "contact_point": "ja***@gmail.com"},
                               {"title": "Send code to +1 ******89", "type": "SMS", "contact_point": "+1 ******89"}],
            "profiles": [{"name": "someone", "platform": "INSTAGRAM",
                          "profile_pic_url": "https://scontent.cdninstagram.com/a.jpg"}]}}}
    answer = _run(_check("instagram"), "test@gmail.com", _ig_client(body))
    assert answer.status == REGISTERED
    assert answer.details["Recovery options"] == ["Get link via email", "Send code to +1 ******89"]
    assert answer.details["Phone (masked)"] == "+1 ******89"
    assert answer.details["Picture"] == "https://scontent.cdninstagram.com/a.jpg"


def test_instagram_says_it_cant_tell_when_the_page_is_blocked():
    answer = _run(_check("instagram"), "test@gmail.com", _ig_client({}, home_status=403))
    assert answer.status == ERROR


def test_instagram_rejects_an_unreasonable_proof_of_work():
    from services.instagram_accounts import _solve_timelock
    _solve_timelock("1b", "1f", 8)                       # a normal challenge solves
    with pytest.raises(email_accounts.CheckError):
        _solve_timelock("1b", "1f", 10_000_000)          # a changed answer can't make us hang
    with pytest.raises(email_accounts.CheckError):
        _solve_timelock("nothex", "1f", 8)


def _typing_client(teacher, student):
    """Fake Typing.com: teacher find on api.typing.com, student username step on www.typing.com."""
    def answer(method, url, body, form):
        if "api.typing.com/teachers" in url:
            return _response(*teacher)
        return _response(*student)
    return FakeClient(answer)


TYPING_TEACHER_404 = (422, {"message": "validations.username_does_not_exists",
                            "errors": {"username": ["validations.username_does_not_exists"]}})
TYPING_STUDENT_404 = (422, {"username": "shared.login.account_with_email_not_found", "username_sub": "x"})


def test_typingcom_finds_a_teacher():
    teacher = (200, {"data": {"teacher_id": 57654411, "login_type": "username", "username": "jo",
                              "created_at": "1441376426", "last_login": "1441376426"}})
    answer = _run(_check("typingcom"), "test@gmail.com", _typing_client(teacher, TYPING_STUDENT_404))
    assert answer.status == REGISTERED and answer.details["Username"] == "jo"


def test_typingcom_finds_a_student_by_the_username_step():
    student = (200, {"user_id": "161401922", "username": "5b50cae95dc33bf6197b2e6bcd6d6deb", "login_type": "google"})
    answer = _run(_check("typingcom"), "kid@gmail.com", _typing_client(TYPING_TEACHER_404, student))
    assert answer.status == REGISTERED
    assert answer.details["User ID"] == "161401922" and answer.details["Account type"] == "student"


def test_typingcom_not_registered_when_neither_knows_the_address():
    answer = _run(_check("typingcom"), "nobody@gmail.com", _typing_client(TYPING_TEACHER_404, TYPING_STUDENT_404))
    assert answer.status == NOT_REGISTERED


def test_adobe_keeps_an_uploaded_photo_and_drops_the_preset_avatars():
    base = "https://pps.services.adobe.com/api/profile/image/"
    preset = {"type": "federated", "status": {"code": "active"}, "images": {"230": base + "default/made-up/230"}}
    own = {"type": "individual", "status": {"code": "active"}, "images": {"230": base + "made-up/photo/230"}}

    def ask(accounts):
        said = json.dumps(accounts, separators=(",", ":"))
        return _run(_check("adobe"), "test@gmail.com", FakeClient(lambda *a: _response(200, said)))

    assert "Picture" not in ask([preset]).details
    assert ask([preset, own]).details["Picture"] == base + "made-up/photo/230"


def test_browser_checks_do_not_wait_for_a_slot(monkeypatch):
    finished = []

    def check(name, wait, browser):
        async def ask(email, http):
            await asyncio.sleep(wait)
            finished.append(name)
            return email_accounts.Answer(NOT_REGISTERED)
        return email_accounts.Check(name, name, f"{name}.example", "work", "signin", ask, direct=True,
                                    self_test=False, browser=browser)

    checks = [check("quick_one", 0.05, False), check("quick_two", 0.05, False), check("slow_browser", 0.01, True)]
    patch_accounts(monkeypatch, "MAX_PARALLEL", 1)
    patch_accounts(monkeypatch, "find_checks", lambda ids=None: checks)

    async def run():
        return [e async for e in email_accounts.search("test@gmail.com", ["x"])]

    asyncio.run(run())
    assert finished[0] == "slow_browser"
    # Apple itself is browser-free (fast); its slow phone step runs after the search is
    # saved (services/apple_phones_auto.py), not inside this check
    assert {c.id for c in email_accounts.all_checks() if c.browser} == {"nytimes", 
        "samsung", "snapchat_browser", "bbc", "caratlane", "amazon", "tripcom"}
