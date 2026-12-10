"""Site icon source selection (services/site_icon_service): prefer a crisp icon, but use Google's
404 to decide a site has none so the sharper sources' generic icon is never cached."""
import asyncio

import httpx

from services import site_icon_service as si


def _client(monkeypatch, handler, calls):
    def route(request):
        calls.append(str(request.url))
        return handler(str(request.url))
    real = httpx.AsyncClient
    monkeypatch.setattr(si.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(route),
                                          **{k: v for k, v in kw.items() if k != "proxy"}))


def _png(body):
    return httpx.Response(200, content=body, headers={"content-type": "image/png"})


def test_prefers_icon_horse_over_google(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    calls = []
    def handler(url):
        if "google.com" in url:
            return _png(b"google-small")
        if "icon.horse" in url:
            return _png(b"icon-horse-crisp")
        return httpx.Response(500)
    _client(monkeypatch, handler, calls)
    path, media = asyncio.run(si.get_icon("github.com"))
    assert media == "image/png"
    assert open(path, "rb").read() == b"icon-horse-crisp"


def test_google_404_is_missing_and_skips_generic_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    calls = []
    def handler(url):
        if "google.com" in url:
            return httpx.Response(404)
        return _png(b"a-generic-icon")   # icon.horse/ddg would hand back a generic one
    _client(monkeypatch, handler, calls)
    assert asyncio.run(si.get_icon("no-favicon-site.com")) is None
    assert not any("icon.horse" in c for c in calls)   # never fetched -> no generic cached


def test_falls_back_to_google_when_crisp_sources_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "ICON_DIR", str(tmp_path))
    def handler(url):
        if "google.com" in url:
            return _png(b"google-fallback")
        return httpx.Response(500)       # icon.horse and ddg both down
    _client(monkeypatch, handler, [])
    path, _ = asyncio.run(si.get_icon("stripe.com"))
    assert open(path, "rb").read() == b"google-fallback"
