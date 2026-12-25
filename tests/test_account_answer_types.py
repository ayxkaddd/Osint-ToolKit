"""Malformed JSON flags must never become account-presence evidence. No network."""
import asyncio

import pytest

from helpers import patch_accounts
from services import email_accounts, phone_accounts
from services.email_accounts import ERROR
from tests.test_email_accounts import FakeClient, _response


@pytest.mark.parametrize("operator", ["equals", "in"])
@pytest.mark.parametrize("expected, actual, matches", [
    (True, True, True), (False, False, True),
    (True, 1, False), (False, 0, False),
    (True, 1.0, False), (False, 0.0, False),
    (1, True, False), (0, False, False),
    (1.0, True, False), (0.0, False, False),
    (1, 1.0, True), (0.0, 0, True),
    ("false", False, False), (False, None, False),
    ([False], [0], False), ({"flag": True}, {"flag": 1}, False),
    ({"items": [False]}, {"items": [0]}, False),
    ([False, {"flag": True}], [False, {"flag": True}], True),
    ({"count": 1}, {"count": 1.0}, True),
])
def test_json_rules_keep_boolean_and_number_types_distinct(operator, expected, actual, matches):
    rule = {"json": "value", operator: [expected] if operator == "in" else expected}
    data = {"value": actual}
    assert email_accounts._matches(rule, _response(200, data), data) is matches


@pytest.mark.parametrize("phone, check_id, data", [
    (False, "ajio", {"success": 1, "captchaInputRequired": False}),
    (True, "ajio_phone", {"success": 1, "captchaInputRequired": False}),
    (False, "ajio", {"success": True, "captchaInputRequired": 0}),
    (True, "ajio_phone", {"success": False, "captchaInputRequired": False,
                          "resetPasswordFirstLogin": 0}),
    (True, "advanceautoparts_phone", {"used": 0}),
    (True, "advanceautoparts_phone", {"used": 1}),
    (False, "jiomeet", {"isOTT": 0}),
    (False, "jiomeet", {"isOTT": 1}),
    (False, "fotor_email", {"code": "1", "status": 0}),
    (False, "fotor_email", {"code": "0", "status": 1}),
    (False, "deliveroo", {"registered": 1}),
])
def test_existing_adapters_report_numeric_flags_as_unknown(phone, check_id, data):
    engine = phone_accounts if phone else email_accounts
    [check] = engine.find_checks([check_id])
    client = FakeClient(lambda *args: _response(200, data))
    identifier = "+918123456789" if check_id == "ajio_phone" else "+12125550142" if phone else "test@example.com"
    answer = asyncio.run(email_accounts._ask(check, identifier, client))
    assert answer.status == ERROR


@pytest.mark.parametrize("phone", [False, True])
@pytest.mark.parametrize("field", ["isVerified", "isProfileComplete"])
@pytest.mark.parametrize("numeric_flag", [0, 1])
def test_ruangguru_numeric_flags_are_unknown(monkeypatch, phone, field, numeric_flag):
    async def token(*args):
        return "anonymous-test-token"

    patch_accounts(monkeypatch, "_token", token)
    data = {"status": "success", "data": {
        "identifierType": "phonenumber_identifier" if phone else "email_identifier",
        "isVerified": False, "isProfileComplete": True,
    }}
    data["data"][field] = numeric_flag
    [check] = (phone_accounts if phone else email_accounts).find_checks([
        "ruangguru_phone" if phone else "ruangguru_email"])
    client = FakeClient(lambda *args: _response(200, data))
    answer = asyncio.run(email_accounts._ask(check, "+12125550142" if phone else "test@example.com", client))
    assert answer.status == ERROR
