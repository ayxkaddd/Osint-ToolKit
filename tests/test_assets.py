"""Static files the browser keeps, compressed answers, and streams left alone."""
import asyncio
import gzip
import re

from utils.compression import GzipMiddleware


def test_versioned_files_are_kept_for_good(client):
    page = client.get("/dashboard").text
    url = re.search(r'src="(/static/js/main\.js\?v=[0-9a-f]+)"', page).group(1)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_unversioned_files_are_checked_each_time(client):
    # the modules main.js imports have no version: a quick 304 while unchanged
    response = client.get("/static/js/lib/dom.js")
    assert response.headers["cache-control"] == "no-cache"
    again = client.get("/static/js/lib/dom.js", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


def test_scripts_and_json_are_compressed(client):
    response = client.get("/static/js/result_renderers.js", headers={"Accept-Encoding": "gzip"})
    assert response.headers["content-encoding"] == "gzip"
    assert "Accept-Encoding" in response.headers["vary"]
    assert response.headers["etag"].startswith("W/")
    assert "function" in response.text   # the client unpacked it
    # a tag of the compressed copy still matches
    again = client.get("/static/js/result_renderers.js",
                       headers={"Accept-Encoding": "gzip", "If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
    page = client.get("/dashboard", headers={"Accept-Encoding": "gzip"})
    assert page.headers["content-encoding"] == "gzip" and "Content-Security-Policy" in page.headers
    assert "content-encoding" not in client.get("/static/js/main.js", headers={"Accept-Encoding": "identity"}).headers


def _run(app, accept=b"gzip"):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/api/x", "headers": [(b"accept-encoding", accept)]}
    asyncio.run(GzipMiddleware(app)(scope, receive, send))
    return sent


def test_streams_pass_through_chunk_by_chunk():
    for media_type in (b"application/x-ndjson", b"text/event-stream"):
        async def stream(scope, receive, send, media_type=media_type):
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", media_type)]})
            for line in range(3):
                await send({"type": "http.response.body", "body": b'{"n": %d}\n' % line * 200, "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})

        sent = _run(stream)
        assert len(sent) == 5, media_type   # each line went out as it came
        assert all(k != b"content-encoding" for k, _ in sent[0]["headers"])


def test_whole_answers_are_compressed_once():
    body = b'{"value": "' + b"x" * 5000 + b'"}'

    async def answer(scope, receive, send):
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body[:100], "more_body": True})
        await send({"type": "http.response.body", "body": body[100:]})

    sent = _run(answer)
    headers = dict(sent[0]["headers"])
    assert headers[b"content-encoding"] == b"gzip"
    assert int(headers[b"content-length"]) == len(sent[1]["body"]) < len(body)
    assert gzip.decompress(sent[1]["body"]) == body
    # a browser that doesn't take gzip gets the answer as it was
    plain = _run(answer, accept=b"identity")
    assert b"".join(m.get("body", b"") for m in plain[1:]) == body


def test_checks_add_headers_without_holding_a_stream_back():
    from starlette.responses import JSONResponse
    from utils.http_check import HTTPCheck, cookie_hook

    async def stream(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
        for n in range(3):
            await send({"type": "http.response.body", "body": b"data: %d\n\n" % n, "more_body": True})
        await send({"type": "http.response.body", "body": b""})

    async def renew(request):
        return cookie_hook(lambda response: response.set_cookie("access_token", "new"))

    async def outer(request):
        def headers(h):
            h.setdefault("X-Content-Type-Options", "nosniff")
        return headers

    app = HTTPCheck(HTTPCheck(stream, check=renew), check=outer)
    sent = _run(app)
    assert len(sent) == 5
    headers = dict(sent[0]["headers"])
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert headers[b"set-cookie"].startswith(b"access_token=new")

    async def refuse(request):
        return JSONResponse({"detail": "no"}, status_code=403)

    sent = _run(HTTPCheck(stream, check=refuse))
    assert sent[0]["status"] == 403


def test_country_flags_are_the_files_shipped_and_hold_no_scripts(client):
    # lib/flags.js lists the codes it has a flag for; static/vendor/flags has them
    from pathlib import Path
    folder = Path(__file__).resolve().parent.parent / "static" / "vendor" / "flags"
    source = (folder.parent.parent / "js" / "lib" / "flags.js").read_text(encoding="utf-8")
    listed = set(re.search(r"new Set\(\s*'([a-z ]+)'", source).group(1).split())
    shipped = {p.stem for p in folder.glob("*.svg") if re.fullmatch(r"[a-z]{2}", p.stem)} - {"xx"}
    assert listed == shipped and len(listed) > 240
    for svg in folder.glob("*.svg"):   # served from the app's own origin
        assert not re.search(r"<script|<foreignObject|\son\w+\s*=|javascript:", svg.read_text(encoding="utf-8"), re.I)
    response = client.get("/static/vendor/flags/ua.svg")
    assert response.status_code == 200 and response.headers["content-type"].startswith("image/svg")
