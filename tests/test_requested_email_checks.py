"""Requested direct checks must use only the observed read-only operations."""
import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest

from helpers import patch_accounts
from services import email_accounts, phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, SKIPPED
from tests.test_email_accounts import RECORDED, FakeClient, _response


@pytest.mark.parametrize("status, payload, expected", [
    (200, False, REGISTERED), (200, True, NOT_REGISTERED),
    (200, {"available": True}, ERROR), (200, {}, ERROR),
    (200, 0, ERROR), (200, '"false"', ERROR),
    (400, False, ERROR), (403, True, ERROR), (429, True, ERROR),
    (200, "<html>Create an account</html>", ERROR),
])
def test_golfnow_only_submits_the_native_email_validator(status, payload, expected):
    def answer(method, url, body, form):
        if method == "GET":
            # Native tokens can precede or follow the input name attribute.
            return _response(200, '<input value="page&amp;token" type="hidden" '
                             'name="__RequestVerificationToken">')
        return _response(status, payload)

    client = FakeClient(answer)
    [check] = email_accounts.find_checks(["golfnow"])
    result = asyncio.run(email_accounts._ask(check, "Jane+Tag@example.com", client))
    assert result.status == expected and len(client.asked) == 2
    page, question = client.asked
    assert page["method"] == "GET" and page["url"] == "https://www.golfnow.com/account/create"
    assert question["method"] == "POST" and question["url"] == "https://www.golfnow.com/account/check-email"
    assert question["form"] == {"email": "jane+tag@example.com", "__RequestVerificationToken": "page&token"}
    assert question["json"] is None


def test_golfnow_without_a_native_token_stops_before_querying():
    client = FakeClient(lambda *args: _response(200, "<html>No form</html>"))
    [check] = email_accounts.find_checks(["golfnow"])
    result = asyncio.run(email_accounts._ask(check, "jane@example.com", client))
    assert result.status == ERROR and len(client.asked) == 1


@pytest.mark.parametrize("phone", [False, True])
@pytest.mark.parametrize("case", ["registered", "not_registered", "blocked", "rate_limit", "html",
                                 "missing_flags", "wrong_type", "wrong_identifier", "wrong_error"])
def test_ruangguru_uses_only_anonymous_bootstrap_and_identifier_get(phone, case):
    identifier_type = "phonenumber_identifier" if phone else "email_identifier"
    positive = {"status": "success", "data": {"identifierType": identifier_type,
                "isVerified": False, "isProfileComplete": True}}
    negative = ({"errorCode": 99404, "message": "Error Not Found",
                 "detail": "errors.cellphonenumber user not found"} if phone else
                {"errorCode": 60100, "message": "Email not registered", "detail": "errors.email not registered"})
    status, payload, expected = 200, positive, ERROR
    if case == "registered":
        expected = REGISTERED
    elif case == "not_registered":
        status, payload, expected = 404 if phone else 400, negative, NOT_REGISTERED
    elif case in ("blocked", "rate_limit"):
        status = 403 if case == "blocked" else 429
    elif case == "html":
        payload = "<html>Account lookup</html>"
    elif case == "missing_flags":
        positive["data"].pop("isVerified")
    elif case == "wrong_type":
        positive["data"]["isVerified"] = "false"
    elif case == "wrong_identifier":
        positive["data"]["identifierType"] = "unknown_identifier"
    elif case == "wrong_error":
        status, payload = 404 if phone else 400, {**negative, "errorCode": 500}

    def answer(method, url, body, form):
        if urlsplit(url).hostname == "account.ruangguru.com":
            # An earlier clientID must not replace the actual runtime client setting.
            return _response(200, '<script>{"clientID":"wrong","runtimeConfig":'
                             '{"clientID":"public-client","clientSecret":"public-setting"}}</script>')
        if urlsplit(url).path == "/api/v3/auth/token":
            return _response(200, {"data": [{"token": "anonymous-token"}]})
        return _response(status, payload)

    client = FakeClient(answer)
    [check] = (phone_accounts if phone else email_accounts).find_checks(
        ["ruangguru_phone" if phone else "ruangguru_email"])
    result = asyncio.run(email_accounts._ask(check, "+12025550142" if phone else "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 3
    config, bootstrap, lookup = client.asked
    assert config["method"] == "GET" and config["json"] is config["form"] is None
    assert bootstrap["method"] == "POST"
    assert bootstrap["url"] == "https://gw.ruangguru.com/api/v3/auth/token"
    assert bootstrap["json"] == {"clientId": "public-client", "clientSecret": "public-setting", "role": "student"}
    assert lookup["method"] == "GET" and lookup["json"] is lookup["form"] is None
    url = urlsplit(lookup["url"])
    assert url.netloc == "gw.ruangguru.com" and url.path == "/proxy/api/v3/user/basic-info-by-identifier"
    assert parse_qs(url.query) == {"identifier": ["12025550142" if phone else "jane+tag@example.com"],
                                 "eventType": ["registerLogin"]}
    assert lookup["headers"]["authorization"] == "anonymous-token"
    assert lookup["headers"]["tenantName"] == "ruangguru"


@pytest.mark.parametrize("stage", ["config", "token"])
def test_ruangguru_bootstrap_failure_stops_before_identifier_lookup(stage):
    def answer(method, url, body, form):
        if stage == "token" and urlsplit(url).hostname == "account.ruangguru.com":
            return _response(200, '{"runtimeConfig":{"clientID":"public-client","clientSecret":"public-setting"}}')
        return _response(403, "<title>Access denied</title>")

    client = FakeClient(answer)
    [check] = email_accounts.find_checks(["ruangguru_email"])
    result = asyncio.run(email_accounts._ask(check, "jane@example.com", client))
    assert result.status == ERROR
    assert len(client.asked) == (1 if stage == "config" else 2)
    assert all("basic-info-by-identifier" not in request["url"] for request in client.asked)


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["jiomeet"]["registered"], REGISTERED),
    (*RECORDED["jiomeet"]["not_registered"], NOT_REGISTERED),
    (200, {"isOTT": False}, REGISTERED),
    (200, {"isOTT": "false"}, ERROR), (200, {}, ERROR),
    (404, {"message": "USERNOTFOUND"}, ERROR),
    (404, '<html>Not found</html>', ERROR),
    (200, RECORDED["jiomeet"]["not_registered"][1], ERROR),
    (401, RECORDED["jiomeet"]["registered"][1], ERROR),
    (403, RECORDED["jiomeet"]["not_registered"][1], ERROR),
    (429, RECORDED["jiomeet"]["registered"][1], ERROR),
])
def test_jiomeet_only_checks_the_email_identifier(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["jiomeet"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://jiomeetpro.jio.com/api/isottuser"
    assert request["json"] == {"email": "jane+tag@example.com"}
    assert request["form"] is None


@pytest.mark.parametrize("status, payload, expected", [
    (200, {"used": True}, REGISTERED),
    (200, {"used": False}, NOT_REGISTERED),
    (200, {}, ERROR), (200, {"used": "false"}, ERROR), (200, {"used": None}, ERROR),
    (200, '<html>Access denied</html>', ERROR),
    (403, {"used": False}, ERROR), (429, {"used": True}, ERROR),
])
def test_advance_auto_parts_phone_only_uses_phone_exists_get(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = phone_accounts.find_checks(["advanceautoparts_phone"])
    result = asyncio.run(email_accounts._ask(check, "+12125550142", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    url = urlsplit(request["url"])
    assert request["method"] == "GET"
    assert url.netloc == "shop.advanceautoparts.com"
    assert url.path == "/capi/v58/accounts/phoneExists"
    assert parse_qs(url.query) == {"phoneNumber": ["2125550142"]}
    assert request["headers"]["aap-b2c-sdk-version"] == "58.0.0"
    assert request["json"] is request["form"] is None
    assert not check.self_test and not check.known


def test_advance_auto_parts_phone_skips_other_countries():
    client = FakeClient(lambda *args: _response(200, {"used": False}))
    [check] = phone_accounts.find_checks(["advanceautoparts_phone"])
    result = asyncio.run(email_accounts._ask(check, "+447911123456", client))
    assert result.status == SKIPPED and not client.asked


@pytest.mark.parametrize("phone", [False, True])
@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["ajio"]["registered"], REGISTERED),
    (*RECORDED["ajio"]["not_registered"], NOT_REGISTERED),
    (200, {"success": False}, ERROR),
    (200, {"success": True}, ERROR),
    (200, {"success": "false", "captchaInputRequired": False}, ERROR),
    (200, {"success": False, "captchaInputRequired": True, "resetPasswordFirstLogin": False}, ERROR),
    (200, {"success": True, "captchaInputRequired": True}, ERROR),
    (200, {"success": False, "captchaInputRequired": False, "resetPasswordFirstLogin": True}, ERROR),
    (200, {"success": False, "captchaInputRequired": False, "resetPasswordFirstLogin": False,
           "maskedEmailId": "j***@example.com"}, ERROR),
    (403, RECORDED["ajio"]["registered"][1], ERROR),
    (429, RECORDED["ajio"]["not_registered"][1], ERROR),
])
def test_ajio_only_checks_the_identifier(phone, status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = (phone_accounts if phone else email_accounts).find_checks(["ajio_phone" if phone else "ajio"])
    identifier = "+918123456789" if phone else "jane+tag@example.com"
    result = asyncio.run(email_accounts._ask(check, identifier, client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://www.ajio.com/api/auth/accountCheck"
    assert request["json"] == ({"mobileNumber": "8123456789", "notSetCookie": True} if phone else
                               {"emailId": "jane+tag@example.com", "notSetCookie": True})
    assert request["form"] is None
    if phone:
        assert not check.self_test and not check.known


def test_ajio_phone_skips_other_countries_without_requesting():
    client = FakeClient(lambda *args: _response(*RECORDED["ajio"]["registered"]))
    [check] = phone_accounts.find_checks(["ajio_phone"])
    result = asyncio.run(email_accounts._ask(check, "+12125550142", client))
    assert result.status == SKIPPED and not client.asked


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["fotor_email"]["registered"], REGISTERED),
    (*RECORDED["fotor_email"]["not_registered"], NOT_REGISTERED),
    (200, {"code": "1", "status": True}, ERROR),
    (200, {"code": "0", "status": False}, ERROR),
    (200, {"code": "302", "status": False}, ERROR),
    (200, {"code": "1"}, ERROR),
    (200, {"code": 1, "status": False}, ERROR),
    (200, {"code": "0", "status": "true"}, ERROR),
    (403, RECORDED["fotor_email"]["registered"][1], ERROR),
    (429, RECORDED["fotor_email"]["not_registered"][1], ERROR),
])
def test_fotor_only_checks_email_field(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["fotor_email"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://www.fotor.com/api/user/emailcheck"
    assert request["form"] == {"email": "jane+tag@example.com"}
    assert request["json"] is None


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["deliveroo"]["registered"], REGISTERED),
    (*RECORDED["deliveroo"]["not_registered"], NOT_REGISTERED),
    (200, {}, ERROR),
    (200, {"registered": "true"}, ERROR),
    (404, {"registered": "false", "identity_providers": [], "magic_links": False}, ERROR),
    (404, {"registered": False}, ERROR),
    (404, {"registered": False, "identity_providers": ["email"], "magic_links": False}, ERROR),
    (404, '<html>Not found</html>', ERROR),
    (200, RECORDED["deliveroo"]["not_registered"][1], ERROR),
    (401, RECORDED["deliveroo"]["registered"][1], ERROR),
    (403, RECORDED["deliveroo"]["not_registered"][1], ERROR),
    (429, RECORDED["deliveroo"]["registered"][1], ERROR),
    (500, RECORDED["deliveroo"]["not_registered"][1], ERROR),
])
def test_deliveroo_uses_only_apk_check_email_operation(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["deliveroo"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://co-m.deliveroo.com/consumer/accounts/check-email"
    assert request["json"] == {"email_address": "jane+tag@example.com", "skip_analytics_events": True}
    assert request["form"] is None
    assert not any(key.lower() == "authorization" for key in request["headers"])
    assert request["headers"]["X-Roo-Platform"] == "android"


@pytest.mark.parametrize("status, payload, expected", [
    (200, {"success": True, "message": True}, NOT_REGISTERED),
    (400, {"success": False, "error": "This email address is already associated with a Jotform account. Please log in."}, REGISTERED),
    (200, {}, ERROR), (200, {"success": True}, ERROR),
    (200, {"success": "true", "message": "true"}, ERROR),
    (400, {"success": False, "error": "Invalid email address"}, ERROR),
    (403, {"success": True, "message": True}, ERROR),
    (429, {"success": True, "message": True}, ERROR),
])
def test_jotform_only_checks_email_eligibility(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["jotform_email"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert check.direct and result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST" and request["url"] == "https://www.jotform.com/server.php"
    assert request["form"] == {"action": "isEmailEligibleForRegister", "email": "jane+tag@example.com"}
    assert request["json"] is None


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["typingcom"]["registered"], REGISTERED),
    (*RECORDED["typingcom"]["not_registered"], NOT_REGISTERED),
    (*RECORDED["typingcom"]["multiple_accounts"], REGISTERED),
    (422, {"message": "login type selection required", "users": []}, ERROR),
    (422, {"message": "login type selection required", "users": [{"teacher_id": True}]}, ERROR),
    (422, {"message": "validations.username_does_not_exists"}, ERROR),
    (422, {"message": "validation failed", "errors": {"username": ["Invalid email"]}}, ERROR),
    (200, {"data": {"teacher_id": 123}}, ERROR),
    (200, {"data": {"teacher_id": 123, "login_type": "unknown"}}, ERROR),
    (403, RECORDED["typingcom"]["registered"][1], ERROR),
    (429, RECORDED["typingcom"]["not_registered"][1], ERROR),
])
def test_typing_teacher_identifier_step(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["typingcom"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://api.typing.com/teachers/auth/find"
    assert request["json"] == {"username": "jane+tag@example.com"}
    assert request["form"] is None


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["bdjobs_email"]["registered"], REGISTERED),
    (*RECORDED["bdjobs_email"]["not_registered"], NOT_REGISTERED),
    (200, {"event": {"eventType": 2, "eventId": 5006}}, ERROR),
    (200, {"event": {"eventType": 1, "eventId": 5005}}, ERROR),
    (200, {"event": {"eventType": 2, "eventId": 5005, "eventData": [
        {"key": "message", "value": "User Not Exist You Can Create Account For This User"}]}}, ERROR),
    (403, RECORDED["bdjobs_email"]["registered"][1], ERROR),
    (429, RECORDED["bdjobs_email"]["not_registered"][1], ERROR),
])
def test_bdjobs_only_uses_duplicate_field_validation(status, payload, expected):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks(["bdjobs_email"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    url = urlsplit(request["url"])
    assert request["method"] == "GET"
    assert url.netloc == "accountsubsystem.bdjobs.com"
    assert url.path == "/api/CreateAccountV1/CheckDuplicateUserV1"
    assert parse_qs(url.query) == {"Email": ["jane+tag@example.com"], "UserName": ["jane+tag@example.com"]}
    assert request["json"] is request["form"] is None


VTEX_STORES = {
    "angeloni_email": "www.angeloni.com.br/eletro",
    "centermega_email": "www.centermega.com.br",
    "cetrogar_email": "www.cetrogar.com.ar",
    "crisbarros_email": "secure.crisbarros.com.br",
    "easy_email": "www.easy.com.ar",
    "easycl_email": "easycl.vtexcommercestable.com.br",
    "estilos_email": "www.estilos.com.pe",
    "gandhi_email": "www.gandhi.com.mx",
    "levi_co": "www.levi.com.co",
    "promart_email": "www.promart.pe",
    "vollo_email": "www.vollo.com.br",
}


@pytest.mark.parametrize("check_id, host", VTEX_STORES.items())
@pytest.mark.parametrize("status, payload", [
    (200, {}), (200, {"availableAddresses": [], "isComplete": True}),
    (200, {"availableAddresses": [], "isComplete": "false"}),
    (200, "<html>Access denied</html>"),
    (403, {"availableAddresses": [], "isComplete": False}),
    (429, {"userProfileId": "profile-id"}),
])
def test_vtex_store_failures_are_unknown(check_id, host, status, payload):
    client = FakeClient(lambda *args: _response(status, payload))
    [check] = email_accounts.find_checks([check_id])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == ERROR and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "GET"
    assert request["url"].split("?")[0] == f"https://{host}/api/checkout/pub/profiles"
    assert parse_qs(urlsplit(request["url"]).query) == {"email": ["jane+tag@example.com"]}
    assert request["json"] is request["form"] is None
    if check_id != "angeloni_email":
        assert not check.self_test and not check.known
        assert "_provenance" in RECORDED[check_id]


@pytest.mark.parametrize("status, payload, expected", [
    (*RECORDED["swingu"]["registered"], REGISTERED),
    (*RECORDED["swingu"]["not_registered"], NOT_REGISTERED),
    (422, {"errors": {"email": ["The email has already been taken."]}}, ERROR),
    (422, {"errors": {"password": ["The password field is required."]}}, ERROR),
    (422, {"errors": {"email": ["Invalid email"]}}, ERROR),
    (200, {}, ERROR),
    (403, RECORDED["swingu"]["not_registered"][1], ERROR),
    (429, RECORDED["swingu"]["registered"][1], ERROR),
])
def test_swingu_requires_rejected_incomplete_registration(monkeypatch, status, payload, expected):
    pauses = []

    async def pause(seconds):
        pauses.append(seconds)

    patch_accounts(monkeypatch, "_pause", pause)
    page = ('<input name="_token" value="CSRF1"><input name="dob_RANDOM1" value="">'
            '<input name="valid_from"\n type="text" value="TIME1">')
    client = FakeClient(lambda method, *args: _response(200, page) if method == "GET" else _response(status, payload))
    [check] = email_accounts.find_checks(["swingu"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and not check.self_test
    assert pauses == [4] and [r["method"] for r in client.asked] == ["GET", "POST"]
    request = client.asked[-1]
    assert request["url"] == "https://auth.swingu.com/register"
    assert request["form"] == {"_token": "CSRF1", "dob_RANDOM1": "", "valid_from": "TIME1", "email": "jane+tag@example.com"}
    assert request["json"] is None and request["headers"]["Accept"] == "application/json"


def test_swingu_does_not_submit_if_form_fields_change():
    client = FakeClient(lambda *args: _response(200, '<input name="_token" value="CSRF1">'))
    [check] = email_accounts.find_checks(["swingu"])
    result = asyncio.run(email_accounts._ask(check, "jane@example.com", client))
    assert result.status == ERROR and len(client.asked) == 1
