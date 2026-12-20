"""Native browser lookup is bounded to identifier/CAPTCHA requests, never login or OTP."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services import email_accounts, phone_accounts, snapchat_accounts as snapchat
from services.email_accounts import NOT_REGISTERED, REGISTERED, SKIPPED, Answer
from services.mailbox_service import CheckError

PHONE = "+13125550142"
EMAIL = "jane@example.com"


def _integer(value):
    result = bytearray()
    while value > 127:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def _message(fields):
    result = b""
    for key, value in fields.items():
        result += _integer((key << 3) | (2 if isinstance(value, bytes) else 0))
        result += _integer(len(value)) + value if isinstance(value, bytes) else _integer(value)
    return result


def _frame(fields):
    message = _message(fields)
    return b"\x00" + len(message).to_bytes(4, "big") + message


MISSING = _frame({1: 11})
FOUND = _frame({1: 2, 7: _message({2: b""})})
CAPTCHA = _frame({1: 2, 7: _message({12: b"native-captcha-options"})})
IDENTIFIER = _frame({4: PHONE.encode(), 8: b"native-attestation", 10: b"native-client-info"})
EMAIL_IDENTIFIER = _frame({3: EMAIL.encode(), 8: b"native-attestation", 10: b"native-client-info"})
CAPTCHA_ANSWER = _frame({6: _message({13: _message({1: b"native-captcha-token"})}), 8: b"native-attestation"})


class Route:
    def __init__(self, body=IDENTIFIER, response=FOUND, *, method="POST", url=snapchat.LOOKUP, status=200):
        self.request = SimpleNamespace(method=method, url=url, post_data_buffer=body)
        self.actions = []
        self.response = SimpleNamespace(status=status, headers={}, body=AsyncMock(return_value=response))

    async def fetch(self, **kwargs):
        self.actions.append(("fetch", kwargs))
        return self.response

    async def fulfill(self, **kwargs):
        self.actions.append(("fulfill", kwargs))

    async def abort(self):
        self.actions.append(("abort", {}))

    async def continue_(self):
        self.actions.append(("continue", {}))


@pytest.mark.parametrize("body, expected", [(FOUND, REGISTERED), (MISSING, NOT_REGISTERED)])
def test_explicit_native_response_is_classified_and_withheld_from_the_ui(body, expected):
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        route = Route(response=body)
        await guard(route)
        result = await guard.reply
        assert result.status == expected and not result.details
        assert [action for action, _ in route.actions] == ["fetch", "abort"]
        assert route.actions[0][1] == {"max_redirects": 0, "max_retries": 0, "timeout": 20000}
    asyncio.run(run())


def test_only_the_native_captcha_response_can_be_continued_before_the_final_result():
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        first = Route(response=CAPTCHA)
        await guard(first)
        assert not guard.reply.done() and guard.captcha_pending
        assert [a for a, _ in first.actions] == ["fetch", "fulfill"]
        second = Route(body=CAPTCHA_ANSWER, response=FOUND)
        await guard(second)
        assert (await guard.reply).status == REGISTERED and guard.captcha_answers == 1
        assert [a for a, _ in second.actions] == ["fetch", "abort"]
    asyncio.run(run())


@pytest.mark.parametrize("body, expected", [(FOUND, REGISTERED), (MISSING, NOT_REGISTERED)])
def test_email_guard_accepts_only_the_email_identifier_and_withholds_final_response(body, expected):
    async def run():
        guard = snapchat._Guard(EMAIL, "", email=True)
        route = Route(body=EMAIL_IDENTIFIER, response=body)
        await guard(route)
        assert (await guard.reply).status == expected
        assert [action for action, _ in route.actions] == ["fetch", "abort"]
    asyncio.run(run())


@pytest.mark.parametrize("fields", [{2: EMAIL.encode()}, {4: EMAIL.encode()},
    {3: b"someone-else@example.com"}, {3: EMAIL.encode(), 4: PHONE.encode()},
    {3: EMAIL.encode(), 6: _message({1: b"password"})}])
def test_email_mode_blocks_username_phone_wrong_target_and_password_payloads(fields):
    async def run():
        guard = snapchat._Guard(EMAIL, "", email=True)
        route = Route(body=_frame(fields))
        await guard(route)
        with pytest.raises(CheckError):
            await guard.reply
        assert [action for action, _ in route.actions] == ["abort"]
    asyncio.run(run())


def test_email_uses_the_same_bounded_native_captcha_continuation():
    async def run():
        guard = snapchat._Guard(EMAIL, "", email=True)
        await guard(Route(body=EMAIL_IDENTIFIER, response=CAPTCHA))
        assert guard.captcha_pending and not guard.reply.done()
        final = Route(body=CAPTCHA_ANSWER, response=FOUND)
        await guard(final)
        assert (await guard.reply).status == REGISTERED and guard.captcha_answers == 1
        assert final.actions[-1][0] == "abort"
    asyncio.run(run())


def test_email_bootstrap_works_without_an_alternate_identifier_and_cannot_leak_email():
    async def run():
        guard = snapchat._Guard(EMAIL, "", email=True)
        endpoint = next(iter(snapchat.INITIAL))
        blocked = Route(url=endpoint, body=EMAIL.encode())
        await guard(blocked)
        assert blocked.actions[0][0] == "abort"
        allowed = Route(url=endpoint, body=b"anonymous-initialization")
        await guard(allowed)
        assert allowed.actions[0][0] == "continue"
        guard.reply.cancel()
    asyncio.run(run())


@pytest.mark.parametrize("fields", [
    {4: b"+12125550100"}, {4: PHONE.encode(), 6: _message({1: b"password"})},
    {4: PHONE.encode(), 13: b"delivery-selection"}, {3: b"different-identifier"},
])
def test_invalid_or_non_identifier_first_submission_never_reaches_snapchat(fields):
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        route = Route(body=_frame(fields))
        await guard(route)
        with pytest.raises(CheckError):
            await guard.reply
        assert [a for a, _ in route.actions] == ["abort"]
    asyncio.run(run())


@pytest.mark.parametrize("fields", [
    {6: _message({1: b"password"})}, {6: _message({2: b"123456"})},
    {6: _message({13: _message({1: b""})})}, {4: PHONE.encode()},
    {6: _message({13: _message({1: b"captcha"}), 2: b"otp"})},
])
def test_password_otp_repeat_identifier_and_ambiguous_answers_are_blocked(fields):
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        await guard(Route(response=CAPTCHA))
        route = Route(body=_frame(fields))
        await guard(route)
        with pytest.raises(CheckError):
            await guard.reply
        assert [a for a, _ in route.actions] == ["abort"]
    asyncio.run(run())


def test_captcha_retries_are_bounded_and_never_report_no_account():
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        await guard(Route(response=CAPTCHA))
        await guard(Route(body=CAPTCHA_ANSWER, response=CAPTCHA))
        last = Route(body=CAPTCHA_ANSWER, response=CAPTCHA)
        await guard(last)
        with pytest.raises(CheckError, match="requires CAPTCHA"):
            await guard.reply
        assert guard.captcha_answers == 2 and last.actions[-1][0] == "abort"
        extra = Route(body=CAPTCHA_ANSWER)
        await guard(extra)
        assert [a for a, _ in extra.actions] == ["abort"]
    asyncio.run(run())


def test_unrelated_mutations_and_identifier_bearing_bootstrap_requests_are_blocked():
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        for url in ("https://accounts.snapchat.com/send-code", "https://unknown.example/lookup"):
            route = Route(url=url)
            await guard(route)
            assert [a for a, _ in route.actions] == ["abort"]
        endpoint = next(iter(snapchat.INITIAL))
        leaking = Route(url=endpoint, body=PHONE.encode())
        await guard(leaking)
        assert leaking.actions[0][0] == "abort"
        for expected in ("continue", "abort"):
            route = Route(url=endpoint, body=b"anonymous-initialization")
            await guard(route)
            assert route.actions[0][0] == expected
        guard.reply.cancel()
    asyncio.run(run())


@pytest.mark.parametrize("fields", [{1: 2, 7: _message({12: b"captcha"})}, {1: 2, 7: _message({3: b"other"})},
    {1: 11, 7: _message({2: b""})}, {1: 0}, {1: 10}])
def test_additional_verification_rate_limits_and_conflicts_are_unknown(fields):
    with pytest.raises(CheckError):
        snapchat._classify(fields)


@pytest.mark.parametrize("body", [b"", b"\x00\x00", b"\x00\x00\x00\x00\xffx", b"\x01\x00\x00\x00\x00",
    FOUND + FOUND, b"\x00\x00\x00\x00\x04\x08\x0b\x08\x0b", b"x" * (snapchat.MAX_BYTES + 1),
    MISSING + b"\x80\x00\x00\x00\x0fgrpc-status: 7\r"])
def test_malformed_compressed_repeated_and_failed_grpc_frames_are_rejected(body):
    with pytest.raises(ValueError):
        snapchat._grpc(body)


def test_browser_check_requires_enablement_and_preserves_phone_country(monkeypatch):
    browser = AsyncMock(return_value=Answer(REGISTERED))
    monkeypatch.setattr(snapchat, "_browser_lookup", browser)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "false")
    assert asyncio.run(snapchat.lookup(PHONE, None)).status == SKIPPED
    browser.assert_not_awaited()
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "true")
    assert asyncio.run(snapchat.lookup(PHONE, None)).status == REGISTERED
    browser.assert_awaited_once_with(PHONE, "US", "3125550142")


def test_browser_lookups_are_serialized(monkeypatch):
    events = []

    async def browser(phone, region, national):
        events.append("start")
        await asyncio.sleep(.01)
        events.append("end")
        return SimpleNamespace(status=REGISTERED)

    monkeypatch.setattr(snapchat, "_browser_lookup", browser)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "true")

    async def run():
        await asyncio.gather(snapchat.lookup(PHONE, None), snapchat.lookup(PHONE, None))
    asyncio.run(run())
    assert events == ["start", "end", "start", "end"]


def test_email_and_phone_use_the_same_setting_and_serial_browser_queue(monkeypatch):
    events = []

    async def browser(identifier, region, national, *, email=False):
        events.append(("start", identifier, email))
        await asyncio.sleep(.01)
        events.append(("end", identifier, email))
        return Answer(REGISTERED)

    monkeypatch.setattr(snapchat, "_browser_lookup", browser)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "true")

    async def run():
        [check] = email_accounts.find_checks(["snapchat_browser"])
        phone, email = await asyncio.gather(snapchat.lookup(PHONE, None),
            email_accounts._ask(check, " Jane@Example.com ", None))
        assert phone.status == email.status == REGISTERED
    asyncio.run(run())
    assert events == [("start", PHONE, False), ("end", PHONE, False),
                      ("start", EMAIL, True), ("end", EMAIL, True)]


def test_invalid_email_never_opens_a_browser(monkeypatch):
    browser = AsyncMock()
    monkeypatch.setattr(snapchat, "_browser_lookup", browser)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "true")
    with pytest.raises(CheckError, match="valid email"):
        asyncio.run(snapchat.lookup_email("a-username", None))
    browser.assert_not_awaited()


def test_shared_switch_also_disables_email_without_opening_a_browser(monkeypatch):
    browser = AsyncMock()
    monkeypatch.setattr(snapchat, "_browser_lookup", browser)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "false")
    assert asyncio.run(snapchat.lookup_email(EMAIL, None)).status == SKIPPED
    browser.assert_not_awaited()


def test_missing_browser_dependency_is_not_an_absent_account(monkeypatch):
    async def missing(*args):
        raise ImportError

    monkeypatch.setattr(snapchat, "_browser_lookup", missing)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: "true")
    assert asyncio.run(snapchat.lookup(PHONE, None)).status == SKIPPED


def test_snapchat_avoids_background_self_tests_and_uses_a_bounded_browser_timeout():
    [check] = phone_accounts.find_checks(["snapchat"])
    assert check.direct and not check.self_test and check.timeout == 90
    [email] = email_accounts.find_checks(["snapchat_browser"])
    assert email.direct and not email.self_test and email.timeout == 90
    assert email.run is not email_accounts.find_checks(["snapchat"])[0].run


@pytest.mark.parametrize("status", [403, 429, 503])
def test_http_error_cannot_be_a_positive_or_negative_match(status):
    async def run():
        guard = snapchat._Guard(PHONE, "3125550142")
        route = Route(status=status, response=MISSING)
        await guard(route)
        with pytest.raises(CheckError):
            await guard.reply
        assert route.actions[-1][0] == "abort"
    asyncio.run(run())


@pytest.mark.parametrize("email", [False, True])
def test_cancelled_lookup_closes_its_browser(monkeypatch, tmp_path, email):
    api = pytest.importorskip("playwright.async_api")
    binary = tmp_path / "chrome"
    binary.touch()
    locator = SimpleNamespace(click=AsyncMock(), fill=AsyncMock(), select_option=AsyncMock(),
                              is_visible=AsyncMock(return_value=False))
    locator.first = locator
    page = SimpleNamespace(set_default_timeout=lambda n: None,
        goto=AsyncMock(return_value=SimpleNamespace(status=200)), wait_for_load_state=AsyncMock(),
        get_by_role=lambda *a, **k: locator, get_by_text=lambda *a, **k: locator, locator=lambda *a: locator)
    context = SimpleNamespace(new_page=AsyncMock(return_value=page), route=AsyncMock())
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context), close=AsyncMock())
    chromium = SimpleNamespace(launch=AsyncMock(return_value=browser), executable_path=str(binary))
    manager = AsyncMock()
    manager.__aenter__.return_value = SimpleNamespace(chromium=chromium)
    monkeypatch.setattr(api, "async_playwright", lambda: manager)
    monkeypatch.setattr(snapchat, "get_setting", lambda key: str(binary) if key == "SNAPCHAT_BROWSER_BIN" else None)

    async def run():
        with pytest.raises(asyncio.TimeoutError):
            if email:
                await asyncio.wait_for(snapchat._browser_lookup(EMAIL, "", "", email=True), timeout=.02)
            else:
                await asyncio.wait_for(snapchat._browser_lookup(PHONE, "US", "3125550142"), timeout=.02)
    asyncio.run(run())
    browser.close.assert_awaited_once()
    assert chromium.launch.call_args.kwargs["headless"] is True
    if email:
        locator.select_option.assert_not_awaited()
        locator.fill.assert_awaited_once_with(EMAIL)
