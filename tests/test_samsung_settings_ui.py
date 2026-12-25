"""Exercise the real Settings JS against the isolated app, without external requests."""
import asyncio
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit

import pytest


CHROME = next((path for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")
               if (path := shutil.which(name))), None)
pytestmark = pytest.mark.skipif(CHROME is None, reason="requires an installed Chrome/Chromium")


def test_samsung_mode_choice_explanations_conditional_fields_and_saving(client, monkeypatch):
    from playwright.async_api import async_playwright, expect
    from services import anticaptcha_solver, samsung_accounts, samsung_browser
    from utils.config import update_env

    async def forbidden(*args, **kwargs):
        pytest.fail("Settings must never run a Samsung lookup or purchase a solver task")

    monkeypatch.setattr(anticaptcha_solver, "_solve_task", forbidden)
    monkeypatch.setattr(samsung_accounts, "lookup", forbidden)
    monkeypatch.setattr(samsung_browser, "lookup", forbidden)
    key = "synthetic-ui-paid-key-5678"
    update_env({"SAMSUNG_SOLVER": None, "ANTICAPTCHA_API_KEY": None})

    async def scenario():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=CHROME, headless=True)
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 1000})
                async def local_only(route):
                    request = route.request
                    parsed = urlsplit(request.url)
                    if parsed.hostname != "testserver":
                        await route.abort()
                        return
                    path = parsed.path + ("?" + parsed.query if parsed.query else "")
                    response = client.request(request.method, path, content=request.post_data,
                                              headers={"content-type": request.headers.get("content-type", "")})
                    headers = {k: v for k, v in response.headers.items()
                               if k.lower() in {"content-type", "cache-control", "location"}}
                    await route.fulfill(status=response.status_code, headers=headers, body=response.content)
                await page.route("**/*", local_only)
                await page.goto("http://testserver/settings#SAMSUNG_SOLVER", wait_until="domcontentloaded")
                choice = page.locator('select[name="SAMSUNG_SOLVER"]')
                await choice.wait_for(state="visible")
                form = page.locator('form[data-settings-form="advanced:Samsung"]')
                key_row = form.locator('[data-settings-field="ANTICAPTCHA_API_KEY"]')
                browser_row = form.locator('[data-settings-field="SAMSUNG_BROWSER_BIN"]')
                explanation = form.locator('[data-option-help="SAMSUNG_SOLVER"]')
                assert await choice.input_value() == "free_headless"
                assert await choice.locator("option").count() == 3
                assert not await key_row.is_visible() and await browser_row.is_visible()
                assert "no visible window" in (await explanation.inner_text()).lower()

                async def snapshot(name):
                    if root := os.environ.get("SAMSUNG_SETTINGS_REVIEW_DIR"):
                        directory = Path(root)
                        directory.mkdir(parents=True, exist_ok=True)
                        await form.screenshot(path=str(directory / f"{name}.png"))

                async def save():
                    async with page.expect_response(lambda r: r.url.endswith("/api/settings/update") and r.request.method == "POST"):
                        await form.locator("button[data-save]").click()
                    await expect(form.locator("[data-draft]")).to_have_text("")
                    await expect(form.locator("button[data-save]")).to_be_disabled()

                await snapshot("free-headless")
                await choice.select_option("paid")
                assert await key_row.is_visible() and not await browser_row.is_visible()
                assert "billed" in (await explanation.inner_text()).lower()
                await key_row.locator("input").fill(key)
                await save()
                assert key not in await page.content()
                await snapshot("paid")
                modules = client.get("/api/modules").json()["modules"]
                assert all(m["cost"] == "paid" for m in modules if m["id"] in {"email_accounts", "phone_accounts"})

                await choice.select_option("free_headed")
                assert not await key_row.is_visible() and await browser_row.is_visible()
                text = await explanation.inner_text()
                assert "machine running this app" in text and "not been established" in text
                await save()
                await snapshot("free-headed")
                settings = client.get("/api/settings").json()
                fields = {f["key"]: f for m in settings["modules"] for f in m["fields"]}
                assert fields["ANTICAPTCHA_API_KEY"]["display"] == "••••5678"
                assert fields["SAMSUNG_SOLVER"]["display"] == "free_headed"
                modules = client.get("/api/modules").json()["modules"]
                assert all(m["cost"] == "free" for m in modules if m["id"] in {"email_accounts", "phone_accounts"})
                await choice.select_option("free_headless")
                await save()
                assert not await key_row.is_visible()
            finally:
                await browser.close()

    try:
        asyncio.run(scenario())
    finally:
        update_env({"SAMSUNG_SOLVER": None, "ANTICAPTCHA_API_KEY": None})
