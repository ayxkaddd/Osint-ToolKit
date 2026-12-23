"""Site icon selection (services/site_icon_service): prefer a crisp, transparent icon, flood a white
background to transparency when none is transparent, and use Google's 404 to tell a site has none
(so the sharper sources' generic icon is never cached)."""
import asyncio
import io

import httpx
from PIL import Image

from services import site_icon_service as si


def _png(size, rgba):
    im = Image.new("RGBA", (size, size), rgba)
    out = io.BytesIO()
    im.save(out, "PNG")
    return httpx.Response(200, content=out.getvalue(), headers={"content-type": "image/png"})


def _white_card_with_mark(size):
    """A white square with one non-white, fully-opaque pixel in the middle (a 'logo')."""
    im = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    im.putpixel((size // 2, size // 2), (10, 20, 30, 255))
    out = io.BytesIO()
    im.save(out, "PNG")
    return httpx.Response(200, content=out.getvalue(), headers={"content-type": "image/png"})


def _client(monkeypatch, handler, calls=None):
    calls = calls if calls is not None else []
    def route(request):
        calls.append(str(request.url))
        return handler(str(request.url))
    real = httpx.AsyncClient
    monkeypatch.setattr(si.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(route),
                                          **{k: v for k, v in kw.items() if k != "proxy"}))
    return calls


def _loaded(path):
    return Image.open(path).convert("RGBA")


def test_prefers_a_transparent_icon_over_a_white_one(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    def handler(url):
        if "google.com" in url:
            return _png(64, (255, 255, 255, 255))      # opaque white
        if "icon.horse" in url:
            return _png(128, (0, 128, 255, 0))          # transparent
        return httpx.Response(500)
    _client(monkeypatch, handler)
    path, _ = asyncio.run(si.get_icon("github.com"))
    assert si._transparent(_loaded(path))               # the transparent one was chosen


def test_floods_white_background_to_transparency(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    def handler(url):
        if "google.com" in url:
            return _white_card_with_mark(48)            # the only candidate, opaque white card
        return httpx.Response(500)                      # icon.horse + ddg down
    _client(monkeypatch, handler)
    path, _ = asyncio.run(si.get_icon("stripe.com"))
    im = _loaded(path)
    assert im.getpixel((0, 0))[3] == 0                  # white corner is now transparent
    assert im.getpixel((24, 24))[3] == 255              # the logo pixel stayed opaque


def test_google_404_is_missing_and_skips_generic_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    def handler(url):
        if "google.com" in url:
            return httpx.Response(404)
        return _png(64, (0, 0, 0, 255))                 # a generic icon the other sources would hand back
    calls = _client(monkeypatch, handler)
    assert asyncio.run(si.get_icon("no-favicon-site.com")) is None
    assert not any("icon.horse" in c for c in calls)    # never fetched -> no generic cached


def test_always_saved_as_png(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    def handler(url):
        if "ip3" in url:                                # DuckDuckGo serves an .ico
            return httpx.Response(200, content=_png(64, (0, 0, 0, 0)).content,
                                  headers={"content-type": "image/x-icon"})
        if "google.com" in url:
            return _png(32, (0, 0, 0, 0))
        return httpx.Response(404)                       # icon.horse 404
    _client(monkeypatch, handler)
    path, media = asyncio.run(si.get_icon("figma.com"))
    assert path.endswith(".png") and media == "image/png"


def test_samsung_account_hosts_share_brand_icon_despite_cached_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    (tmp_path / "account.samsung.com.missing").touch()
    (tmp_path / "accounts.samsung.com.missing").touch()
    calls = _client(monkeypatch, lambda url: _png(64, (0, 100, 200, 0)))
    icon = asyncio.run(si.get_icon("account.samsung.com"))
    assert icon == (str(tmp_path / "samsung.com.png"), "image/png")
    assert calls and all("domain=samsung.com" in url or "/samsung.com" in url for url in calls)
    fetched = len(calls)
    assert asyncio.run(si.get_icon("accounts.samsung.com")) == icon
    assert asyncio.run(si.get_icon("samsung.com")) == icon
    assert len(calls) == fetched


def _white_answer(url):
    return _white_card_with_mark(48) if "google.com" in url else httpx.Response(404)


def test_an_icon_not_cached_yet_never_holds_the_request(tmp_path, monkeypatch):
    """Six slow icons used every connection a browser opens, and every page waited for them."""
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    _client(monkeypatch, _white_answer)

    async def run():
        first = si.icon_now("slow-site.com")
        task = si._pending["slow-site.com"]
        assert si.icon_now("slow-site.com") == (None, True) and si._pending["slow-site.com"] is task
        await task
        return first, si.icon_now("slow-site.com")

    first, later = asyncio.run(run())
    assert first == (None, True)
    assert later == ((str(tmp_path / "slow-site.com.png"), "image/png"), False)
    assert not si._pending


def test_images_are_made_off_the_event_loop(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    _client(monkeypatch, _white_answer)
    threads = []
    real = si._best_png
    monkeypatch.setattr(si, "_best_png", lambda c: (threads.append(threading.current_thread()), real(c))[1])
    assert asyncio.run(si.get_icon("threaded-site.com"))
    assert threads and threads[0] is not threading.main_thread()


def test_no_connection_is_not_remembered_as_no_icon(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    monkeypatch.setattr(si, "_failed", {})

    online = []

    def handler(url):
        if not online:
            raise httpx.ConnectError("offline")
        return _white_answer(url)
    calls = _client(monkeypatch, handler)
    assert asyncio.run(si.get_icon("offline-site.com")) is None
    assert not list(tmp_path.glob("*.missing"))
    asked = len(calls)
    assert si.icon_now("offline-site.com") == (None, False) and len(calls) == asked     # not again at once
    si._failed["offline-site.com"] -= si.FAILED_RETRY_SECONDS + 1
    online.append(True)
    assert asyncio.run(si.get_icon("offline-site.com"))


def test_the_icon_routes_say_pending_ready_or_missing(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import oi_routes
    (tmp_path / "here.com.png").write_bytes(_png(16, (0, 0, 0, 0)).content)
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    monkeypatch.setattr(si, "icon_now", lambda d, real=si.icon_now: (None, True) if d == "coming.com" else real(d))
    app = FastAPI()
    app.include_router(oi_routes.router)
    client = TestClient(app)
    assert client.get("/api/oi/icons", params={"domains": "here.com,coming.com,not a domain"}).json() == {
        "here.com": "ready", "coming.com": "pending", "not a domain": "missing"}
    waiting = client.get("/api/oi/icon/coming.com")
    assert waiting.status_code == 404 and waiting.headers["cache-control"] == "no-store"
    assert client.get("/api/oi/icon/here.com").headers["content-type"] == "image/png"
