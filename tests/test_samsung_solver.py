"""Settings choice, cost disclosure, and strict Samsung provider dispatch; no live solves."""
import asyncio
from types import SimpleNamespace

import pytest

from services import anticaptcha_solver, email_accounts, phone_accounts, samsung_accounts, samsung_browser, samsung_solver
from services.mailbox_service import CheckError


@pytest.mark.parametrize("selected", ["paid", "free_headed", "free_headless"])
@pytest.mark.parametrize("engine,value,normalised", [
    (email_accounts, "test@example.com", "test@example.com"),
    (phone_accounts, "+919876543210", "9876543210"),
])
def test_only_the_selected_solver_runs_for_both_modules(monkeypatch, selected, engine, value, normalised):
    calls = []
    client = object()
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: selected)
    monkeypatch.setattr(anticaptcha_solver, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "headed_problem", lambda: None)
    async def paid(account, http):
        calls.append(("paid", account, http))
        return samsung_accounts.Lookup(True, {"Phone (masked)": ["***1234"]})
    async def free(account, http, *, headed=False):
        calls.append(("free_headed" if headed else "free_headless", account, http))
        return samsung_accounts.Lookup(True, {"Phone (masked)": ["***1234"]})
    monkeypatch.setattr(samsung_accounts, "lookup", paid)
    monkeypatch.setattr(samsung_browser, "lookup", free)
    result = asyncio.run(engine.samsung(value, client))
    assert result.status == email_accounts.REGISTERED
    assert result.details == {"Phone (masked)": ["***1234"]}
    assert calls == [(selected, normalised, client)]


@pytest.mark.parametrize("selected", ["paid", "free_headed", "free_headless"])
def test_provider_failure_does_not_switch_modes_or_purchase_a_fallback(monkeypatch, selected):
    calls = []
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: selected)
    monkeypatch.setattr(anticaptcha_solver, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "headed_problem", lambda: None)
    async def paid(*args):
        calls.append("paid")
        raise CheckError("paid failure")
    async def free(*args, headed=False):
        calls.append("free_headed" if headed else "free_headless")
        raise CheckError("free failure")
    monkeypatch.setattr(samsung_accounts, "lookup", paid)
    monkeypatch.setattr(samsung_browser, "lookup", free)
    with pytest.raises(CheckError):
        asyncio.run(samsung_solver.lookup("test@example.com", object()))
    assert calls == [selected]


def test_paid_requires_a_key_and_does_not_require_browser_dependencies(monkeypatch):
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: "paid")
    monkeypatch.setattr(anticaptcha_solver, "configured", lambda: False)
    monkeypatch.setattr(samsung_browser, "configured", lambda: pytest.fail("Paid mode must not inspect browser setup"))
    result = asyncio.run(email_accounts.samsung("test@example.com", object()))
    assert result.status == email_accounts.SKIPPED and "API key" in result.reason


def test_headed_without_a_display_is_skipped_without_falling_back(monkeypatch):
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: "free_headed")
    monkeypatch.setattr(samsung_browser, "configured", lambda: True)
    monkeypatch.setattr(samsung_browser, "headed_problem", lambda: "Headed mode needs a display on the app host")
    async def forbidden(*args, **kwargs):
        pytest.fail("No provider may run")
    monkeypatch.setattr(samsung_browser, "lookup", forbidden)
    monkeypatch.setattr(samsung_accounts, "lookup", forbidden)
    result = asyncio.run(email_accounts.samsung("test@example.com", object()))
    assert result.status == email_accounts.SKIPPED and "app host" in result.reason


def test_linux_headed_display_requirement(monkeypatch):
    monkeypatch.setattr(samsung_browser.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert samsung_browser.headed_problem() is not None
    monkeypatch.setenv("DISPLAY", ":99")
    assert samsung_browser.headed_problem() is None
    monkeypatch.delenv("DISPLAY")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert samsung_browser.headed_problem() is None


def test_default_remains_headless_and_invalid_modes_cannot_enable_paid_solving(monkeypatch):
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: None)
    assert samsung_solver.mode() == "free_headless"
    monkeypatch.setattr(samsung_solver, "get_setting", lambda key: "invalid")
    with pytest.raises(samsung_solver.Unavailable):
        samsung_solver.mode()


@pytest.mark.parametrize("headed", [False, True])
def test_browser_launch_honours_headed_mode(monkeypatch, headed):
    import patchright.async_api
    options = []
    async def launch(*args, **kwargs):
        options.append(kwargs)
        raise CheckError("Stop before any browser/network is opened")
    class Playwright:
        async def __aenter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
        async def __aexit__(self, *args):
            pass
    monkeypatch.setattr(patchright.async_api, "async_playwright", Playwright)
    with pytest.raises(CheckError, match="Stop before"):
        asyncio.run(samsung_browser._attempt("test@example.com", None, samsung_browser.Runtime(), headed=headed))
    assert len(options) == 1 and options[0]["headless"] is (not headed)


def test_settings_modes_key_masking_validation_and_cost_labels(client):
    from utils.config import update_env
    key = "synthetic-anti-captcha-key-5678"
    try:
        response = client.post("/api/settings/update", json={"SAMSUNG_SOLVER": "invalid"})
        assert response.status_code == 400
        for selected in ("free_headless", "free_headed", "paid"):
            response = client.post("/api/settings/update", json={"SAMSUNG_SOLVER": selected, "ANTICAPTCHA_API_KEY": key})
            assert response.status_code == 200
            data = client.get("/api/settings").json()
            fields = {f["key"]: f for m in data["modules"] for f in m["fields"]}
            choice = fields["SAMSUNG_SOLVER"]
            assert choice["display"] == selected
            assert {o[0] for o in choice["options"]} == samsung_solver.MODES
            assert "almost-100%" in choice["option_help"]["free_headed"]
            assert "not been established" in choice["option_help"]["free_headed"]
            assert fields["ANTICAPTCHA_API_KEY"]["display"] == "••••5678" and key not in str(data)
            assert fields["ANTICAPTCHA_API_KEY"]["show_if"] == {"SAMSUNG_SOLVER": ["paid"]}
            modules = client.get("/api/modules").json()["modules"]
            for module in [m for m in modules if m["id"] in {"email_accounts", "phone_accounts"}]:
                assert module["cost"] == ("paid" if selected == "paid" else "free")
        update_env({"ANTICAPTCHA_API_KEY": None})
        modules = client.get("/api/modules").json()["modules"]
        for module in [m for m in modules if m["id"] in {"email_accounts", "phone_accounts"}]:
            assert module["cost"] == "paid" and "ANTICAPTCHA_API_KEY" in module["optional_missing"]
    finally:
        update_env({"SAMSUNG_SOLVER": None, "ANTICAPTCHA_API_KEY": None})
