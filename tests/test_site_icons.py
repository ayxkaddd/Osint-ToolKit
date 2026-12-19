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
