"""Paid solver protocol without purchasing tasks or using a real key."""
import asyncio

import httpx
import pytest

from services import anticaptcha_solver
from services.mailbox_service import CheckError

KEY = "test-anticaptcha-secret"


@pytest.fixture
def solver(monkeypatch):
    monkeypatch.setattr(anticaptcha_solver, "get_setting", lambda key: KEY)
    monkeypatch.setattr(anticaptcha_solver, "POLL_INTERVAL", 0)
    original = httpx.AsyncClient
    requests, clients = [], []

    def install(handler):
        async def route(request):
            requests.append(request)
            return handler(request)

        def client(**kwargs):
            assert kwargs == {"timeout": 20, "trust_env": False, "follow_redirects": False}
            instance = original(transport=httpx.MockTransport(route), **kwargs)
            clients.append(instance)
            return instance

        monkeypatch.setattr(anticaptcha_solver.httpx, "AsyncClient", client)
        return requests, clients

    return install


def solve():
    return asyncio.run(anticaptcha_solver.solve_recaptcha_v3(
        "https://account.samsung.com/iam/sign-in/password", "public-site-key", "VERIFY_ID",
        enterprise=True, api_domain="www.recaptcha.net"))


def test_enterprise_task_is_polled_and_retains_its_browser_metadata(solver):
    import json
    responses = iter([
        {"errorId": 0, "taskId": 123}, {"errorId": 0, "status": "processing"},
        {"errorId": 0, "status": "ready", "solution": {
            "gRecaptchaResponse": "single-use-token", "userAgent": "Mozilla/5.0 Chrome/145.0.0.0 Safari/537.36"}},
    ])
    requests, clients = solver(lambda request: httpx.Response(200, json=next(responses)))
    solution = solve()
    assert solution.token == "single-use-token"
    assert solution.user_agent == "Mozilla/5.0 Chrome/145.0.0.0 Safari/537.36"
    assert solution.token not in repr(solution)
    bodies = [json.loads(r.content) for r in requests]
    assert bodies == [
        {"clientKey": KEY, "task": {
            "type": "RecaptchaV3TaskProxyless", "websiteURL": "https://account.samsung.com/iam/sign-in/password",
            "websiteKey": "public-site-key", "minScore": 0.9, "pageAction": "VERIFY_ID",
            "isEnterprise": True, "apiDomain": "www.recaptcha.net",
        }},
        {"clientKey": KEY, "taskId": 123}, {"clientKey": KEY, "taskId": 123},
    ]
    assert [r.url.path for r in requests] == ["/createTask", "/getTaskResult", "/getTaskResult"]
    assert all(r.url.host == "api.anti-captcha.com" for r in requests)
    assert all(c.is_closed for c in clients)


@pytest.mark.parametrize("metadata", [{}, {"userAgent": None}, {"userAgent": ""}, {"userAgent": "  "}])
def test_missing_browser_metadata_is_optional(solver, metadata):
    responses = iter([
        {"errorId": 0, "taskId": 123},
        {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "single-use-token", **metadata}},
    ])
    solver(lambda request: httpx.Response(200, json=next(responses)))
    solution = solve()
    assert solution.token == "single-use-token" and solution.user_agent is None


@pytest.mark.parametrize("enterprise,task_type", [
    (True, "RecaptchaV2EnterpriseTaskProxyless"), (False, "RecaptchaV2TaskProxyless"),
])
def test_interactive_task_uses_its_own_type_without_score_or_account_parameters(solver, enterprise, task_type):
    import json
    responses = iter([
        {"errorId": 0, "taskId": 456},
        {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "interactive-token", "userAgent": "worker"}},
    ])
    requests, _ = solver(lambda request: httpx.Response(200, json=next(responses)))
    solution = asyncio.run(anticaptcha_solver.solve_recaptcha_v2(
        "https://account.samsung.com/iam/sign-in/password", "interactive-key",
        enterprise=enterprise, api_domain="www.recaptcha.net"))
    assert solution.token == "interactive-token" and solution.user_agent == "worker"
    assert json.loads(requests[0].content) == {"clientKey": KEY, "task": {
        "type": task_type, "websiteURL": "https://account.samsung.com/iam/sign-in/password",
        "websiteKey": "interactive-key", "apiDomain": "www.recaptcha.net",
    }}
    assert len(requests) == 2


@pytest.mark.parametrize("data", [
    {"errorId": 1, "errorCode": "ERROR_ZERO_BALANCE", "errorDescription": KEY},
    {"errorId": 1, "errorCode": "ERROR_KEY_DOES_NOT_EXIST", "errorDescription": KEY},
    {"errorId": 0}, {"errorId": 0, "taskId": True}, {"errorId": 0, "taskId": -1},
    {"errorId": False, "taskId": 1}, [], {},
])
def test_bad_creation_never_retries_or_exposes_the_key(solver, data):
    requests, _ = solver(lambda request: httpx.Response(200, json=data))
    with pytest.raises(CheckError) as error:
        solve()
    assert KEY not in str(error.value)
    assert len(requests) == 1
    if isinstance(data, dict) and data.get("errorCode"):
        assert data["errorCode"] in str(error.value)


@pytest.mark.parametrize("result", [
    {"errorId": 1, "errorCode": "ERROR_CAPTCHA_UNSOLVABLE", "errorDescription": KEY},
    {"errorId": 0, "status": "ready", "solution": {}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": " "}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": 1}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "bad\r\ntoken"}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "token with spaces"}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "token", "userAgent": 123}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "token", "userAgent": "bad\r\nheader: x"}},
    {"errorId": 0, "status": "ready", "solution": {"gRecaptchaResponse": "token", "userAgent": "x" * 1025}},
    {"errorId": 0, "status": "unknown"},
])
def test_bad_results_do_not_purchase_another_task(solver, result):
    def route(request):
        return httpx.Response(200, json={"errorId": 0, "taskId": 12} if request.url.path == "/createTask" else result)
    requests, _ = solver(route)
    with pytest.raises(CheckError) as error:
        solve()
    assert KEY not in str(error.value)
    assert len(requests) == 2


@pytest.mark.parametrize("failure", ["timeout", "html", "redirect", "ratelimit"])
def test_transport_and_http_failures_are_clear_and_not_retried(solver, failure):
    def route(request):
        if failure == "timeout":
            raise httpx.ReadTimeout(KEY, request=request)
        if failure == "html":
            return httpx.Response(200, text="<html>not JSON</html>")
        return httpx.Response(302 if failure == "redirect" else 429, headers={"Location": "https://example.com"})
    requests, clients = solver(route)
    with pytest.raises(CheckError) as error:
        solve()
    assert KEY not in str(error.value)
    assert len(requests) == 1 and all(c.is_closed for c in clients)


def test_missing_key_never_contacts_solver(monkeypatch, solver):
    requests, _ = solver(lambda request: pytest.fail("must not purchase a task"))
    monkeypatch.setattr(anticaptcha_solver, "get_setting", lambda key: "  ")
    assert not anticaptcha_solver.configured()
    with pytest.raises(CheckError, match="API key"):
        solve()
    assert not requests


def test_polling_has_a_deadline_and_releases_the_client(monkeypatch, solver):
    def route(request):
        data = {"errorId": 0, "taskId": 12} if request.url.path == "/createTask" else {
            "errorId": 0, "status": "processing"}
        return httpx.Response(200, json=data)
    requests, clients = solver(route)
    monkeypatch.setattr(anticaptcha_solver, "SOLVE_TIMEOUT", 0.03)
    monkeypatch.setattr(anticaptcha_solver, "POLL_INTERVAL", 0.01)
    with pytest.raises(CheckError, match="timed out"):
        solve()
    assert len([r for r in requests if r.url.path == "/createTask"]) == 1
    assert all(c.is_closed for c in clients)


def test_cancellation_releases_the_client_without_starting_another_task(monkeypatch, solver):
    requests, clients = solver(lambda request: httpx.Response(200, json={"errorId": 0, "taskId": 12}))
    monkeypatch.setattr(anticaptcha_solver, "POLL_INTERVAL", 10)

    async def cancel():
        task = asyncio.create_task(anticaptcha_solver.solve_recaptcha_v3("https://example.com", "site", "action"))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel())
    assert len(requests) == 1 and all(c.is_closed for c in clients)
