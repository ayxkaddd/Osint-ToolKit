"""Constructed DoorDash first-step answers; no real addresses or live requests."""
import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from services import email_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED
from tests.test_email_accounts import FakeClient, _response

EMAIL = "test@example.com"


def client_for(result=None, *, status=200, cookies=True, config_changes=None):
    if result is None:
        result = {"guideType": "email_social", "userInfo": {
            "email": EMAIL, "maskedPhoneNumber": "***-***-**42", "socialChannels": ["google-plus"]}}

    def route(method, url, body, form):
        parts = urlsplit(url)
        assert parts.netloc == "identity.doordash.com"
        if parts.path == "/auth":
            assert method == "GET" and not body and not form
            query = {key: values[0] for key, values in parse_qs(parts.query).items()}
            config = {"clientId": query["client_id"], "redirectUri": query["redirect_uri"],
                      "responseType": query["response_type"], "scope": query["scope"],
                      "clientState": query["state"], "layout": query["layout"],
                      "featureMap": {"guided-login-flow": True}, "errors": []}
            config.update(config_changes or {})
            return _response(200, f"<script>window.Configuration = JSON.parse({json.dumps(json.dumps(config))});</script>")
        assert method == "POST" and parts.path == "/v2/auth/guided/email" and not parts.query
        return _response(status, result)

    return FakeClient(route, cookies={"XSRF-TOKEN": "csrf%3Dtoken"} if cookies else {})


def run(client):
    [check] = email_accounts.find_checks(["doordash"])
    return asyncio.run(email_accounts._ask(check, EMAIL, client))


def test_reads_masked_phone_and_provider_with_only_an_email_lookup():
    client = client_for()
    answer = run(client)
    assert answer.status == REGISTERED
    assert answer.details == {"Phone (masked)": "***-***-**42", "Sign-in methods": ["Google"]}
    assert len(client.asked) == 2
    first, lookup = client.asked
    query = parse_qs(urlsplit(first["url"]).query)
    assert lookup["json"] == {
        "client_id": email_accounts.DOORDASH_CLIENT_ID, "clientId": email_accounts.DOORDASH_CLIENT_ID,
        "redirectUri": "https://www.doordash.com/", "responseType": "code", "scope": "*",
        "layout": "consumer_web", "state": query["state"][0], "username": EMAIL}
    assert lookup["headers"]["X-XSRF-TOKEN"] == "csrf=token"
    assert lookup["headers"]["Referer"] == first["url"]
    assert not lookup["form"]
    [check] = email_accounts.find_checks(["doordash"])
    assert check.steps and not check.self_test and not check.follow_redirects


def test_signup_eligibility_means_absent_without_submitting_signup():
    client = client_for({"guideType": "email_signup", "userInfo": {
        "email": EMAIL, "socialChannels": [], "maskedPhoneNumber": None, "isPhoneSignupUser": False}})
    assert run(client).status == NOT_REGISTERED
    assert len(client.asked) == 2


@pytest.mark.parametrize("guide", ["email_phone", "email_social", "emailPassword", "password"])
def test_known_account_steps_can_confirm_an_account_without_a_phone(guide):
    answer = run(client_for({"guideType": guide, "userInfo": {"email": EMAIL.upper()}}))
    assert answer.status == REGISTERED and not answer.details


@pytest.mark.parametrize("guide", ["email_otc", "phone_otc", "email_seamless", "login_success", "redirect", "new_step"])
def test_verification_redirects_and_unknown_steps_stop_without_follow_up(guide):
    client = client_for({"guideType": guide, "userInfo": {"email": EMAIL},
                         "redirectUri": "https://example.com/verify"})
    assert run(client).status == ERROR and len(client.asked) == 2


@pytest.mark.parametrize("status,body", [
    (400, {"message": "bad input"}), (403, {"message": "blocked"}),
    (429, {"message": "rate limit"}), (500, {}), (302, {}),
    (200, "<html>Just a moment...</html>"), (200, []), (200, {}),
])
def test_blocks_rate_limits_and_unrecognised_responses_are_never_absent(status, body):
    client = client_for(body, status=status)
    assert run(client).status == ERROR and len(client.asked) == 2


@pytest.mark.parametrize("changes", [
    {"clientId": "another-client"}, {"clientState": "old-state"}, {"layout": "dasher"},
    {"errors": ["client not accepted"]}, {"featureMap": {}}, {"featureMap": None},
])
def test_a_changed_auth_flow_stops_before_submitting_the_email(changes):
    client = client_for(config_changes=changes)
    assert run(client).status == ERROR and len(client.asked) == 1


def test_missing_csrf_cookie_stops_before_submitting_the_email():
    client = client_for(cookies=False)
    assert run(client).status == ERROR and len(client.asked) == 1


@pytest.mark.parametrize("user", [None, {}, {"email": "other@example.com"}, {"email": 123}])
def test_a_mismatched_or_missing_identity_is_not_an_account_answer(user):
    assert run(client_for({"guideType": "email_phone", "userInfo": user})).status == ERROR


@pytest.mark.parametrize("phone", ["+12025550123", "1234567890", "<b>**42</b>", 42, ["**42"]])
def test_unmasked_or_malformed_phone_values_are_not_returned(phone):
    answer = run(client_for({"guideType": "email_phone", "userInfo": {
        "email": EMAIL, "maskedPhoneNumber": phone}}))
    assert answer.status == REGISTERED and not answer.details and answer.reason


@pytest.mark.parametrize("field,value", [
    ("maskedPhoneNumber", "**42"), ("socialChannels", ["google-plus"]), ("isPhoneSignupUser", True),
])
def test_conflicting_signup_and_account_hints_are_never_absent(field, value):
    assert run(client_for({"guideType": "email_signup", "userInfo": {"email": EMAIL, field: value}})).status == ERROR


def test_unexpected_delivery_metadata_is_not_treated_as_a_silent_answer():
    client = client_for({"guideType": "email_phone", "userInfo": {"email": EMAIL}, "codeSent": True})
    assert run(client).status == ERROR and len(client.asked) == 2
