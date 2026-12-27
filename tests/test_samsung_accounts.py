"""Samsung's public-script flow with constructed responses, no live identities or paid solves.

The operator captured in_progress and /phones. Samsung's negative response codes
still need a live confirmation; unrecognised answers stay errors.
"""
import asyncio
import json

import pytest

from helpers import patch_accounts
from services import anticaptcha_solver, email_accounts, phone_accounts, samsung_accounts, samsung_browser
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, SKIPPED
from services.mailbox_service import CheckError
from services.entities import extract_entities
from tests.test_email_accounts import FakeClient, _response
from utils.browser_client import BROWSER, RequestError

SITE_KEY = "6L" + "a" * 38
INTERACTIVE_KEY = "6L" + "b" * 38
ASSESSMENT = "11111111-2222-4333-8444-555555555555"
PHONES = {"phones": [{"id": "PRIMARY", "countryCode": "US", "phoneNumber": "(61*) *89-**14"}]}


@pytest.fixture
def solved(monkeypatch):
    calls = []
    # Retain protocol/legacy-provider regression coverage without a real browser.
    # The new free provider's policy and browser guard are covered separately.
    monkeypatch.setattr(samsung_browser, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "lookup", samsung_accounts.lookup)
    monkeypatch.setattr(anticaptcha_solver, "configured", lambda: True)

    async def solve(*args, **kwargs):
        calls.append((args, kwargs))
        return anticaptcha_solver.RecaptchaSolution("single-use-token")

    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v3", solve)
    async def unexpected_interactive(*args, **kwargs):
        pytest.fail("Unexpected interactive CAPTCHA task")
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v2", unexpected_interactive)
    return calls


def client_for(account=(200, {"status": "in_progress"}), phones=(200, PHONES)):
    def route(method, url, body, form):
        if url == samsung_accounts.PAGE:
            return _response(404, '<script type="module" src="/iam/index.current.js"></script>')
        if url == samsung_accounts.ORIGIN + "/iam/index.current.js":
            # Also has a v2 fallback key: only the v3 loader's key must be chosen.
            return _response(200, f'const u="{SITE_KEY}";fi({{id:"google-recaptcha-script"}});'
                                  f'const fallback="6L{"b" * 38}";')
        if url.endswith("/contexts/reset-password"):
            return _response(200, {"key": "context/raw"})
        if url == samsung_accounts.CHALLENGES:
            assert body == {"contextKey": "context/raw"}
            return _response(201, {"key": "challenge/raw"})
        if url == samsung_accounts.CHALLENGES + "/challenge%2Fraw/account":
            return _response(*account)
        if url == samsung_accounts.CHALLENGES + "/challenge%2Fraw/phones":
            assert method == "GET" and body is None and form is None
            if isinstance(phones, Exception):
                raise phones
            return _response(*phones)
        pytest.fail(f"Unexpected Samsung request: {method} {url}")
    return FakeClient(route)


def run(client, value="test@example.com", engine=email_accounts):
    [check] = engine.find_checks(["samsung"])
    return asyncio.run(engine._ask(check, value, client))


def test_email_reads_masked_options_and_stops_before_verification(solved):
    client = client_for()
    answer = run(client)
    assert answer.status == REGISTERED and answer.details == {"Phone (masked)": ["(61*) *89-**14 (US)"]}
    assert solved == [((samsung_accounts.PAGE, SITE_KEY, "VERIFY_ID"), {
        "enterprise": True, "api_domain": "www.recaptcha.net"})]
    account = client.asked[-2]
    assert account["json"] == {"account": "test@example.com"}
    assert account["headers"]["x-recaptcha-token"] == "single-use-token"
    assert account["headers"]["x-recaptcha-action"] == "VERIFY_ID"
    assert [r["method"] for r in client.asked] == ["GET", "GET", "POST", "POST", "POST", "GET"]
    assert client.asked[-1]["url"].endswith("/phones")
    assert all("clientKey" not in json.dumps(r) for r in client.asked)


@pytest.mark.parametrize("engine,value", [(email_accounts, "test@example.com"), (phone_accounts, "+919876543210")])
@pytest.mark.parametrize("user_agent", [None, "Mozilla/5.0 Chrome/145.0.0.0 Safari/537.36"])
def test_solver_browser_metadata_is_used_only_on_submission_and_follow_up(monkeypatch, solved,
                                                                        engine, value, user_agent):
    async def solve(*args, **kwargs):
        return anticaptcha_solver.RecaptchaSolution("single-use-token", user_agent)
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v3", solve)
    original_headers = dict(samsung_accounts.HEADERS)
    client = client_for()
    assert run(client, value, engine).status == REGISTERED
    for request in client.asked[:-2]:
        assert "User-Agent" not in request["headers"]
        assert "x-recaptcha-token" not in request["headers"]
    for request in client.asked[-2:]:
        assert request["headers"].get("User-Agent") == user_agent
    assert client.asked[-2]["headers"]["x-recaptcha-token"] == "single-use-token"
    assert "x-recaptcha-token" not in client.asked[-1]["headers"]
    assert samsung_accounts.HEADERS == original_headers


def test_solver_user_agent_does_not_send_conflicting_automatic_hints_on_the_wire():
    from http.server import BaseHTTPRequestHandler
    from tests.test_browser_client import _serve
    from utils.browser_client import BrowserClient
    received = {}

    class Capture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            received.update({key.lower(): value for key, value in self.headers.items()})
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    server, host = _serve(Capture)
    agent = "Mozilla/5.0 Chrome/159.0.0.0 Safari/537.36"

    async def request():
        headers = samsung_accounts._solution_headers(anticaptcha_solver.RecaptchaSolution("unused", agent))
        async with BrowserClient(timeout=5, direct=True) as http:
            return await http.request("POST", f"http://{host}/", headers=headers, json={})

    try:
        assert asyncio.run(request()).status_code == 200
    finally:
        server.shutdown()
        server.server_close()
    assert received["user-agent"] == agent
    assert received["content-type"] == "application/json"
    assert all(header not in received for header in samsung_accounts.BROWSER_HINTS)


@pytest.fixture
def interactive(monkeypatch, solved):
    calls = []
    scores = iter([anticaptcha_solver.RecaptchaSolution("first-score-token", "first-worker"),
                   anticaptcha_solver.RecaptchaSolution("fresh-score-token", "retry-worker")])

    async def score(*args, **kwargs):
        calls.append(("v3", args, kwargs))
        return next(scores)

    async def widget(*args, **kwargs):
        calls.append(("v2", args, kwargs))
        return anticaptcha_solver.RecaptchaSolution("interactive-token")

    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v3", score)
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v2", widget)
    return calls


def interactive_client(retry=(200, {"status": "in_progress"}), assessment=(204, ""),
                       reference=ASSESSMENT, widget_key=True):
    original = client_for().answer
    account_calls = 0

    def route(method, url, body, form):
        nonlocal account_calls
        if url.endswith("/iam/index.current.js") and widget_key:
            return _response(200, f'const u="{SITE_KEY}";fi({{id:"google-recaptcha-script"}});'
                                  f'const c={{renderRecaptcha:()=>({{sitekey:"{INTERACTIVE_KEY}"}})}};')
        if url.endswith("/account"):
            account_calls += 1
            assert account_calls <= 2, "must not retry the account in a loop"
            return _response(400, {"error": {"code": "RecaptchaRequired", "message": reference}}) if account_calls == 1 else _response(*retry)
        if url == samsung_accounts.ORIGIN + "/api/captcha/assessment":
            assert method == "POST" and body == {"token": "interactive-token", "assessmentId": ASSESSMENT}
            return _response(*assessment)
        return original(method, url, body, form)

    return FakeClient(route)


@pytest.mark.parametrize("engine,value", [(email_accounts, "test@example.com"), (phone_accounts, "+919876543210")])
def test_additional_challenge_is_solved_in_the_same_session_then_retried_with_a_fresh_token(interactive, engine, value):
    client = interactive_client()
    answer = run(client, value, engine)
    assert answer.status == REGISTERED and answer.details == {"Phone (masked)": ["(61*) *89-**14 (US)"]}
    assert [kind for kind, _, _ in interactive] == ["v3", "v2", "v3"]
    assert interactive[1][1:] == ((samsung_accounts.PAGE, INTERACTIVE_KEY), {
        "enterprise": True, "api_domain": "www.recaptcha.net"})
    assert ASSESSMENT not in json.dumps(interactive) and value not in json.dumps(interactive)
    first, assessment, retry, phones = client.asked[-4:]
    assert first["url"] == retry["url"] and first["json"] == retry["json"]
    assert first["headers"]["x-recaptcha-token"] == "first-score-token"
    assert assessment["headers"]["User-Agent"] == "first-worker"
    assert "x-recaptcha-token" not in assessment["headers"]
    assert retry["headers"]["x-recaptcha-token"] == "fresh-score-token"
    assert retry["headers"]["User-Agent"] == phones["headers"]["User-Agent"] == "retry-worker"
    assert "x-recaptcha-token" not in phones["headers"]
    assert phones["method"] == "GET" and phones["url"].endswith("/phones")


@pytest.mark.parametrize("retry,status", [
    ((400, {"error": {"code": "AccountNotFound"}}), NOT_REGISTERED),
    ((400, {"error": {"code": "RecaptchaRequired", "message": ASSESSMENT}}), ERROR),
    ((400, {"error": {"code": "RecaptchaBlocked"}}), ERROR),
    ((429, {"error": {"code": "RecaptchaRequired", "message": ASSESSMENT}}), ERROR),
    ((200, {"status": "unknown"}), ERROR),
])
def test_interactive_flow_stops_after_at_most_three_tasks(interactive, retry, status):
    client = interactive_client(retry=retry)
    answer = run(client)
    assert answer.status == status and len(interactive) == 3
    assert client.asked[-1]["url"].endswith("/account")
    if retry[1].get("error", {}).get("code") == "RecaptchaRequired" and retry[0] != 429:
        assert "stopped after one interactive attempt" in answer.reason


@pytest.mark.parametrize("assessment", [(400, {}), (429, {}), (200, {"success": False}), (200, "not JSON")])
def test_rejected_interactive_assessment_does_not_purchase_a_retry_token(interactive, assessment):
    client = interactive_client(assessment=assessment)
    assert run(client).status == ERROR and len(interactive) == 2
    assert client.asked[-1]["url"].endswith("/captcha/assessment")


def test_interactive_assessment_delivery_guard_stops_before_any_retry(interactive):
    client = interactive_client(assessment=(200, {"sms_sent": True}))
    answer = run(client)
    assert answer.status == ERROR and "reported sending" in answer.reason and len(interactive) == 2


@pytest.mark.parametrize("reference", [None, "", "private upstream details", 123])
def test_an_invalid_assessment_reference_does_not_purchase_an_interactive_task(interactive, reference):
    answer = run(interactive_client(reference=reference))
    assert answer.status == ERROR and "assessment reference" in answer.reason and len(interactive) == 1
    assert "private upstream details" not in answer.reason


def test_missing_interactive_widget_key_stops_before_another_purchase(interactive):
    answer = run(interactive_client(widget_key=False))
    assert answer.status == ERROR and "site key" in answer.reason and len(interactive) == 1


def test_interactive_solver_failure_stops_before_assessment(monkeypatch, interactive):
    async def unavailable(*args, **kwargs):
        raise CheckError("Anti-captcha could not solve the challenge (ERROR_ZERO_BALANCE)")
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v2", unavailable)
    client = interactive_client()
    answer = run(client)
    assert answer.status == ERROR and "ERROR_ZERO_BALANCE" in answer.reason
    assert client.asked[-1]["url"].endswith("/account") and len(interactive) == 1


@pytest.mark.parametrize("number,national", [
    ("+821012345678", "01012345678"), ("+919876543210", "9876543210"), ("+8613812345678", "13812345678"),
])
def test_phone_ids_use_national_digits_and_the_shared_flow(solved, number, national):
    client = client_for()
    assert run(client, number, phone_accounts).status == REGISTERED
    assert client.asked[-2]["json"] == {"account": national}
    assert len(solved) == 1


@pytest.mark.parametrize("engine,value", [(email_accounts, "test@example.com"), (phone_accounts, "+919876543210")])
def test_without_free_browser_setup_both_modules_skip_without_requests(monkeypatch, engine, value):
    monkeypatch.setattr(samsung_browser, "configured", lambda: False)
    client = FakeClient(lambda *args: pytest.fail("Samsung must not be contacted"))
    answer = run(client, value, engine)
    assert answer.status == SKIPPED and "free browser setup" in answer.reason and not client.asked


def test_unsupported_countries_do_not_spend_credit(solved):
    client = FakeClient(lambda *args: pytest.fail("unsupported country"))
    answer = run(client, "+12025550123", phone_accounts)
    assert answer.status == SKIPPED and not client.asked and not solved


def test_non_mobile_phone_ids_do_not_spend_credit(solved):
    client = FakeClient(lambda *args: pytest.fail("landline"))
    answer = run(client, "+8223123456", phone_accounts)
    assert answer.status == ERROR and "mobile" in answer.reason and not solved


# "BadRequest" is what Samsung actually answers for an unknown account at this step once the
# CAPTCHA is accepted (confirmed live 2026-12-24); the rest are kept defensively.
@pytest.mark.parametrize("code", ["BadRequest", "AccountNotFound", "UserNotFound", "AccountNotExist"])
def test_explicit_absence_stops_without_reading_options(solved, code):
    client = client_for(account=(400, {"error": {"code": code}}))
    assert run(client).status == NOT_REGISTERED
    assert client.asked[-1]["url"].endswith("/account")


@pytest.mark.parametrize("account", [
    (400, {"error": {"code": "RecaptchaBlocked"}}), (400, {"error": {"code": "RecaptchaRequired"}}),
    (400, {"error": {"code": "InvalidRequest"}}), (400, {}), (403, {"error": {"code": "AccountNotFound"}}),
    (429, {"error": {"code": "RateLimited"}}), (502, "<html>down</html>"),
    (200, {"status": "unknown"}), (200, []), (422, {"error": {"code": "NeedPersonalInformation"}}),
])
def test_captcha_rate_limits_and_unknown_answers_are_never_negative(solved, account):
    client = client_for(account=account)
    assert run(client).status == ERROR
    assert client.asked[-1]["url"].endswith("/account")


@pytest.mark.parametrize("code", ["RecaptchaBlocked", "RecaptchaRequired", "NewRecaptchaError"])
def test_captcha_messages_report_uncertainty_without_claiming_absence_or_retrying(solved, code):
    client = client_for(account=(400, {"error": {"code": code, "message": "private upstream details"}}))
    answer = run(client)
    assert answer.status == ERROR
    assert "HTTP 400" in answer.reason and "registration could not be determined" in answer.reason
    assert "private upstream details" not in answer.reason and "token" not in answer.reason
    if code in {"RecaptchaBlocked", "RecaptchaRequired"}:
        assert code in answer.reason
    else:
        assert code not in answer.reason
    assert ("additional interactive verification" in answer.reason) == (code == "RecaptchaRequired")
    assert len(solved) == 1 and client.asked[-1]["url"].endswith("/account")


def test_rate_limit_takes_precedence_over_a_captcha_error_body(solved):
    client = client_for(account=(429, {"error": {"code": "RecaptchaBlocked"}}))
    answer = run(client)
    assert answer.status == ERROR and "Rate limited" in answer.reason
    assert "RecaptchaBlocked" not in answer.reason and len(solved) == 1
    assert client.asked[-1]["url"].endswith("/account")


def test_completed_does_not_follow_the_ui_to_verification(solved):
    client = client_for(account=(200, {"status": "completed"}))
    answer = run(client)
    assert answer.status == REGISTERED and answer.details == {}
    assert client.asked[-1]["url"].endswith("/account")


def test_missing_phone_options_do_not_erase_known_registration(solved):
    for phones in [(200, {"phones": []}), (403, {}), (429, {}), (502, "down"), RequestError("offline")]:
        answer = run(client_for(phones=phones))
        assert answer.status == REGISTERED and not answer.details
        if phones != (200, {"phones": []}):
            assert answer.reason and "could not be read" in answer.reason


def test_only_masked_phone_hints_are_retained_without_duplicates(solved):
    phones = {"phones": [*PHONES["phones"], *PHONES["phones"], None, {},
                          {"phoneNumber": "+12025550123"}, {"phoneNumber": ["invalid"]},
                          {"phoneNumber": "***5678"}]}
    answer = run(client_for(phones=(200, phones)))
    assert answer.details == {"Phone (masked)": ["(61*) *89-**14 (US)", "***5678"]}
    saved = {"email": "test@example.com", "accounts": [{"id": "samsung", "name": "Samsung",
             "site": "account.samsung.com", "status": REGISTERED, "details": answer.details}]}
    assert not [entity for entity, _ in extract_entities(saved, "email_accounts") if entity.type == "phone"]


@pytest.mark.parametrize("report", [
    {"sms_sent": True}, {"data": {"emailSent": True}}, {"status": "code_sent"},
    {"resend_after": 30}, {"verification_id": "new-code"},
])
def test_unexpected_delivery_stops_the_flow(solved, report):
    client = client_for(account=(200, {"status": "in_progress", **report}))
    answer = run(client)
    assert answer.status == ERROR and "reported sending" in answer.reason
    assert client.asked[-1]["url"].endswith("/account")
    # The same guard applies to the otherwise optional phone response.
    answer = run(client_for(phones=(200, {**PHONES, **report})))
    assert answer.status == ERROR and "reported sending" in answer.reason


def test_page_change_or_failed_context_never_purchases_a_solve(solved):
    for body in ["<html>Just a moment</html>", '<script src="https://example.com/index.js"></script>']:
        client = FakeClient(lambda *args, b=body: _response(403, b))
        assert run(client).status == ERROR and not solved
    original = client_for().answer
    client = FakeClient(lambda method, url, body, form: _response(429, {}) if url.endswith("/contexts/reset-password")
                        else original(method, url, body, form))
    assert run(client).status == ERROR and not solved


def test_a_changed_site_key_loader_does_not_purchase_a_solve(solved):
    original = client_for().answer
    client = FakeClient(lambda method, url, body, form: _response(200, "unknown loader") if url.endswith(".js")
                        else original(method, url, body, form))
    assert run(client).status == ERROR and not solved


def test_solver_failure_stops_before_account_submission(monkeypatch, solved):
    async def unavailable(*args, **kwargs):
        raise CheckError("Anti-captcha could not solve the challenge (ERROR_ZERO_BALANCE)")
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v3", unavailable)
    client = client_for()
    answer = run(client)
    assert answer.status == ERROR and "ERROR_ZERO_BALANCE" in answer.reason
    assert client.asked[-1]["url"] == samsung_accounts.CHALLENGES


def test_both_checks_use_fresh_sessions_without_redirects_or_background_solves(monkeypatch, solved):
    sessions = []

    class Session(FakeClient):
        def __init__(self, **options):
            super().__init__(client_for().answer)
            sessions.append(options)

    patch_accounts(monkeypatch, "BrowserClient", Session)
    for engine, value in [(email_accounts, "test@example.com"), (phone_accounts, "+919876543210")]:
        [check] = engine.find_checks(["samsung"])
        assert check.steps and not check.self_test and not check.follow_redirects
        caller = Session()
        assert run(caller, value, engine).status == REGISTERED
        assert not caller.asked
        assert sessions[-1] == {"timeout": 15, "sticky": True, "direct": False, "follow_redirects": False,
                                    "impersonate": BROWSER}


def test_both_modules_remain_free_even_with_a_legacy_paid_key(client):
    from utils.config import update_env
    key = "dummy-anti-captcha-key-5678"
    try:
        update_env({"ANTICAPTCHA_API_KEY": key})
        assert anticaptcha_solver.configured()
        settings = client.get("/api/settings").json()
        fields = [f for m in settings["modules"] for f in m["fields"] if f["key"] == "ANTICAPTCHA_API_KEY"]
        assert len(fields) == 1 and fields[0]["display"] == "••••5678" and key not in json.dumps(settings)
        browser_fields = [f for m in settings["modules"] for f in m["fields"] if f["key"] == "SAMSUNG_BROWSER_BIN"]
        assert len(browser_fields) == 1
        modules = client.get("/api/modules").json()["modules"]
        for module in [m for m in modules if m["id"] in {"email_accounts", "phone_accounts"}]:
            assert module["ready"] and module["cost"] == "free" and "paid Anti-captcha" not in module["cost_note"]
    finally:
        update_env({"ANTICAPTCHA_API_KEY": None})


@pytest.mark.parametrize("engine,path,value", [
    (email_accounts, "/api/email-accounts/stream?email=test@example.com&checks=samsung", "test@example.com"),
    (phone_accounts, "/api/phone-accounts/stream?phone=%2B919876543210&checks=samsung", "9876543210"),
])
def test_both_stream_routes_expose_the_new_check(client, monkeypatch, solved, engine, path, value):
    sessions = []

    class Session(FakeClient):
        def __init__(self, **options):
            super().__init__(client_for().answer)
            sessions.append(self)

    patch_accounts(monkeypatch, "BrowserClient", Session)
    monkeypatch.setattr(phone_accounts, "BrowserClient", Session)
    response = client.get(path)
    assert response.status_code == 200
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    result = next(e["data"] for e in events if e["event_type"] == "site_result" and e["data"]["id"] == "samsung")
    assert result["status"] == REGISTERED and result["details"] == {"Phone (masked)": ["(61*) *89-**14 (US)"]}
    assert any(r["json"] == {"account": value} for session in sessions for r in session.asked)
