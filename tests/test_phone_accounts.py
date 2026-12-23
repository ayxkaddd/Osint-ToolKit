"""Phone accounts: the sites a phone number is registered on. No network: each check gets the
answers its site gave when it was added (December 2026), from a fake client."""
import asyncio
import json
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import phonenumbers

from services import email_accounts, phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, SAYS_YES, SKIPPED, Answer, Check, Health
from services.investigations.cards import build_cards
from tests.test_email_accounts import MS_PAGE, FakeClient, _response
from utils.stream_reducers import reduce_phone_accounts


def _check(check_id):
    [check] = phone_accounts.find_checks([check_id])
    return check


def _run(check, number, client):
    return asyncio.run(phone_accounts._ask(check, number, client))


def test_only_okru_and_lidl_get_the_dedicated_proxy(monkeypatch):
    configurations = []

    class Session(FakeClient):
        def __init__(self, **kwargs):
            self.options = kwargs
            configurations.append(kwargs)
            super().__init__(lambda *a: None)

    async def run(identifier, http):
        return Answer(REGISTERED, details={"fixed_proxy": bool(http.options.get("proxy"))})

    monkeypatch.setattr(email_accounts, "BrowserClient", Session)
    monkeypatch.setattr(email_accounts, "get_setting", lambda key: "http://fixed:8080"
                        if key == "PHONE_LOOKUP_PROXY" else None)
    outer = Session()
    for check_id in ("okru", "lidl", "facebook"):
        check = replace(_check(check_id), run=run)
        result = _run(check, "+13125550142", outer)
        assert result.status == REGISTERED
        assert result.details["fixed_proxy"] is (check_id in ("okru", "lidl"))
        if check_id in ("okru", "lidl"):
            assert configurations[-1]["proxy"] == "http://fixed:8080"


def test_a_number_needs_its_country_code():
    assert phone_accounts.valid_phone("+380 50 123 4567") == "+380501234567"
    assert phone_accounts.valid_phone("00 44 20 7946 0000") == "+442079460000"
    assert phone_accounts.valid_phone("+1 (202) 555-0123") == "+12025550123"
    # no country code: the region is never guessed
    for value in ("0501234567", "2025550123", "+12", "+1 202 555 0123 4567 8901", "jdoe@mail.test", ""):
        assert phone_accounts.valid_phone(value) is None


def test_a_check_can_take_the_number_in_each_shape():
    ua = phone_accounts.number_values("+380501234567")
    assert {k: ua[k] for k in ("e164", "digits", "cc", "nsn", "national", "intl", "region")} == {
        "e164": "+380501234567", "digits": "380501234567", "cc": "380", "nsn": "501234567",
        "national": "0501234567", "intl": "+380 50 123 4567", "region": "UA"}
    us = phone_accounts.number_values("+12025550123")
    assert (us["cc"], us["nsn"], us["national"], us["region"]) == ("1", "2025550123", "2025550123", "US")
    de = phone_accounts.number_values("+4915112345678")
    assert (de["national"], de["region"]) == ("015112345678", "DE")
    gb = phone_accounts.number_values("+447911123456")
    assert (gb["national"], gb["nsn"]) == ("07911123456", "7911123456")
    assert len(ua["sha256"]) == 64 and ua["ms"].isdigit()


def test_a_made_up_number_is_in_the_range_kept_for_fiction():
    for _ in range(20):
        number = phone_accounts.made_up_number()
        assert phone_accounts.valid_phone(number) == number
        assert number.startswith("+1") and number[5:10] == "55501"


def test_the_check_list_is_quiet():
    checks = phone_accounts.all_checks()
    assert {c.id for c in checks} >= {"zoho", "microsoft"}
    # nothing that sends a code, calls, resets or recovers
    loud = ("otp", "send", "sms", "verif", "code", "reset", "recover", "forgot", "passwordless", "signup/submit")
    for check in checks:
        if check.spec:
            steps = [check.spec["request"]["url"], *[t["url"] for t in (check.spec.get("tokens") or {}).values()]]
            # what is asked (the path and query), not who (TrayVerify's host has "verif" in it)
            asked = [urlsplit(u).path + "?" + urlsplit(u).query for u in steps]
            assert not [u for u in asked if any(word in u.lower() for word in loud)], check.id
        # a known number is only a fictional one (US 555-01xx) or a public business line
        assert all(n.startswith("+1") and n[5:8] == "555" for n in check.known), check.id


def _zoho(answer):
    def route(method, url, body, form):
        if method == "POST":
            return _response(200, answer)
        return _response(200, "<html></html>")
    return FakeClient(route, cookies={"iamcsr": "CSRF1"})


def test_zoho_asks_its_sign_in_lookup_with_the_number():
    found = {"lookup": {"identifier": "4300001", "show_setpassword": False, "loginid": "380-501234567",
                        "modes": {"allowed_modes": ["password"]}}, "status_code": 201, "code": "U200",
             "resource_name": "lookup", "message": "User exists"}
    client = _zoho(found)
    answer = _run(_check("zoho"), "+380501234567", client)
    asked = client.asked[-1]
    assert asked["url"] == "https://accounts.zoho.com/signin/v2/lookup/380-501234567"
    assert asked["headers"]["X-ZCSRF-TOKEN"] == "iamcsrcoo=CSRF1" and asked["form"]["mode"] == "primary"
    assert answer.status == REGISTERED and answer.details == {"User ID": "4300001", "Signs in with": ["password"]}

    elsewhere = {"status_code": 400, "errors": [{"code": "U400", "message": "User exists in another DC"}],
                 "data": {"redirect_uri": "https://accounts.zoho.eu"}}
    other = _run(_check("zoho"), "+4915112345678", _zoho(elsewhere))
    assert other.status == REGISTERED and other.details["Data centre"] == "https://accounts.zoho.eu"

    nobody = {"status_code": 400, "resource_name": "lookup", "message": "User does not exists",
              "errors": [{"code": "U401", "message": "User does not exists"}]}
    assert _run(_check("zoho"), "+13125550142", _zoho(nobody)).status == NOT_REGISTERED
    invalid = {"status_code": 404, "message": "Invalid Mobile Number", "errors": [{"code": "IN113"}]}
    said = _run(_check("zoho"), "+447700900123", _zoho(invalid))
    assert said.status == ERROR and "Invalid Mobile Number" in said.reason


def test_a_check_for_some_countries_skips_the_others_without_asking():
    spec = {"id": "ua_only", "name": "UA site", "site": "ua.test", "countries": ["ua"],
            "request": {"method": "POST", "url": "https://ua.test/check", "json": {"phone": "{national}"}},
            "registered": {"json": "exists", "equals": True}, "not_registered": {"json": "exists", "equals": False}}
    check = phone_accounts.phone_check(spec)
    client = FakeClient(lambda *a: _response(200, {"exists": True}))
    skipped = _run(check, "+12025550123", client)
    assert skipped.status == SKIPPED and "UA" in skipped.reason and not client.asked
    assert _run(check, "+380501234567", client).status == REGISTERED
    assert client.asked[0]["json"] == {"phone": "0501234567"}


def _microsoft(answer):
    def route(method, url, body, form):
        if method == "POST":
            route.body = body
            return _response(200, answer)
        return _response(200, MS_PAGE)
    return FakeClient(route), route


def test_microsoft_asks_silently_with_the_number():
    found = {"Username": "+380501234567", "Display": "j*****@outlook.com", "IfExistsResult": 0,
             "Credentials": {"HasPassword": True, "HasGoogleFed": True}}
    client, route = _microsoft(found)
    answer = _run(_check("microsoft"), "+380501234567", client)
    body = route.body
    assert body["username"] == "+380501234567" and body["checkPhones"] is True
    # no code, no Authenticator push, no passkey prompt
    assert body["otclogindisallowed"] is True and body["isRemoteNGCSupported"] is False
    assert body["isFidoSupported"] is False and body["forceotclogin"] is False
    assert len([a for a in client.asked if a["method"] == "POST"]) == 1        # only the silent answer
    assert answer.status == REGISTERED
    assert answer.details == {"Email": "j*****@outlook.com", "Signs in with": ["password", "Google"]}

    echoed = {"Display": "+380501234567", "IfExistsResult": 0, "Credentials": {"HasPassword": False,
                                                                              "IsPasswordDisabled": True}}
    assert _run(_check("microsoft"), "+380501234567", _microsoft(echoed)[0]).details == {"Passwordless": True}
    nobody = {"Display": "+13125550142", "IfExistsResult": 1}
    assert _run(_check("microsoft"), "+13125550142", _microsoft(nobody)[0]).status == NOT_REGISTERED
    for odd in ({"ErrorHR": "8004113F"}, {"IfExistsResult": 0, "ThrottleStatus": 1}, {"IfExistsResult": 4}):
        assert _run(_check("microsoft"), "+447700900123", _microsoft(odd)[0]).status == ERROR


def test_a_clerk_site_is_asked_for_the_number_and_names_the_masked_address():
    def route(method, url, body, form):
        if method == "POST":
            return _response(200, {"response": {"status": "needs_first_factor", "supported_first_factors": [
                {"strategy": "phone_code", "safe_identifier": "+380501234567"},
                {"strategy": "email_code", "safe_identifier": "j***@g****.com"}]}})
        return _response(200, {"response": {}})
    client = FakeClient(route)
    answer = _run(_check("evolve"), "+380501234567", client)
    [post] = [a for a in client.asked if a["method"] == "POST"]
    assert post["url"].startswith("https://clerk.evolve.com/v1/client/sign_ins") and post["form"] == {
        "identifier": "+380501234567"}
    # the client first (Clerk's per-IP budget), and nothing that prepares a code
    assert "/v1/client?" in client.asked[0]["url"] and not any("prepare" in a["url"] for a in client.asked)
    assert answer.status == REGISTERED
    assert answer.details == {"Email (masked)": "j***@g****.com", "Signs in with": ["phone code", "email code"]}
    nobody = FakeClient(lambda m, *a: _response(422, {"errors": [{"code": "form_identifier_not_found"}]})
                        if m == "POST" else _response(200, {}))
    assert _run(_check("evolve"), "+13125550142", nobody).status == NOT_REGISTERED
    invalid = FakeClient(lambda m, *a: _response(422, {"errors": [{"code": "form_param_format_invalid"}]})
                         if m == "POST" else _response(200, {}))
    assert _run(_check("evolve"), "+15555555555", invalid).status == ERROR


def test_teams_searches_people_by_number_with_a_personal_session(monkeypatch):
    settings = {"TEAMS_TOKEN": "Bearer T1", "TEAMS_SKYPE_TOKEN": "S1"}
    monkeypatch.setattr(phone_accounts.email_accounts, "get_setting", lambda key: settings.get(key))
    found = {"+380501234567": {"status": "Success", "userProfiles": [
        {"displayName": "Jane Doe", "email": "jane@outlook.test", "type": "Federated", "objectId": "oid-1"}]}}
    client = FakeClient(lambda *a: _response(200, found))
    answer = _run(_check("teams"), "+380501234567", client)
    [asked] = client.asked
    assert asked["json"] == {"emails": [], "phones": ["+380501234567"]}
    assert asked["headers"]["x-skypetoken"] == "S1" and asked["headers"]["Authorization"] == "Bearer T1"
    assert answer.status == REGISTERED and answer.details == {
        "Name": "Jane Doe", "Email": "jane@outlook.test", "Account": "Federated", "Object ID": "oid-1"}
    nobody = FakeClient(lambda *a: _response(200, {"+13125550142": {"status": "NotFound", "userProfiles": []}}))
    assert _run(_check("teams"), "+13125550142", nobody).status == NOT_REGISTERED
    settings.pop("TEAMS_SKYPE_TOKEN")
    assert _run(_check("teams"), "+13125550142", nobody).status == SKIPPED


def test_voxer_finds_the_profile_behind_a_number_with_the_operators_session(monkeypatch):
    settings = {"VOXER_SESSION_KEY": "session-key", "VOXER_ROUTER": "gcp1-prod-nr51.voxer.com"}
    monkeypatch.setattr(phone_accounts.email_accounts, "get_setting", lambda key: settings.get(key))
    found = {"rows": [{"user_id": "u1", "first": "Jane", "last": "Doe", "username": "jane"}]}
    sent = []

    class Client(FakeClient):
        async def request(self, method, url, *, headers=None, json=None, data=None, content=None):
            sent.append(content)
            return await super().request(method, url, headers=headers, json=json, data=data)
    client = Client(lambda *a: _response(200, found))
    answer = _run(_check("voxer"), "+380501234567", client)
    assert '"q": "+380501234567"' in sent[0]
    assert parse_qs(urlsplit(client.asked[0]["url"]).query)["Rv_session_key"] == ["session-key"]
    assert answer.status == REGISTERED and answer.details == {"Name": "Jane Doe", "Username": "jane", "User ID": "u1"}
    nobody = FakeClient(lambda *a: _response(200, {"rows": []}))
    assert _run(_check("voxer"), "+13125550142", nobody).status == NOT_REGISTERED
    settings.clear()
    assert _run(_check("voxer"), "+13125550142", nobody).status == SKIPPED


def test_telegram_resolves_the_number_without_touching_contacts(monkeypatch):
    from telethon import errors
    from telethon.tl.functions.contacts import ResolvePhoneRequest
    from telethon.tl.types import PeerUser, User, UserStatusRecently, Username

    from utils import telegram_client

    asked = []

    class Client:
        async def __call__(self, request):
            asked.append(request)
            if request.phone == "13125550142":
                raise errors.PhoneNotOccupiedError(request)
            user = User(id=42, first_name="Jane", last_name="Doe", username=None, premium=True,
                        status=UserStatusRecently(), usernames=[Username("jdoe", active=True), Username("jane", active=True)])
            return type("Resolved", (), {"peer": PeerUser(42), "users": [user], "chats": []})()

    async def connected(require_authorized=True):
        return Client()
    monkeypatch.setattr(telegram_client, "is_configured", lambda: True)
    monkeypatch.setattr(telegram_client, "ensure_connected", connected)
    answer = _run(_check("telegram"), "+380501234567", None)
    assert [type(r) for r in asked] == [ResolvePhoneRequest] and asked[0].phone == "380501234567"
    assert answer.status == REGISTERED and answer.url == "https://t.me/jdoe"
    assert answer.details == {"Name": "Jane Doe", "Username": "jdoe", "Other usernames": ["jane"], "User ID": "42",
                              "Last seen": "recently", "Premium": True}
    # no answer: nobody there, or hidden by the owner's privacy
    hidden = _run(_check("telegram"), "+13125550142", None)
    assert hidden.status == ERROR and "privacy" not in hidden.reason and "contacts" in hidden.reason
    monkeypatch.setattr(telegram_client, "is_configured", lambda: False)
    assert _run(_check("telegram"), "+380501234567", None).status == SKIPPED


def test_one_made_up_number_someone_registered_doesnt_make_a_check_a_liar():
    answers = iter([Answer(REGISTERED), Answer(NOT_REGISTERED)])

    async def some(number, http):
        return next(answers)

    async def always(number, http):
        return Answer(REGISTERED)

    def selftest(run):
        return asyncio.run(phone_accounts.test_check(Check("x", "X", "x.test", "other", "signin", run), None))
    assert selftest(some)["status"] != SAYS_YES
    assert selftest(always)["status"] == SAYS_YES


# The data checks' answers, recorded live and pruned to what each check's rules read
RECORDED = json.loads((Path(__file__).parent / "data" / "phone_check_answers.json").read_text(encoding="utf-8"))


def test_each_data_check_reads_the_answers_its_site_gave():
    for check in phone_accounts.all_checks():
        if not check.spec or check.spec.get("tokens"):
            continue
        recorded = RECORDED["_clerk" if check.spec.get("provider") == "clerk" else check.id]
        prefix = check.spec["request"]["url"].split("{")[0]
        for expected, (status, body) in ((REGISTERED, recorded["registered"]),
                                         (NOT_REGISTERED, recorded["not_registered"])):
            client = FakeClient(lambda m, url, *a, s=status, b=body, u=prefix:
                                _response(s, b) if url.startswith(u) else _response(200, {}))
            # a number from a country the check asks
            region = (check.spec.get("countries") or ["UA"])[0]
            number = phonenumbers.format_number(phonenumbers.example_number_for_type(
                region, phonenumbers.PhoneNumberType.MOBILE), phonenumbers.PhoneNumberFormat.E164)
            assert _run(check, number, client).status == expected, (check.id, expected)


def _fake_checks(monkeypatch, tmp_path):
    async def yes(number, http):
        return Answer(REGISTERED, details={"Name": "Jane Doe", "Username": "jdoe"})

    async def no(number, http):
        return Answer(NOT_REGISTERED)

    async def liar(number, http):
        return Answer(REGISTERED)

    checks = [Check("a", "Site A", "site-a.test", "social", "signin", yes),
              Check("b", "Site B", "site-b.test", "work", "signin", no),
              Check("d", "Site D", "site-d.test", "work", "signin", liar)]
    monkeypatch.setattr(phone_accounts, "all_checks", lambda: checks)
    health = Health(tmp_path / "health.json")
    health.entries = {"d": {"status": SAYS_YES, "detail": "A made-up number came back as registered", "at": 9e9}}
    monkeypatch.setattr(phone_accounts, "health", health)


def test_a_search_streams_each_answer_and_is_saved_as_accounts(monkeypatch, tmp_path):
    _fake_checks(monkeypatch, tmp_path)

    async def events():
        return [e async for e in phone_accounts.search("+380501234567")]
    got = asyncio.run(events())
    assert got[0]["event_type"] == "started" and got[0]["data"]["checks"] == ["a", "b"]
    assert [d["id"] for d in got[0]["data"]["left_out"]] == ["d"]
    assert got[-1]["event_type"] == "completed" and got[-1]["data"][REGISTERED] == 1
    saved = reduce_phone_accounts(got)
    assert saved["phone"] == "+380501234567" and [a["id"] for a in saved["accounts"]] == ["a"]
    assert saved["checks"]["not_registered"][0]["id"] == "b" and "email" not in saved

    record = {"result_id": "r1", "service_name": "phone_accounts", "method_name": "check_phone",
              "parameters": {"phone": "+380501234567"}, "result": saved, "timestamp": "2026-12-17T10:00:00",
              "children": []}
    [card] = [c for c in build_cards(record) if c["kind"] == "account"]
    assert card["key"] == "account:sitea:jdoe" and card["subtitle"] == "Jane Doe"


def test_the_route_checks_a_number_and_saves_it(monkeypatch, tmp_path, client, investigation):
    _fake_checks(monkeypatch, tmp_path)
    assert client.get("/api/phone-accounts/stream", params={"phone": "0501234567"}).status_code == 422
    response = client.get("/api/phone-accounts/stream", params={"phone": "+380 50 123 4567",
                                                               "investigation_id": investigation})
    assert response.status_code == 200 and "site_result" in response.text
    result_id = response.headers["X-Investigation-Result-ID"]
    saved = client.get(f"/api/investigations/{investigation}/results/{result_id}").json()["result"]
    assert saved["service_name"] == "phone_accounts" and saved["result"]["phone"] == "+380501234567"
    checks = client.get("/api/phone-accounts/checks").json()["checks"]
    assert {c["id"]: c["health"] for c in checks}["d"] == SAYS_YES
    page = client.get("/phone-accounts")
    assert page.status_code == 200 and json.dumps("/api/phone-accounts") in page.text


def test_the_phone_modules_doc_lists_every_check():
    """docs/phone_modules.md is made from the checks: after adding or changing one, run
    python -m services.phone_accounts docs"""
    made = phone_accounts.docs()
    assert phone_accounts.DOCS_FILE.read_text(encoding="utf-8") == made, \
        "docs/phone_modules.md is out of step: run python -m services.phone_accounts docs"
    for check in phone_accounts.all_checks():
        assert f"`{check.id}`" in made
    assert all(c.returns for c in phone_accounts.CODE_CHECKS)


def test_siriusxm_by_number_skips_outside_north_america_and_reads_hints():
    from tests.test_email_accounts import FakeClient, _response
    [check] = phone_accounts.find_checks(["siriusxm"])
    # a UK number is skipped, never "not registered"
    assert asyncio.run(check.run("+447700900123", FakeClient(lambda *a: _response(200, {})))).status == SKIPPED

    def route(method, url, asked, form):
        if "/device/v1/devices" in url:
            return _response(200, {"grant": "DEVGRANT"})
        if "/sessions/anonymous" in url:
            return _response(200, {"accessToken": "ANON"})
        return _response(200, {"identityId": "i1", "hasPassword": False, "hasPasskey": False,
                               "contactOptions": [{"type": "PHONE", "maskedValue": "***-***-6426"}]})
    answer = asyncio.run(check.run("+12025550143", FakeClient(route)))
    assert answer.status == REGISTERED and answer.details["Phone (masked)"] == "***-***-6426"
    assert answer.details["Signs in with"] == ["phone code"]
