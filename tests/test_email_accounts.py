"""Email accounts: the sites an email address is registered on. No network: each check gets
the answers its site gave when it was added (December 2026), from a fake client."""
import asyncio
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from services import email_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, Health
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
}

GRAVATAR = {"display_name": "Steve", "profile_url": "https://gravatar.com/steve88", "location": "Berlin",
            "avatar_url": "https://0.gravatar.com/avatar/b642", "job_title": "",
            "verified_accounts": [{"service_label": "GitHub", "url": "https://github.com/steve88", "is_hidden": False},
                                  {"service_label": "X", "url": "https://x.com/hidden", "is_hidden": True}]}


def _response(status: int, body) -> BrowserResponse:
    content = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    kind = "text/plain" if isinstance(body, str) else "application/json"
    return BrowserResponse(status_code=status, headers={"content-type": kind}, content=content)


class FakeClient:
    """Answers by a function of (method, url, json, form); keeps what was asked."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
        self.asked.append({"method": method, "url": url, "json": json, "form": data, "headers": headers or {}})
        return self.answer(method, url, json, data)

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)


def _check(check_id):
    [check] = email_accounts.find_checks([check_id])
    return check


def _run(check, email, client):
    return asyncio.run(email_accounts._ask(check, email, client))


def test_the_check_list_is_quiet_and_complete():
    checks = email_accounts.all_checks()
    ids = [c.id for c in checks]
    assert len(ids) == len(set(ids)) >= 15
    assert set(ANSWERS) | {"gravatar", "microsoft", "google"} == set(ids)   # every data check has a test here
    raw = email_accounts.CHECKS_FILE.read_text(encoding="utf-8")
    assert "reset" not in raw.split("checks:", 1)[1].lower() and "recover" not in raw.split("checks:", 1)[1].lower()
    for check in checks:
        assert check.method in ("signup", "signin") and check.site and check.name
        assert check.known or not check.self_test
        assert all(k.split("@")[0] in ("test", "example") for k in check.known)   # never a real person's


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
    assert _run(_check("adobe"), "jdoe@mail.test", client).details == {"Account type": "individual"}
    assert client.asked[0]["headers"] == {"X-IMS-ClientId": "adobedotcom2"}


def test_gravatar_gives_the_profile_and_the_accounts_it_verified(monkeypatch):
    monkeypatch.setattr(email_accounts, "get_setting", lambda key, default=None: None)
    answer = _run(_check("gravatar"), "Test@Test.com", FakeClient(lambda *a: _response(200, GRAVATAR)))
    assert answer.status == REGISTERED and answer.url == "https://gravatar.com/steve88"
    assert answer.details == {"Name": "Steve", "Username": "steve88", "Location": "Berlin",
                              "Picture": "https://0.gravatar.com/avatar/b642",
                              "Verified accounts": [{"service": "GitHub", "url": "https://github.com/steve88"}]}
    client = FakeClient(lambda *a: _response(404, {"error": "Profile not found"}))
    assert _run(_check("gravatar"), "nobody@gmail.com", client).status == NOT_REGISTERED
    # the address's SHA-256, lower-cased
    assert client.asked[0]["url"].endswith("/v3/profiles/" + hashlib.sha256(b"nobody@gmail.com").hexdigest())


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
    monkeypatch.setattr(email_accounts, "all_checks", lambda: checks)
    health = Health(tmp_path / "health.json")
    health.entries = {"d": {"status": email_accounts.SAYS_YES, "detail": "A made-up address came back as registered",
                            "at": 9e9}}
    monkeypatch.setattr(email_accounts, "health", health)


async def _events(email, ids=None):
    return [e async for e in email_accounts.search(email, ids)]


def test_a_search_streams_each_answer_and_leaves_out_a_check_that_says_yes(monkeypatch, tmp_path):
    _fake_checks(monkeypatch, tmp_path)
    events = asyncio.run(_events("jdoe@mail.test"))
    assert events[0]["event_type"] == "started" and events[0]["data"]["checks"] == ["a", "b", "c"]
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
