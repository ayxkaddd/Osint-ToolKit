"""Current report additions use read-only validation and explicit response markers."""
import asyncio

import pytest

from services import email_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED
from tests.test_email_accounts import FakeClient, _response


def _run(check_id, payload, status=200, token=True):
    def route(method, url, body, form):
        if url.endswith("/services/csrf-token"):
            return _response(200, {"success": True, "value": {"token": "anonymous-csrf"}} if token else {})
        return _response(status, payload)

    client = FakeClient(route)
    [check] = email_accounts.find_checks([check_id])
    return asyncio.run(email_accounts._ask(check, "jane@example.com", client)), client


@pytest.mark.parametrize("available, expected", [(True, NOT_REGISTERED), (False, REGISTERED)])
def test_kahoot_only_gets_email_availability(available, expected):
    result, client = _run("kahoot", {"isEmailAvailable": available})
    assert result.status == expected and len(client.asked) == 1
    request = client.asked[0]
    assert request["method"] == "GET"
    assert request["url"] == "https://create.kahoot.it/rest/users/emailavailable"
    assert request["headers"]["X-Kahoot-User-Identifier"] == "jane@example.com"
    assert request["json"] is None and request["form"] is None


def test_archive_uses_only_check_operation_with_its_anonymous_token():
    result, client = _run("internetarchive", {"success": True})
    assert result.status == NOT_REGISTERED
    token, request = client.asked
    assert token["method"] == "GET"
    assert request["method"] == "POST"
    assert request["json"] == {"op": "check", "field": "username", "value": "jane@example.com",
                                "t": "anonymous-csrf"}
    assert request["headers"]["X-CSRF-Token"] == "anonymous-csrf"
    assert result.details == {} and "anonymous-csrf" not in str(result)


def test_archive_duplicate_email_or_alias_is_an_account_match():
    result, _ = _run("internetarchive", {"success": False,
        "error": "jane@example.com (or an alias) is already taken. <a>Log in</a>"}, 400)
    assert result.status == REGISTERED


@pytest.mark.parametrize("status, payload", [(400, {"success": False, "error": "Email provider not recognized."}),
    (401, {"success": False, "error": "CSRF token missing or invalid."}),
    (200, {"success": False}), (200, {}), (200, {"success": "true"}),
    (403, {"success": False, "error": "jane@example.com (or an alias) is already taken."}),
    (429, {"success": True}), (200, "<html>Challenge</html>")])
def test_archive_invalid_provider_and_failed_or_incomplete_validation_are_unknown(status, payload):
    assert _run("internetarchive", payload, status)[0].status == ERROR


def test_archive_does_not_submit_identifier_if_anonymous_token_is_missing():
    result, client = _run("internetarchive", {}, token=False)
    assert result.status == ERROR and len(client.asked) == 1


@pytest.mark.parametrize("status, payload", [(200, {}), (200, {"isEmailAvailable": "false"}),
    (403, {"isEmailAvailable": False}), (429, {"isEmailAvailable": True}), (200, "Challenge")])
def test_kahoot_failed_or_unrecognized_responses_are_unknown(status, payload):
    assert _run("kahoot", payload, status)[0].status == ERROR
