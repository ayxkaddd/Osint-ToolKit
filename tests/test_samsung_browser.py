"""Free Samsung policy: bounded attempts, no paid fallback, and safe classifications."""
import re
import asyncio
import json
from types import SimpleNamespace

import pytest

from services import anticaptcha_solver, email_accounts, phone_accounts, samsung_browser as samsung
from services.mailbox_service import CheckError
from services.samsung_accounts import Lookup, _VerificationSent


BASE = "/api/challenges/reset-password-entry/challenge"
ORIGIN = "https://account.samsung.com"


class Route:
    def __init__(self, path, body=None, method="POST", host="account.samsung.com", kind="fetch"):
        self.request = SimpleNamespace(url="https://" + host + path, method=method, post_data_json=body,
                                       resource_type=kind)
        self.allowed = self.aborted = False

    async def continue_(self):
        self.allowed = True

    async def abort(self):
        self.aborted = True


class Response:
    def __init__(self, path, status, data):
        self.url, self.status, self.data = ORIGIN + path, status, data

    async def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data

    async def body(self):
        return b"" if self.data is None else json.dumps(self.data).encode()


def test_native_bootstrap_and_account_are_allowed_but_verification_cannot_be_sent():
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            for path in ("/api/auths", "/api/contexts/reset-password", "/api/challenges/reset-password-entry"):
                route = Route(path)
                await flow.guard(route)
                assert route.allowed
            account = Route(BASE + "/account", {"account": "test@example.com"})
            await flow.guard(account)
            assert account.allowed
            for path in (BASE + "/phones", BASE + "/verifications", BASE + "/send-code", "/api/reset-password"):
                route = Route(path, {"phoneNumber": "12345"})
                await flow.guard(route)
                assert route.aborted
            wrong = Route(BASE + "/account", {"account": "someone-else@example.com"})
            await flow.guard(wrong)
            assert wrong.aborted
            paid = Route("/createTask", host="api.anti-captcha.com")
            await flow.guard(paid)
            assert paid.aborted
        finally:
            flow.close()
    asyncio.run(scenario())


def test_one_native_assessment_and_one_same_challenge_retry_are_permitted():
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            premature = Route("/api/captcha/assessment")
            await flow.guard(premature)
            assert premature.aborted
            await flow.guard(Route(BASE + "/account", {"account": flow.account}))
            await flow.observe(Response(BASE + "/account", 400, {"error": {"code": "RecaptchaRequired"}}))
            assert flow.interactive.is_set() and not flow.reply.done()
            assessment = Route("/api/captcha/assessment")
            await flow.guard(assessment)
            assert assessment.allowed
            await flow.observe(Response("/api/captcha/assessment", 204, None))
            extra = Route("/api/captcha/assessment")
            await flow.guard(extra)
            assert extra.aborted
            retry = Route(BASE + "/account", {"account": flow.account})
            await flow.guard(retry)
            assert retry.allowed
            await flow.observe(Response(BASE + "/account", 200, {"status": "in_progress"}))
            assert flow.reply.result().registered
            third = Route(BASE + "/account", {"account": flow.account})
            await flow.guard(third)
            assert third.aborted
            assert flow.reply.result().registered
            await flow.observe(Response(BASE + "/phones", 200, {"phones": [
                {"phoneNumber": "***1234", "countryCode": "US"}, {"phoneNumber": "+12025550123"}]}))
            assert flow.hints.result() == {"Phone (masked)": ["***1234 (US)"]}
        finally:
            flow.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("status,data,error", [
    (400, {"error": {"code": "RecaptchaBlocked"}}, samsung.Retryable),
    (429, {"error": {"code": "RecaptchaRequired"}}, samsung.RateLimited),
    (200, {"status": "unknown"}, CheckError),
    (400, {"error": {"code": "NewError", "message": "private details"}}, CheckError),
    (403, {"error": {"code": "AccountNotFound"}}, CheckError),
    (200, [], CheckError), (502, ValueError("private body"), samsung.Retryable),
])
def test_captcha_unknown_and_unreadable_responses_never_establish_absence(status, data, error):
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            await flow.guard(Route(BASE + "/account", {"account": flow.account}))
            await flow.observe(Response(BASE + "/account", status, data))
            with pytest.raises(error) as caught:
                flow.reply.result()
            assert "private" not in str(caught.value)
        finally:
            flow.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("code", sorted(samsung.ABSENT))
def test_only_explicit_absence_is_negative(code):
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            await flow.guard(Route(BASE + "/account", {"account": flow.account}))
            await flow.observe(Response(BASE + "/account", 400, {"error": {"code": code}}))
            assert flow.reply.result().registered is False
        finally:
            flow.close()
    asyncio.run(scenario())


def test_hint_failure_preserves_the_confirmed_account_and_delivery_flags_are_fatal():
    async def scenario():
        for phone_data, error in (({}, CheckError), ({"phones": [], "smsSent": True}, _VerificationSent)):
            flow = samsung.Flow("test@example.com")
            try:
                await flow.guard(Route(BASE + "/account", {"account": flow.account}))
                await flow.observe(Response(BASE + "/account", 200, {"status": "in_progress"}))
                await flow.observe(Response(BASE + "/phones", 200, phone_data))
                assert flow.reply.result().registered is True
                with pytest.raises(error):
                    flow.hints.result()
            finally:
                flow.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("status,data,error", [
    (400, {}, samsung.Retryable), (200, {"success": False}, samsung.Retryable),
    (200, {"smsSent": True}, _VerificationSent),
])
def test_rejected_or_delivery_reporting_assessments_stop_before_identifier_retry(status, data, error):
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            await flow.guard(Route(BASE + "/account", {"account": flow.account}))
            await flow.observe(Response(BASE + "/account", 400, {"error": {"code": "RecaptchaRequired"}}))
            await flow.observe(Response("/api/captcha/assessment", status, data))
            with pytest.raises(error):
                flow.reply.result()
            retry = Route(BASE + "/account", {"account": flow.account})
            await flow.guard(retry)
            assert retry.aborted
        finally:
            flow.close()
    asyncio.run(scenario())


def test_retry_uses_distinct_pinned_proxies_and_has_no_paid_fallback(monkeypatch):
    asked = []
    async def options(runtime):
        return ["http://user:secret@one:8080", "http://user:secret@two:8080"]
    async def attempt(account, proxy, runtime):
        asked.append(proxy)
        if len(asked) == 1:
            raise samsung.Retryable("blocked")
        return Lookup(True, {"Phone (masked)": ["***1234"]})
    async def paid(*args, **kwargs):
        pytest.fail("No paid solver may be called")
    monkeypatch.setattr(samsung, "candidates", options)
    monkeypatch.setattr(samsung, "_attempt", attempt)
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v3", paid)
    monkeypatch.setattr(anticaptcha_solver, "solve_recaptcha_v2", paid)
    result = asyncio.run(samsung.lookup("test@example.com"))
    assert result.details == {"Phone (masked)": ["***1234"]}
    assert len(asked) == len(set(asked)) == 2


def test_exhausted_attempts_are_unknown_and_secrets_are_not_in_the_error(monkeypatch):
    calls = []
    async def options(runtime):
        return ["http://user:secret@one:8080", "http://user:secret@two:8080"]
    async def attempt(account, proxy, runtime):
        calls.append(proxy)
        raise samsung.Retryable("private upstream response")
    monkeypatch.setattr(samsung, "candidates", options)
    monkeypatch.setattr(samsung, "_attempt", attempt)
    with pytest.raises(CheckError, match="registration is unknown") as caught:
        asyncio.run(samsung.lookup("test@example.com"))
    assert len(calls) == 2
    assert all(value not in str(caught.value) for value in ("secret", "private", "test@example.com"))


def test_rate_limit_stops_retries_and_cools_down_later_lookups(monkeypatch):
    calls = []
    async def options(runtime):
        return ["http://one:8080", "http://two:8080"]
    async def attempt(*args):
        calls.append(True)
        raise samsung.RateLimited("limited")
    monkeypatch.setattr(samsung, "candidates", options)
    monkeypatch.setattr(samsung, "_attempt", attempt)
    async def scenario():
        for _ in range(2):
            with pytest.raises(samsung.RateLimited):
                await samsung.lookup("test@example.com")
    asyncio.run(scenario())
    assert len(calls) == 1


def test_a_rate_limit_is_forgotten_when_the_proxies_change(monkeypatch):
    saved = ["http://one:8080"]
    monkeypatch.setattr(samsung, "saved_proxies", lambda: list(saved))
    runtime = samsung.Runtime()
    runtime.limit()
    assert runtime.limited()
    saved[:] = ["http://two:8080"]
    assert not runtime.limited()


@pytest.mark.parametrize("saved, sessions", [
    ("http://one:8080", False),
    ("http://user-country-us-session-ab12cd34:secret@one:8080", True),
])
def test_one_saved_proxy_gets_every_attempt_and_the_next_lookup_still_runs(monkeypatch, saved, sessions):
    asked = []

    async def healthy(proxy):
        return True

    async def attempt(account, proxy, runtime):
        asked.append(proxy)
        raise samsung.Retryable("blocked")
    monkeypatch.setattr(samsung, "saved_proxies", lambda: [saved])
    monkeypatch.setattr(samsung, "_healthy", healthy)
    monkeypatch.setattr(samsung, "_attempt", attempt)

    async def scenario():
        for _ in range(2):
            with pytest.raises(CheckError, match="after 3 free browser attempt"):
                await samsung.lookup("test@example.com")
    asyncio.run(scenario())
    assert len(asked) == 6
    if not sessions:
        assert set(asked) == {saved}
        return
    # the saved session first; in the next lookup, just after it failed, a new one first
    assert asked[0] == saved and asked[3] != saved and asked[4] == saved and len(set(asked)) == 5
    shape = re.compile(r"http://user-country-us-session-[a-z0-9]{8}:secret@one:8080")
    assert all(shape.fullmatch(proxy) for proxy in asked)


@pytest.mark.parametrize("proxy", ["http://one:8080", "http://user:pass@one:8080", "socks5://session-host:1080"])
def test_a_proxy_without_a_session_in_its_login_is_left_as_it_is(proxy):
    assert samsung.new_session(proxy) == proxy


def test_saved_proxies_never_fall_back_to_direct_and_failed_proxies_only_go_last(monkeypatch):
    proxies = ["http://one:8080", "http://two:8080"]
    monkeypatch.setattr(samsung, "saved_proxies", lambda: proxies)
    async def unhealthy(proxy):
        return False
    monkeypatch.setattr(samsung, "_healthy", unhealthy)
    async def scenario():
        runtime = samsung.Runtime()
        with pytest.raises(samsung.Retryable, match="no direct fallback"):
            await samsung.candidates(runtime)
        assert set(runtime.cooldowns) == set(proxies)
        # changed or not, they are asked again
        async def back(proxy):
            return proxy == proxies[1]
        monkeypatch.setattr(samsung, "_healthy", back)
        assert set(await samsung.candidates(runtime)) == {proxies[1]}
        # one that failed lately goes after the others
        async def healthy(proxy):
            return True
        monkeypatch.setattr(samsung, "_healthy", healthy)
        runtime.cooldowns = {proxies[0]: samsung.time.monotonic() + 100}
        assert (await samsung.candidates(runtime))[:2] == [proxies[1], proxies[0]]
    asyncio.run(scenario())


def test_dead_proxies_do_not_hold_up_a_lookup_and_the_last_good_one_goes_first(monkeypatch):
    proxies = [f"http://proxy{i}:8080" for i in range(5)]
    monkeypatch.setattr(samsung, "saved_proxies", lambda: proxies)
    stopped = []

    async def healthy(proxy):
        if proxy in proxies[:2]:
            try:
                await asyncio.sleep(30)
            finally:
                stopped.append(proxy)
        await asyncio.sleep(0.02 if proxy == proxies[4] else 0)
        return True

    monkeypatch.setattr(samsung, "_healthy", healthy)

    async def scenario():
        runtime = samsung.Runtime(last_success=proxies[4])
        good = await asyncio.wait_for(samsung.candidates(runtime), timeout=5)
        assert good[0] == proxies[4] and sorted(good) == proxies[2:]
        assert sorted(stopped) == proxies[:2] and not runtime.cooldowns
    asyncio.run(scenario())


def test_a_lookup_gives_up_in_time_and_waiting_for_another_does_not_count(monkeypatch):
    async def options(runtime):
        return [None]

    async def attempt(account, proxy, runtime):
        await asyncio.sleep(0.3 if account != "stuck@example.com" else 30)
        return Lookup(True)

    monkeypatch.setattr(samsung, "candidates", options)
    monkeypatch.setattr(samsung, "_attempt", attempt)
    monkeypatch.setattr(samsung, "TOTAL_SECONDS", 0.5)

    async def scenario():
        both = await asyncio.gather(samsung.lookup("one@example.com"), samsung.lookup("two@example.com"))
        assert all(answer.registered for answer in both)
        with pytest.raises(CheckError, match="timed out; registration is unknown"):
            await samsung.lookup("stuck@example.com")
    asyncio.run(scenario())


def test_samsungs_pictures_are_not_loaded_but_the_captchas_are():
    async def scenario():
        flow = samsung.Flow("test@example.com")
        try:
            for host, kind, loaded in (("account.samsung.com", "image", False), ("images.samsung.com", "font", False),
                                       ("account.samsung.com", "script", True), ("www.recaptcha.net", "image", True)):
                route = Route("/x", method="GET", host=host, kind=kind)
                await flow.guard(route)
                assert (route.allowed, route.aborted) == (loaded, not loaded)
        finally:
            flow.close()
    asyncio.run(scenario())


def test_malformed_saved_proxy_list_does_not_trigger_a_direct_lookup(monkeypatch, tmp_path):
    path = tmp_path / "proxies.txt"
    path.write_text("not a proxy\nhttp://host:bad-port\n", encoding="utf-8")
    monkeypatch.setattr(samsung, "PROXY_FILE", path)
    with pytest.raises(CheckError, match="no direct fallback"):
        samsung.saved_proxies()


def test_audio_download_href_can_be_read_from_a_hidden_link_but_not_a_hidden_iframe():
    class Locator:
        async def is_visible(self):
            return False
        async def count(self):
            return 1
    link = Locator()
    class Frame:
        url = "https://www.recaptcha.net/recaptcha/enterprise/bframe"
        def __init__(self, visible):
            self.visible = visible
        async def frame_element(self):
            async def is_visible():
                return self.visible
            return SimpleNamespace(is_visible=is_visible)
        def locator(self, selector):
            assert self.visible, "hidden frames must be skipped entirely"
            return link
    async def scenario():
        page = SimpleNamespace(frames=[Frame(False), Frame(True)])
        assert await samsung._captcha_frame(page, ".download") is None
        assert await samsung._captcha_frame(page, ".download", visible=False) is link
    asyncio.run(scenario())


def test_protocol_errors_and_delivery_reports_do_not_retry_other_proxies(monkeypatch):
    calls = []
    async def options(runtime):
        return ["http://one:8080", "http://two:8080"]
    async def attempt(*args):
        calls.append(True)
        raise _VerificationSent("unexpected send")
    monkeypatch.setattr(samsung, "candidates", options)
    monkeypatch.setattr(samsung, "_attempt", attempt)
    with pytest.raises(_VerificationSent):
        asyncio.run(samsung.lookup("test@example.com"))
    assert len(calls) == 1


def test_audio_waits_for_hidden_download_link_without_reopening_the_challenge(monkeypatch):
    state = {"opened": False, "pending": 0, "open_calls": 0, "filled": None}
    flow = None

    class Open:
        async def click(self):
            assert not state["opened"], "an open challenge must not be clicked again"
            state["opened"] = True
            state["open_calls"] += 1

    class Download:
        async def get_attribute(self, name):
            if not state["opened"] or state["pending"] < 1:
                state["pending"] += bool(state["opened"])
                return None  # The audio link arrives after the UI changes.
            return "https://www.recaptcha.net/recaptcha/enterprise/payload/audio.mp3"

    class Reload:
        async def click(self):
            pytest.fail("Do not reload while waiting for the first audio clip")

    class Input:
        async def fill(self, text):
            state["filled"] = text

    class Verify:
        async def click(self):
            assert state["filled"] == "recognised words"
            flow.reply.set_result(Lookup(True))

    async def element(page, selector, *, visible=True):
        if selector == ".rc-audiochallenge-tdownload-link":
            assert not visible, "a download href may be visually hidden"
            return Download()
        if selector == "#recaptcha-audio-button":
            return Open()
        if selector == "#recaptcha-reload-button":
            return Reload()
        if selector == "#audio-response":
            return Input() if state["opened"] and state["pending"] else None
        if selector == "#recaptcha-verify-button":
            return Verify()
        return None

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["proxy"] == "http://proxy:8080" and not kwargs["trust_env"]
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def get(self, url):
            assert url.startswith("https://www.recaptcha.net/recaptcha/")
            return SimpleNamespace(status_code=200, content=b"audio" * 100)

    async def model(runtime):
        return object()

    monkeypatch.setattr(samsung, "_captcha_frame", element)
    monkeypatch.setattr(samsung, "_speech_model", model)
    monkeypatch.setattr(samsung, "_transcribe", lambda *args: "recognised words")
    monkeypatch.setattr(samsung.httpx, "AsyncClient", Client)

    async def scenario():
        nonlocal flow
        flow = samsung.Flow("test@example.com")
        try:
            await samsung._audio(SimpleNamespace(frames=[]), "http://proxy:8080", flow, samsung.Runtime())
            assert flow.reply.result().registered and state["open_calls"] == 1
        finally:
            flow.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("engine,account", [(email_accounts, "test@example.com"), (phone_accounts, "+919876543210")])
def test_email_and_phone_wrappers_work_without_a_paid_key(monkeypatch, engine, account):
    calls = []
    monkeypatch.setattr(samsung, "configured", lambda: True)
    monkeypatch.setattr(anticaptcha_solver, "configured", lambda: False)
    async def free(value, http):
        calls.append(value)
        return Lookup(True, {"Phone (masked)": ["***1234"]})
    monkeypatch.setattr(samsung, "lookup", free)
    answer = asyncio.run(engine.samsung(account, None))
    assert answer.status == email_accounts.REGISTERED and answer.details == {"Phone (masked)": ["***1234"]}
    assert calls == ["9876543210" if engine is phone_accounts else account]
