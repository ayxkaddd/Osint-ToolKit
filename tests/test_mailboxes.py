"""Email provider checks (services/mailbox_service.py): how each provider's answer is read,
that an answer that can't be read is never "not registered", the mail-server check, the
Gmail check with the GHunt session (only when allowed, never through a proxy), and how the
results are streamed, saved and offered as pivots. No network: canned answers only."""
import asyncio
import base64
import hashlib
import json
from typing import Any

import httpx
import pytest

from services import mailbox_service as m
from utils.browser_client import BrowserResponse
from utils.config import update_env


# ---------------------------------------------------------------------------
# A stand-in for BrowserClient: answers by URL, records what was asked
# ---------------------------------------------------------------------------

def resp(status=200, body: Any = "", content_type="application/json"):
    content = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body).encode()
    return BrowserResponse(status_code=status, headers=httpx.Headers({"content-type": content_type}), content=content)


class FakeHttp:
    def __init__(self, routes):
        self.routes = routes   # [(url substring, response or callable(method, url, kwargs))]
        self.calls = []

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for part, answer in self.routes:
            if part in url:
                return answer(method, url, kwargs) if callable(answer) else answer
        raise AssertionError(f"unexpected request {method} {url}")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


@pytest.fixture
def http(monkeypatch):
    """The fake serves the shared client and the sticky clients the checks open themselves."""
    fake = FakeHttp([])
    monkeypatch.setattr(m, "BrowserClient", lambda *a, **k: fake)
    monkeypatch.setattr(m, "BURST_GAP", 0)
    return fake


def run(coro):
    return asyncio.run(coro)


def statuses(results):
    return {r.email: r.status for r in results}


# ---------------------------------------------------------------------------
# Reading each provider's answer
# ---------------------------------------------------------------------------

def test_microsoft_found_missing_and_throttled(http):
    def answer(method, url, kwargs):
        email = kwargs["json"]["Username"]
        if email.endswith("outlook.com"):
            return resp(body={"IfExistsResult": 5, "ThrottleStatus": 0})
        if email.endswith("hotmail.com"):
            return resp(body={"IfExistsResult": 1, "ThrottleStatus": 0})
        if email.endswith("live.com"):
            return resp(body={"IfExistsResult": 1, "ThrottleStatus": 1})   # throttled: can't trust it
        return resp(body={"IfExistsResult": 4})
    http.routes = [("GetCredentialType", answer)]
    got = statuses(run(m.check_microsoft("bob", http)))
    assert {k: got[k] for k in ("bob@outlook.com", "bob@hotmail.com", "bob@live.com", "bob@msn.com")} == {
        "bob@outlook.com": "found", "bob@hotmail.com": "not_found", "bob@live.com": "error", "bob@msn.com": "error"}


def test_mailru_reads_exists_and_a_block_is_an_error(http):
    def answer(method, url, kwargs):
        email = kwargs["data"]["email"]
        if email.endswith("@mail.ru"):
            return resp(body={"body": {"exists": True}})
        if email.endswith("@bk.ru"):
            return resp(403, "<title>Just a moment...</title>", "text/html")
        return resp(body={"body": {"exists": False}})
    http.routes = [("user/exists", answer)]
    got = statuses(run(m.check_mailru("bob", http)))
    assert got["bob@mail.ru"] == "found" and got["bob@bk.ru"] == "error" and got["bob@inbox.ru"] == "not_found"


def test_rambler_free_name_comes_back_as_an_error_object(http):
    def answer(method, url, kwargs):
        realm = kwargs["json"]["params"][0]["realm"]
        if realm == "rambler.ru":
            return resp(body={"result": {"profile": {"status": "exist"}, "status": "OK"}})
        if realm == "lenta.ru":
            return resp(body={"result": {"error": {"errno": -2000, "strerror": "user not exist"}, "status": "ERROR"}})
        return resp(body={"result": {"error": {"strerror": "Rate limit exceed"}, "status": "ERROR"}})
    http.routes = [("jsonrpc", answer)]
    got = statuses(run(m.check_rambler("bob", http)))
    assert got["bob@rambler.ru"] == "found" and got["bob@lenta.ru"] == "not_found" and got["bob@ro.ru"] == "error"


OVERFLOWED = {"result": {"error": {"strerror": "Rate limit exceed, at least `LoginAvailCheck` is overflowed"},
                          "status": "ERROR"}}


def test_rambler_asks_again_once_after_its_rate_limit(http, monkeypatch):
    monkeypatch.setattr(m, "RAMBLER_RETRY_PAUSE", 0)
    asked = {}

    def answer(method, url, kwargs):
        realm = kwargs["json"]["params"][0]["realm"]
        asked[realm] = asked.get(realm, 0) + 1
        if realm == "rambler.ru" and asked[realm] == 1:
            return resp(body=OVERFLOWED)   # then an answer
        if realm == "lenta.ru":
            return resp(body=OVERFLOWED)   # every time
        return resp(body={"result": {"profile": {"status": "exist"}, "status": "OK"}})
    http.routes = [("jsonrpc", answer)]
    results = {r.email: r for r in run(m.check_rambler("bob", http))}
    assert results["bob@rambler.ru"].status == "found" and asked["rambler.ru"] == 2
    assert results["bob@lenta.ru"].status == "error" and "Rate limited" in results["bob@lenta.ru"].reason
    assert asked["lenta.ru"] == 2


SIGNUP_PAGE = ('<input type="hidden" name="crumb" value="c1"><input name="acrumb" value="a1">'
               '<input type="hidden" name="sessionIndex" value="QQ--">')


@pytest.mark.parametrize("error_id,expected", [
    ("IDENTIFIER_EXISTS", "found"),
    ("IDENTIFIER_NOT_AVAILABLE", "found"),
    (None, "not_found"),
    ("RESERVED_WORD_PRESENT", "skipped"),
])
def test_yahoo_reads_the_signup_validation(http, error_id, expected):
    validation = {"fields": {"userId": {"error": {"id": error_id}} if error_id else {}}}
    http.routes = [("validate", resp(body=validation)), ("account/create", resp(200, SIGNUP_PAGE, "text/html"))]
    [result] = run(m.check_yahoo("bobsmith", http))
    assert result.status == expected
    sent = http.calls[-1][2]["data"]
    assert (sent["crumb"], sent["acrumb"], sent["userId"], sent["yidDomain"]) == ("c1", "a1", "bobsmith", "yahoo.com")


def test_yahoo_without_tokens_is_an_error(http):
    http.routes = [("account/create", resp(200, "<html>new page</html>", "text/html"))]
    with pytest.raises(m.CheckError):
        run(m.check_yahoo("bobsmith", http))


@pytest.mark.parametrize("answer,expected", [
    ({"status": "success", "result": {"available": 0, "reason": "username_taken"}}, "found"),
    ({"status": "success", "result": {"available": 1, "reason": None}}, "not_found"),
])
def test_runbox(http, answer, expected):
    http.routes = [("username_available", resp(body=answer))]
    assert run(m.check_runbox("bob", http))[0].status == expected


def test_eclipso_word_filter_is_not_taken_for_an_account(http):
    # "admin" is refused because of the word, not because someone has it
    http.routes = [("checkAddressAvailability", resp(200, "<available>0</available>", "text/xml"))]
    results = run(m.check_eclipso("admin", http))
    assert {r.status for r in results} == {"skipped"}


def test_eclipso_taken_and_free(http):
    def answer(method, url, kwargs):
        return resp(200, "<available>0</available>" if "bob%40eclipso.eu" in url else "<available>1</available>")
    http.routes = [("checkAddressAvailability", answer)]
    got = statuses(run(m.check_eclipso("bob", http)))
    assert got["bob@eclipso.eu"] == "found" and got["bob@eclipso.de"] == "not_found"


@pytest.mark.parametrize("body,expected", [
    ('{"error": "unavailable_username"}', "found"),
    ('{"error": "invalid_code"}', "not_found"),
])
def test_duck(http, body, expected):
    http.routes = [("quack.duckduckgo.com", resp(400, body))]
    assert run(m.check_duck("bob", http))[0].status == expected
    assert http.calls[0][2]["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")


def test_emailn_asks_under_webmail(http):
    def answer(method, url, kwargs):
        return resp(200, "<available >0</available>" if "address=bob%40" in url else "<available >1</available>")
    http.routes = [("www.emailn.de/webmail/index.php?action=checkAddressAvailability", answer)]
    assert statuses(run(m.check_emailn("bob", http))) == {"bob@emailn.de": "found"}


def test_iua_reads_free_and_error(http):
    def answer(method, url, kwargs):
        email = kwargs["content"].decode().split("=", 1)[1]
        free, error = {"bob@i.ua": ("false", "false"), "bob@ua.fm": ("true", "false")}.get(email, ("false", "true"))
        return resp(200, f"Subsys_JsHttpRequest_Js.dataReady('1', '', {{ 'login': '{email}','free': {free},'error': {error} }})",
                    "text/plain")
    http.routes = [("passport.i.ua/js/free.js", answer)]
    assert statuses(run(m.check_iua("bob", http))) == {"bob@i.ua": "found", "bob@ua.fm": "not_found",
                                                       "bob@email.ua": "error"}


def test_iua_refusal_says_so(http):
    http.routes = [("passport.i.ua/js/free.js", resp(200, "{ 'login': 'bob@i.ua','free': false,'error': true }", "text/plain"))]
    results = run(m.check_iua("bob", http))
    assert {r.status for r in results} == {"error"} and all("refused" in r.reason for r in results)


def test_ukrnet_unreachable_says_why(http):
    def timeout(method, url, kwargs):
        raise m.RequestTimeout("Timeout")
    http.routes = [("accounts.ukr.net", timeout)]
    [result] = run(m._run_provider(m.PROVIDERS_BY_ID["ukrnet"], "bob", http))
    assert result.status == "error" and "doesn't answer from this network" in result.reason


def test_hushmail_reads_the_username_message(http):
    def form(message=None):
        validation = {"hush_tos": "<div>You must agree</div>"}
        if message:
            validation["hush_username"] = f'<span class="inline-validation-message"><div>{message}</div></span>'
        return resp(body={"formValidation": validation})

    def answer(method, url, kwargs):
        domain = kwargs["data"]["hush_domain"]
        assert kwargs["data"]["hush_pass1"] == kwargs["data"]["hush_pass2"]
        return {"hushmail.com": form("'bob' is not available"), "hush.com": form(),
                "therapyemail.com": form("Usernames may only contain letters")}.get(domain, resp(body={"ok": 1}))
    http.routes = [("secure.hushmail.com/signup/create", answer)]
    results = {r.email: r for r in run(m.check_hushmail("bob", http))}
    assert results["bob@hushmail.com"].status == "found" and results["bob@hush.com"].status == "not_found"
    assert results["bob@therapyemail.com"].status == "error" and "letters" in results["bob@therapyemail.com"].reason
    assert results["bob@counselingmail.com"].status == "error"


def test_hushmail_skips_short_names(http):
    results = run(m._run_provider(m.PROVIDERS_BY_ID["hushmail"], "ab", http))
    assert {r.status for r in results} == {"skipped"} and http.calls == []


@pytest.mark.parametrize("body,expected", [
    ({"available": False, "suggestions": ["bob1"]}, "found"),
    ({"available": True, "suggestions": []}, "not_found"),
    ({"error": "Too many requests"}, "error"),
])
def test_xmail(http, body, expected):
    http.routes = [("xmail.net/app/signup/checkusername", resp(200, body)), ("gravatar.com", resp(404, ""))]
    assert run(m._run_provider(m.PROVIDERS_BY_ID["xmail"], "bob", http))[0].status == expected


def test_microsoft_checks_regional_domains(http):
    http.routes = [("GetCredentialType", lambda method, url, kwargs: resp(
        body={"IfExistsResult": 5 if kwargs["json"]["Username"].endswith("hotmail.fr") else 1, "ThrottleStatus": 0}))]
    got = statuses(run(m.check_microsoft("bob", http)))
    assert got["bob@hotmail.fr"] == "found" and got["bob@live.co.uk"] == "not_found" and len(got) == len(m.MS_DOMAINS)


HTTP_PROVIDERS = [p for p in m.PROVIDERS if p.id not in ("gmail", "icloud")]


@pytest.mark.parametrize("provider", HTTP_PROVIDERS, ids=lambda p: p.id)
@pytest.mark.parametrize("answer", [
    resp(503, "<html>maintenance</html>", "text/html"),
    resp(200, "<title>Just a moment...</title><script src='/cdn-cgi/challenge-platform/'></script>", "text/html"),
    resp(200, "surprise", "text/plain"),
], ids=["server-error", "bot-check", "garbage"])
def test_an_unreadable_answer_is_never_not_registered(http, provider, answer):
    http.routes = [("", answer)]
    results = run(m._run_provider(provider, "bobsmith", http))
    assert results and all(r.status in ("error", "skipped") for r in results), [r.to_dict() for r in results]


def test_names_a_provider_does_not_allow_are_skipped(http):
    gmail = m.PROVIDERS_BY_ID["gmail"]
    [result] = run(m._run_provider(gmail, "bob_smith", http))   # no underscores at Gmail
    assert result.status == "skipped" and http.calls == []


def test_gravatar_proves_an_address_apple_hides(http):
    digest = hashlib.md5(b"bob@icloud.com").hexdigest()
    http.routes = [(digest, resp(body={"display_name": "Bob", "avatar_url": "https://gravatar.test/a.png"})),
                   ("gravatar.com", resp(404, ""))]
    results = run(m._run_provider(m.PROVIDERS_BY_ID["icloud"], "bob", http))
    icloud = next(r for r in results if r.email == "bob@icloud.com")
    assert icloud.status == "found" and icloud.details["name"] == "Bob" and "gravatar_only" not in icloud.details
    # me.com and mac.com have no Gravatar here: still "can't tell", never "not registered"
    assert {r.email: r.status for r in results if r is not icloud} == {"bob@me.com": "skipped", "bob@mac.com": "skipped"}


def test_gravatar_asks_the_image_server_first(http, monkeypatch):
    monkeypatch.setattr(m, "get_setting", lambda key: None)   # no API key
    digest = hashlib.md5(b"bob@icloud.com").hexdigest()
    http.routes = [(f"avatar/{digest}", resp(200, b"png", "image/png")),
                   (f"profiles/{digest}", resp(429, "")),       # the API's anonymous limit
                   ("gravatar.com/avatar/", resp(404, "", "text/html"))]
    results = {r.email: r for r in run(m._run_provider(m.PROVIDERS_BY_ID["icloud"], "bob", http))}
    # a picture proves the address even when the API says 429; the API is asked only for that one
    assert results["bob@icloud.com"].status == "found"
    assert results["bob@icloud.com"].details["picture"].endswith(digest)
    assert results["bob@me.com"].status == "skipped"
    assert [url for _, url, _ in http.calls if "api.gravatar.com" in url] == [
        f"https://api.gravatar.com/v3/profiles/{digest}"]


# ---------------------------------------------------------------------------
# Proton, Yandex, mail.de: checks that read around what the provider hides
# ---------------------------------------------------------------------------

def proton_answer(kind):
    if kind == "free":
        return resp(200, {"Code": 1000})
    suggestions = ["bob5986", "bob0342"] if kind == "taken" else []   # a decoy has none
    return resp(409, {"Code": 12106, "Error": "Username already used", "Details": {"Suggestions": suggestions}})


@pytest.mark.parametrize("answers,expected", [
    (["free"], "not_found"),
    (["taken"], "found"),
    (["decoy", "free"], "not_found"),
    (["decoy", "decoy", "taken"], "found"),
])
def test_proton_tells_a_decoy_from_a_taken_name(http, answers, expected):
    queue = list(answers)
    http.routes = [("users/available", lambda method, url, kwargs: proton_answer(queue.pop(0)))]
    [result] = run(m.check_proton("bob", http))
    assert result.status == expected and not queue
    assert "Name=bob%40proton.me" in http.calls[0][1] and http.calls[0][2]["headers"]["x-pm-appversion"]
    if expected == "found":
        assert "bob@pm.me" in result.aliases


def test_proton_only_decoys_is_an_error(http):
    http.routes = [("users/available", proton_answer("decoy"))]
    with pytest.raises(m.CheckError, match="hid the answer"):
        run(m.check_proton("bob", http))
    assert len(http.calls) == m.PROTON_TRIES


def test_proton_retired_app_version_is_an_error(http):
    http.routes = [("users/available", resp(422, {"Code": 5003, "Error": "This web page is out of date"}))]
    with pytest.raises(m.CheckError, match="needs updating"):
        run(m.check_proton("bob", http))


@pytest.mark.parametrize("status,body,expected", [
    (200, {"result": {"uid": 0, "login": "test", "displayName": "Иван Иванов"}}, "found"),
    (403, {"error": {"name": "ownerOtherwiseUserBindingError", "message": "owner must have music sid"}}, "found"),
    (401, {"error": {"name": "ownerOtherwiseUserBindingError",
                     "message": "User should be authenticated or ownerUid defined"}}, "not_found"),
    (403, {"error": {"name": "forbidden", "message": "Access denied"}}, "error"),
])
def test_yandex_reads_the_music_user_lookup(http, status, body, expected):
    http.routes = [("api.music.yandex.net/users/bob", resp(status, body)), ("gravatar.com", resp(404, ""))]
    [result] = run(m._run_provider(m.PROVIDERS_BY_ID["yandex"], "bob", http))
    assert result.status == expected
    if expected == "found":
        assert result.email == "bob@yandex.ru" and "bob@ya.ru" in result.aliases


def mailde(answers):
    """answers: address -> (available, display)"""
    def answer(method, url, kwargs):
        address = base64.b64decode(url.rsplit("/", 1)[1]).decode()
        available, display = answers.get(address, (True, ""))
        return resp(200, {"email": address, "available": "true" if available else False, "display": display})
    return [("signup.mail.de/de/availability/", answer), ("gravatar.com", resp(404, ""))]


TAKEN = "Diese E-Mail-Adresse ist leider bereits vergeben."
BLOCKED = "Die Verfügbarkeitsprüfung ist für Ihre IP vorübergehend gesperrt."


@pytest.mark.parametrize("answers,expected", [
    ({"bob@mail.de": (False, TAKEN)}, "found"),
    ({}, "not_found"),
    ({"bob@mail.de": (False, BLOCKED), "zzqxbobxqzz@mail.de": (False, BLOCKED)}, "error"),
    ({"zzqxbobxqzz@mail.de": (False, TAKEN), "bob@mail.de": (False, TAKEN)}, "skipped"),   # a word mail.de refuses
    ({"bob@mail.de": (False, "Etwas völlig Neues")}, "error"),
])
def test_mailde_reads_the_signup_check(http, answers, expected):
    http.routes = mailde(answers)
    [result] = run(m._run_provider(m.PROVIDERS_BY_ID["mailde"], "bob", http))
    assert result.status == expected, result.to_dict()
    if expected == "error" and answers.get("bob@mail.de", (0, ""))[1] == BLOCKED:
        assert "this IP" in result.reason


# ---------------------------------------------------------------------------
# Gmail: the GHunt session, only once allowed, always direct
# ---------------------------------------------------------------------------

@pytest.fixture
def ghunt_session(tmp_path, monkeypatch):
    # Put conftest's stand-in path back afterwards: without the setting the default would be
    # the operator's real session (~/.malfrats/ghunt/creds.m)
    from utils.config import get_setting
    previous = get_setting(m.GHUNT_CREDS_KEY)
    assert previous and ".malfrats" not in previous
    path = tmp_path / "creds.m"
    path.write_text(base64.b64encode(json.dumps({
        "cookies": {"SAPISID": "sapisid-value", "SID": "sid-value"},
        "osids": {}, "android": {"master_token": "never-read", "authorization_tokens": {}}}).encode()).decode(),
        encoding="utf-8")
    update_env({m.GHUNT_CREDS_KEY: str(path)})
    yield path
    update_env({m.GHUNT_CREDS_KEY: previous, m.GMAIL_PERMISSION_KEY: None})


def _google(monkeypatch, handler, seen):
    real = httpx.AsyncClient

    class Client(real):
        def __init__(self, **kwargs):
            seen.update(kwargs)
            super().__init__(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(m.httpx, "AsyncClient", Client)


def test_gmail_waits_for_permission_and_never_reads_the_session(ghunt_session, monkeypatch):
    update_env({m.GMAIL_PERMISSION_KEY: None})
    monkeypatch.setattr(m, "_google_cookies", lambda: pytest.fail("the session was read without permission"))
    result = run(m.google_account("bob.smith@gmail.com"))
    assert result.status == "skipped" and result.details == {"needs_permission": True}


def test_gmail_found_with_the_session(ghunt_session, monkeypatch):
    update_env({m.GMAIL_PERMISSION_KEY: "true"})
    update_env({"PROXY_ENABLED": "true"})   # even with proxies on, Google is asked directly
    seen, asked = {}, {}

    def handler(request):
        asked["url"], asked["headers"] = request.url, request.headers
        return httpx.Response(200, json={"people": {"x": {"personId": "123", "metadata": {"identityInfo": {
            "sourceIds": [{"container": "PROFILE", "id": "109876543210987654321"}]}}}}})
    _google(monkeypatch, handler, seen)
    try:
        result = run(m.google_account("bob.smith@gmail.com"))
    finally:
        update_env({"PROXY_ENABLED": "false"})
    assert result.status == "found" and result.details == {"gaia_id": "109876543210987654321"}
    assert asked["url"].host == "people-pa.clients6.google.com" and asked["url"].params["id"] == "bob.smith@gmail.com"
    auth = asked["headers"]["authorization"]
    ts, digest = auth.removeprefix("SAPISIDHASH ").split("_")
    assert digest == hashlib.sha1(f"{ts} sapisid-value https://photos.google.com".encode()).hexdigest()
    assert "SAPISID=sapisid-value" in asked["headers"]["cookie"]
    assert seen["trust_env"] is False and not {"proxy", "proxies", "mounts", "transport"} & (seen.keys() - {"transport"})


@pytest.mark.parametrize("answer,status", [
    (httpx.Response(200, json={}), "not_found"),
    # known only from the operator's own contacts: not a Google account
    (httpx.Response(200, json={"people": {"x": {"metadata": {"identityInfo": {"sourceIds": [{"container": "CONTACT"}]}}}}}),
     "not_found"),
])
def test_gmail_not_found(ghunt_session, monkeypatch, answer, status):
    update_env({m.GMAIL_PERMISSION_KEY: "true"})
    _google(monkeypatch, lambda request: answer, {})
    assert run(m.google_account("bob.smith@gmail.com")).status == status


def test_gmail_expired_session_and_no_session(ghunt_session, monkeypatch):
    update_env({m.GMAIL_PERMISSION_KEY: "true"})
    _google(monkeypatch, lambda request: httpx.Response(401), {})
    with pytest.raises(m.CheckError, match="ghunt login"):
        run(m.google_account("bob.smith@gmail.com"))
    ghunt_session.unlink()
    result = run(m.google_account("bob.smith@gmail.com"))
    assert result.status == "skipped" and "ghunt login" in result.reason


# ---------------------------------------------------------------------------
# Streamed with the username search, saved, and offered as pivots
# ---------------------------------------------------------------------------

def test_stream_search_checks_mailboxes_only_when_asked(monkeypatch):
    from services import username_service as us

    async def fake_checks(username, provider_ids=None):
        yield m.MailboxResult("Microsoft", f"{username}@outlook.com", m.FOUND)
        yield m.MailboxResult("Yahoo", f"{username}@yahoo.com", m.NOT_FOUND)
    monkeypatch.setattr(us, "run_mailbox_checks", fake_checks)
    service = us.StreamingUsernameSearchService(timeout_seconds=2, connect_timeout_seconds=1, stream_delay=0)
    service.get_metadata = lambda: {"sites": []}

    async def kinds(**kw):
        return [e async for e in service.stream_search("someuser", **kw)]
    events = run(kinds(check_mailboxes=True))
    mailbox = [e.data for e in events if e.event_type == us.EventType.MAILBOX_RESULT]
    assert {d["email"]: d["status"] for d in mailbox} == {"someuser@outlook.com": "found", "someuser@yahoo.com": "not_found"}
    assert events[-1].data["mailboxes_found"] == 1
    completed = [e for e in events if e.event_type == us.EventType.MAILBOX_COMPLETED]
    assert [e.data for e in completed] == [{"found": 1}]
    plain = run(kinds())
    assert not [e for e in plain if e.event_type in (us.EventType.MAILBOX_RESULT, us.EventType.MAILBOX_STARTED)]
    assert "mailboxes_found" not in plain[-1].data


def test_providers_that_could_not_tell_are_asked_again_without_the_sites(monkeypatch):
    from services import username_service as us
    asked = []

    async def fake_checks(username, provider_ids=None):
        asked.append(provider_ids)
        yield m.MailboxResult("Rambler", f"{username}@rambler.ru", m.FOUND)
    monkeypatch.setattr(us, "run_mailbox_checks", fake_checks)
    checked_sites = []

    async def fake_site(client, site, name, *args):
        checked_sites.append(site["name"])
    service = us.StreamingUsernameSearchService(timeout_seconds=2, connect_timeout_seconds=1, stream_delay=0)
    service.get_metadata = lambda: {"sites": [{"name": "GitHub", "cat": "coding"}]}
    monkeypatch.setattr(service, "_process_site", fake_site)

    # names as the results show them, or ids; one the toolkit doesn't know is left out
    events = run(_collect(service.stream_search("someuser", mailbox_providers=["Rambler", "ukrnet", "Nope"])))
    assert asked == [["rambler", "ukrnet"]] and checked_sites == []
    started = next(e for e in events if e.event_type == us.EventType.MAILBOX_STARTED)
    assert started.data["providers"] == ["Rambler", "Ukr.net"]
    assert [e.data["email"] for e in events if e.event_type == us.EventType.MAILBOX_RESULT] == ["someuser@rambler.ru"]
    assert next(e for e in events if e.event_type == us.EventType.SEARCH_STARTED).data["total_sites"] == 0


def test_find_providers_by_id_or_name():
    assert [p.id for p in m.find_providers(["Mail.ru", "yahoo", "I.UA", "unknown"])] == ["yahoo", "mailru", "iua"]
    assert m.find_providers([]) == []


async def _collect(stream):
    return [e async for e in stream]


def test_saved_result_keeps_found_addresses_as_entities_only():
    from services.entities import extract_entities
    from utils.stream_reducers import reduce_username_search
    events = [
        {"event_type": "search_started", "data": {"username": "bob", "total_sites": 0}},
        {"event_type": "mailbox_result", "data": {"provider": "Microsoft", "email": "bob@outlook.com", "status": "found"}},
        {"event_type": "mailbox_result", "data": {"provider": "Microsoft", "email": "bob@hotmail.com", "status": "not_found"}},
        {"event_type": "mailbox_result", "data": {"provider": "Yandex", "email": "bob@yandex.ru", "status": "error",
                                                   "reason": "Rate limited (HTTP 429) - try again later"}},
        {"event_type": "search_completed", "data": {"username": "bob", "total_checked": 0}},
    ]
    saved = reduce_username_search(events)
    assert saved["mailboxes"] == [{"provider": "Microsoft", "email": "bob@outlook.com", "status": "found"}]
    assert saved["mailbox_checks"]["not_found"] == [{"provider": "Microsoft", "domain": "hotmail.com"}]
    assert saved["mailbox_checks"]["error"][0]["domain"] == "yandex.ru"
    emails = {e.value for e, _ in extract_entities(saved, "username") if e.type == "email"}
    assert emails == {"bob@outlook.com"}   # an address that doesn't exist is no lead


def test_google_permission_endpoints(client):
    assert ".malfrats" not in str(m.ghunt_creds_path())   # never the real session in tests
    assert client.get("/api/username/mailboxes/status").json()["gmail_permission"] is False
    assert client.post("/api/username/mailboxes/google-permission", json={"allow": True}).json() == {"gmail_permission": True}
    status = client.get("/api/username/mailboxes/status").json()
    assert status["gmail_permission"] is True and status["ghunt_session"] is False
    assert {"gmail", "microsoft", "mailru"} <= {p["id"] for p in status["providers"]}
    client.post("/api/username/mailboxes/google-permission", json={"allow": False})
    assert client.get("/api/username/mailboxes/status").json()["gmail_permission"] is False
    assert client.get("/api/username/mailboxes/check?username=bob&provider=nope").status_code == 404
