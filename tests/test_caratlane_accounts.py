"""Anonymous browser bootstrap must never submit a page-generated POST or OTP."""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from services import caratlane_accounts as caratlane, email_accounts, phone_accounts
from services.email_accounts import NOT_REGISTERED, REGISTERED, SKIPPED
from services.mailbox_service import CheckError


def payload(exists):
    return {"data": {"userExistence": {"status": {"code": True, "message": "Successfully fetched"},
        "is_exist": exists, "login_flag": {"email_otp": True, "mobile_otp": False, "password": True}}}}


@pytest.mark.parametrize("exists, expected", [(True, REGISTERED), (False, NOT_REGISTERED)])
def test_successful_boolean_answers(exists, expected):
    result = caratlane.classify(200, payload(exists))
    assert result.status == expected
    assert result.details == ({"Sign-in methods": ["Password", "Email code"]} if exists else {})


@pytest.mark.parametrize("status, data", [(403, payload(True)), (429, payload(False)),
    (200, {}), (200, []), (200, payload(None)), (200, payload("false")), (200, payload(0)),
    (200, {**payload(True), "errors": [{"message": "challenge"}]}),
    (200, {"data": {"userExistence": {"status": {"code": False}, "is_exist": False}}}),
    (200, {"data": {"userExistence": {"status": {"code": "true"}, "is_exist": True}}})])
def test_failures_and_incomplete_answers_are_unknown(status, data):
    with pytest.raises(CheckError):
        caratlane.classify(status, data)


class Route:
    def __init__(self, method, url, headers=None):
        self.request = SimpleNamespace(method=method, url=url, headers=headers or {})
        self.action = None

    async def abort(self):
        self.action = "abort"

    async def continue_(self):
        self.action = "continue"


def test_bootstrap_captures_headers_but_aborts_all_page_submissions():
    async def run():
        bootstrap = caratlane.Bootstrap()
        for method, url in [("POST", caratlane.LOOKUP), ("POST", caratlane.PAGE + "cg/auth/send_login_otp"),
                            ("POST", caratlane.PAGE + "cg/auth/login"), ("PUT", caratlane.PAGE)]:
            route = Route(method, url, {"authorization": "visitor-token", "x-authorization": "visitor-token",
                                       "cookie": "unrelated=value"})
            await bootstrap(route)
            assert route.action == "abort"
        assert bootstrap.ready.is_set() and "cookie" not in bootstrap.headers
        route = Route("GET", caratlane.PAGE)
        await bootstrap(route)
        assert route.action == "continue"
    asyncio.run(run())


@pytest.mark.parametrize("identifier, phone, variables", [
    ("jane+tag@example.com", False, {"email": "jane+tag@example.com"}),
    ("+12125550142", True, {"mobile": "2125550142", "isdCode": "1"}),
    ("+390212345678", True, {"mobile": "0212345678", "isdCode": "39"}),
])
def test_only_one_explicit_query_and_no_password_or_code_action(monkeypatch, identifier, phone, variables):
    sent = []
    closed = []

    class Page:
        async def route(self, pattern, guard):
            self.guard = guard

        async def goto(self, *args, **kwargs):
            await self.guard(Route("POST", caratlane.LOOKUP,
                {"authorization": "visitor-token", "x-authorization": "visitor-token"}))
            return SimpleNamespace(status=200)

    class Response:
        status = 200

        async def body(self):
            return json.dumps(payload(False)).encode()

    class Context:
        request = None

        def __init__(self):
            self.request = self

        async def new_page(self):
            return Page()

        async def post(self, url, **kwargs):
            sent.append((url, kwargs))
            return Response()

    @asynccontextmanager
    async def browser(executable):
        try:
            yield Context()
        finally:
            closed.append(True)

    monkeypatch.setattr(caratlane, "binary", lambda: "/fake/lightpanda")
    monkeypatch.setattr(caratlane, "_browser", browser)
    result = asyncio.run(caratlane.lookup(identifier, phone=phone))
    assert result.status == NOT_REGISTERED and closed == [True] and len(sent) == 1
    url, options = sent[0]
    assert url == caratlane.LOOKUP and options["max_redirects"] == 0
    assert options["data"] == {"query": caratlane.QUERY, "variables": variables}
    assert caratlane.QUERY.startswith("query ") and "mutation" not in caratlane.QUERY


def test_missing_browser_skips_without_starting_a_session(monkeypatch):
    monkeypatch.setattr(caratlane, "binary", lambda: None)
    assert asyncio.run(caratlane.lookup("jane@example.com")).status == SKIPPED


def test_both_checks_run_directly_and_do_not_self_test_browser_sessions():
    for engine, name in [(email_accounts, "caratlane"), (phone_accounts, "caratlane_phone")]:
        [check] = engine.find_checks([name])
        assert check.direct and not check.self_test and check.timeout == 75
