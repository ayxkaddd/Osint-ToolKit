"""The read-only search and options page must agree before classifying an account."""
import asyncio
import json

import pytest

from services import okru_accounts as okru, phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED
from tests.test_email_accounts import FakeClient, _response

PHONE = "+13125550142"
FOUND = '''<div data-l="registrationContainer,offer_contact_rest">
 <h2 class="ext-registration_username_header">Jane D***</h2>
 <div data-l="t,phone"><span class="ext-registration_stub_small_header">131*******42</span></div>
 <div data-l="t,email"><span class="ext-registration_stub_small_header">j***@example.com</span></div>
 <div class="ext-registration_tx taCenter"><div class="lstp-t">30 years</div>
 <div class="lstp-t">The profile has been created on 12 July 2020</div></div>
 <form action="/send-code"><button>Get code</button></form></div>'''
START = '<div data-l="registrationContainer,home_rest"></div>'


def _run(*, destination="/dk?st.cmd=anonymRecoveryAfterFailedLogin", view=FOUND,
         payload=None, status=200, page_status=200, view_status=200):
    def route(method, url, body, form):
        if method == "POST":
            assert url == okru.SEARCH
            return _response(status, payload if payload is not None else {"success": True, "result": destination})
        if url == okru.HOME:
            return _response(page_status, "<html>Login</html>")
        return _response(view_status, view)

    client = FakeClient(route)
    [check] = phone_accounts.find_checks(["okru"])
    result = asyncio.run(phone_accounts._ask(check, PHONE, client))
    return result, client


def test_profile_search_exposes_only_the_options_page_fields_and_stops():
    result, client = _run()
    assert result.status == REGISTERED and result.details == {"Name": "Jane D***", "Phone hint": "131*******42",
        "Email hint": "j***@example.com", "Age": 30, "Joined": "12 July 2020"}
    assert len(client.asked) == 3
    request = client.asked[1]
    assert json.loads(request["content"]) == {"id": 1, "parameters": {
        "login": PHONE, "loginIntentToken": None, "location": "home.login_form"}}
    assert request["headers"]["Content-Type"] == "text/plain;charset=UTF-8"
    assert client.asked[-1]["url"] == "https://ok.ru/dk?st.cmd=anonymRecoveryAfterFailedLogin"


def test_negative_requires_both_search_start_command_and_start_container():
    result, _ = _run(destination="/dk?st.cmd=anonymRecoveryStart", view=START)
    assert result.status == NOT_REGISTERED


@pytest.mark.parametrize("destination,view", [
    ("/dk?st.cmd=anonymRecoveryAfterFailedLogin", START),
    ("/dk?st.cmd=anonymRecoveryStart", FOUND),
    ("/dk?st.cmd=anonymRecoveryStart", "<html>Challenge</html>"),
    ("/dk?st.cmd=anonymRecoveryAfterFailedLogin", FOUND + START),
    ("/dk?st.cmd=anonymRecoveryAfterFailedLogin", FOUND + FOUND),
])
def test_lost_context_conflicting_views_and_challenges_are_unknown(destination, view):
    assert _run(destination=destination, view=view)[0].status == ERROR


@pytest.mark.parametrize("destination", [
    "https://evil.example/dk?st.cmd=anonymRecoveryAfterFailedLogin",
    "//evil.example/dk?st.cmd=anonymRecoveryAfterFailedLogin",
    "http://ok.ru/dk?st.cmd=anonymRecoveryAfterFailedLogin",
    "https://user@ok.ru/dk?st.cmd=anonymRecoveryAfterFailedLogin",
    "/dk?st.cmd=anonymRecoverySendCode", "/dk?st.cmd=anonymRecoveryStart&sendCode=true",
    "/dk?st.cmd=anonymRecoveryStart&st.cmd=anonymRecoveryAfterFailedLogin",
    "/dk?st.cmd=anonymRecoveryStart&unexpected=", "/dk?st.cmd=anonymRecoveryStart#send",
    "/dk?st.cmd=anonymRecoveryStart\\evil", "https://ok.ru/other?st.cmd=anonymRecoveryStart",
])
def test_only_known_read_only_same_origin_destinations_are_opened(destination):
    result, client = _run(destination=destination)
    assert result.status == ERROR and len(client.asked) == 2


@pytest.mark.parametrize("payload", [{}, [], "bad JSON", {"success": False, "result": "/dk"},
                                     {"success": True, "result": None}])
def test_bad_search_response_is_unknown(payload):
    result, client = _run(payload=payload)
    assert result.status == ERROR and len(client.asked) == 2


@pytest.mark.parametrize("status", [302, 403, 429, 503])
def test_failed_steps_never_mean_no_account(status):
    assert _run(status=status)[0].status == ERROR
    assert _run(page_status=status)[0].status == ERROR
    assert _run(view_status=status)[0].status == ERROR


def test_metadata_keeps_one_proxy_session_and_disables_background_tests():
    [check] = phone_accounts.find_checks(["okru"])
    assert check.steps and not check.direct and not check.self_test and not check.follow_redirects
