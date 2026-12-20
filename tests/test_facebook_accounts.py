"""Anonymous search stops before any recovery or code-delivery action."""
import asyncio
import json

import pytest

from services import email_accounts, facebook_accounts as facebook, phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED
from tests.test_email_accounts import FakeClient, _response

PHONE = "+13125550142"
PAGE = '<script type="application/json" id="__eqmc">{"l":"csrf-token","u":"/ajax/?jazoest=12345"}</script>'


def _result(accounts=None, **overrides):
    accounts = accounts if accounts is not None else [{"name": "Jane Doe", "allow_display": True,
        "profile_pic_url": "https://example.com/picture.jpg", "cuid": "opaque-recovery-handle"}]
    return {"data": {"caa_ar_fb_account_search": {"accounts": accounts, "search_type": "PHONE",
        "num_results_shown": len(accounts), "error_style": None, "error_content": None, **overrides}}}


def _run(payload=None, *, page=PAGE, page_status=200, status=200, email=False):
    def route(method, url, body, form):
        if method == "GET" and url == facebook.PAGE:
            return _response(page_status, page)
        assert method == "POST" and url == facebook.SEARCH
        return _response(status, payload if payload is not None else _result())

    client = FakeClient(route)
    service = email_accounts if email else phone_accounts
    [check] = service.find_checks(["facebook"])
    identifier = "jane@example.com" if email else PHONE
    return asyncio.run(service._ask(check, identifier, client)), client


def test_search_returns_visible_profile_and_never_follows_recovery_redirect():
    result, client = _run(_result(redirect_uri="https://www.facebook.com/recover/initiate/"))
    assert result.status == REGISTERED
    assert result.details == {"Matches": 1, "Name": "Jane Doe", "Picture": "https://example.com/picture.jpg"}
    assert not result.url
    assert len(client.asked) == 2
    request = client.asked[1]
    form = request["form"]
    assert form["fb_api_req_friendly_name"] == facebook.QUERY and form["doc_id"] == facebook.DOCUMENT
    assert form["lsd"] == "csrf-token" and form["jazoest"] == "12345"
    params = json.loads(form["variables"])["params"]
    assert params["search_query"] == PHONE and params["context"] == "recover"
    assert params["cipher_text"] is None
    assert request["headers"]["X-FB-LSD"] == "csrf-token"
    assert "opaque-recovery-handle" not in str(result.details)


def test_hidden_profile_is_a_match_without_exposing_hidden_fields():
    result, _ = _run(_result([{ "name": "Hidden Name", "allow_display": False,
        "profile_pic_url": "https://example.com/private.jpg", "cuid": "private-handle"}]))
    assert result.status == REGISTERED and result.details == {"Matches": 1}


def test_multiple_matches_keep_distinct_visible_names():
    result, _ = _run(_result([{ "name": name, "allow_display": visible}
                            for name, visible in [("Jane", True), ("John", True), ("Jane", True), ("Hidden", False)]]))
    assert result.details == {"Matches": 4, "Name": "Jane", "Other names": ["John"]}


def test_explicit_no_account_response():
    result, _ = _run(_result([], error_style="INLINE_IDENTIFIER",
        error_content={"description": "No account found. Check your mobile number or email and try again."}))
    assert result.status == NOT_REGISTERED


@pytest.mark.parametrize("payload", [
    {}, [], None, "<html>challenge</html>", {"errors": [{"message": "Rate limited"}]},
    {"data": None}, {"data": {"caa_ar_fb_account_search": None}},
    _result([], error_style="INLINE_IDENTIFIER", error_content={"description": "Please try again later."}),
    _result([]), _result(num_results_shown=2), _result(num_results_shown=True),
    _result(search_type="EMAIL"), _result(accounts=[None]), _result(accounts=[{}]),
    _result(error_style="ERROR"), _result(error_content={"description": "Something went wrong."}),
])
def test_ambiguous_or_changed_response_is_never_an_absent_account(payload):
    if payload is None:
        payload = {"data": {"caa_ar_fb_account_search": []}}
    result, _ = _run(payload)
    assert result.status == ERROR


@pytest.mark.parametrize("page", ["<html>challenge</html>", '<script id="__eqmc">[]</script>',
    '<script id="__eqmc">{"l":"secret","u":"/ajax/"}</script>',
    '<script id="__eqmc">{"l":"bad\\nheader","u":"/?jazoest=123"}</script>'])
def test_missing_or_invalid_page_tokens_prevent_search(page):
    result, client = _run(page=page)
    assert result.status == ERROR and len(client.asked) == 1
    assert "secret" not in result.reason


@pytest.mark.parametrize("status", [302, 403, 429, 503])
def test_http_failures_are_unknown(status):
    assert _run(status=status)[0].status == ERROR
    result, client = _run(page_status=status)
    assert result.status == ERROR and len(client.asked) == 1


def test_facebook_uses_an_isolated_session_without_background_self_tests():
    for service in (email_accounts, phone_accounts):
        [check] = service.find_checks(["facebook"])
        assert check.steps and not check.follow_redirects and not check.self_test
        assert not check.needs


def test_email_uses_the_same_search_with_the_email_result_type():
    result, client = _run(_result(search_type="EMAIL"), email=True)
    assert result.status == REGISTERED and result.details["Name"] == "Jane Doe"
    variables = json.loads(client.asked[1]["form"]["variables"])
    assert variables["params"]["search_query"] == "jane@example.com"
    assert len(client.asked) == 2


def test_email_accepts_explicit_miss_and_rejects_phone_context():
    payload = _result([], search_type="EMAIL", error_style="INLINE_IDENTIFIER",
        error_content={"description": "No account found. Check your mobile number or email and try again."})
    assert _run(payload, email=True)[0].status == NOT_REGISTERED
    assert _run(_result(search_type="PHONE"), email=True)[0].status == ERROR


def test_json_security_prefix_is_supported():
    assert _run("for (;;);" + json.dumps(_result()))[0].status == REGISTERED
