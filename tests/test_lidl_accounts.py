"""Lidl's methods lookup returns hints before any sign-in/code-delivery action."""
import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest

from services import email_accounts, lidl_accounts as lidl, phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED
from tests.test_email_accounts import FakeClient, _response

PAGE = '<input type="hidden" name="__RequestVerificationToken" value="csrf-token">'
FOUND = {"allowedMethods": ["Password"], "obfuscatedEmail": "j***@example.com",
         "obfuscatedPhone": "+1*******42", "t": "private-identity-token"}
MISSING = {"allowedMethods": [], "obfuscatedEmail": None, "obfuscatedPhone": None, "t": None}


def _run(payload=FOUND, *, number="+13125550142", page=PAGE, page_status=200, status=200):
    def route(method, url, body, form):
        assert method == "GET"
        if url == lidl.PAGE:
            return _response(page_status, page)
        assert url.startswith(lidl.METHODS + "?")
        return _response(status, payload)

    client = FakeClient(route)
    [check] = phone_accounts.find_checks(["lidl"])
    return asyncio.run(phone_accounts._ask(check, number, client)), client


def test_phone_lookup_returns_masked_hints_without_sending_a_code():
    result, client = _run()
    assert result.status == REGISTERED and result.details == {"Sign-in methods": ["Password"],
        "Email hint": "j***@example.com", "Phone hint": "+1*******42"}
    assert len(client.asked) == 2
    request = client.asked[-1]
    assert parse_qs(urlsplit(request["url"]).query, keep_blank_values=True) == {
        "email": [""], "phoneNumber": ["3125550142"], "phoneCountryCode": ["US"],
        "getDetails": ["true"], "clientId": [lidl.CLIENT], "countryCode": ["DE"]}
    assert request["headers"]["RequestVerificationToken"] == "csrf-token"
    assert "private-identity-token" not in str(result.details)


def test_an_otp_signin_option_does_not_request_an_otp():
    result, client = _run({**FOUND, "allowedMethods": ["Otp"]})
    assert result.status == REGISTERED and result.details["Sign-in methods"] == ["One-time code"]
    assert len(client.asked) == 2 and all(r["method"] == "GET" for r in client.asked)


def test_clear_negative():
    assert _run(MISSING)[0].status == NOT_REGISTERED


def test_country_and_significant_leading_zero_are_preserved():
    _, client = _run(number="+390212345678")
    params = parse_qs(urlsplit(client.asked[-1]["url"]).query)
    assert params["phoneNumber"] == ["0212345678"] and params["phoneCountryCode"] == ["IT"]


@pytest.mark.parametrize("payload", [
    {}, [], "challenge", {"allowedMethods": []}, {**MISSING, "obfuscatedEmail": "j***@example.com"},
    {**MISSING, "t": "unexpected-context"}, {**FOUND, "allowedMethods": "Password"},
    {**FOUND, "allowedMethods": ["SomethingNew"]}, {**FOUND, "obfuscatedPhone": {}},
    {**FOUND, "error": "limited"}, {**FOUND, "errors": ["limited"]},
])
def test_malformed_incomplete_and_conflicting_responses_are_unknown(payload):
    assert _run(payload)[0].status == ERROR


@pytest.mark.parametrize("page", ["<html>Challenge</html>", PAGE + PAGE,
    '<input name="__RequestVerificationToken" value="bad&#10;header">'])
def test_missing_and_unsafe_page_tokens_stop_before_lookup(page):
    result, client = _run(page=page)
    assert result.status == ERROR and len(client.asked) == 1


@pytest.mark.parametrize("status", [302, 403, 429, 503])
def test_http_failure_is_not_an_absent_account(status):
    assert _run(status=status)[0].status == ERROR
    result, client = _run(page_status=status)
    assert result.status == ERROR and len(client.asked) == 1


def test_lidl_keeps_one_proxy_session_and_disables_background_self_tests():
    [check] = phone_accounts.find_checks(["lidl"])
    assert check.steps and not check.direct and not check.self_test and not check.follow_redirects


@pytest.mark.parametrize("payload, expected", [(FOUND, REGISTERED), (MISSING, NOT_REGISTERED),
    ({}, ERROR), ({**MISSING, "t": "unexpected-context"}, ERROR),
    ({**FOUND, "allowedMethods": "Password"}, ERROR)])
def test_email_uses_only_the_direct_anonymous_methods_query(payload, expected):
    def route(method, url, body, form):
        assert method == "GET" and body is None and form is None
        return _response(200, PAGE if url == lidl.PAGE else payload)

    client = FakeClient(route)
    [check] = email_accounts.find_checks(["lidl_email"])
    result = asyncio.run(email_accounts._ask(check, "jane+tag@example.com", client))
    assert result.status == expected and len(client.asked) == 2
    assert check.direct and check.steps and not check.self_test and not check.follow_redirects
    assert not check.proxy_setting
    assert parse_qs(urlsplit(client.asked[-1]["url"]).query, keep_blank_values=True) == {
        "email": ["jane+tag@example.com"], "phoneNumber": [""], "phoneCountryCode": [""],
        "getDetails": ["true"], "clientId": [lidl.CLIENT], "countryCode": ["DE"]}
    assert "private-identity-token" not in str(result.details)
