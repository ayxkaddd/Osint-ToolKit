"""Gzip for pages, scripts, styles and JSON answers, never for streams.

Starlette's GZipMiddleware compresses streamed answers too: it holds back each NDJSON
line of a running lookup until enough has piled up, so results would stop arriving
as they are found. Here only answers whose whole size is known up front (a
Content-Length: pages, files, JSON) are compressed; SSE and NDJSON streams have
none and pass through untouched, chunk by chunk."""
import gzip
from collections import OrderedDict

MIN_SIZE = 1024
MAX_SIZE = 16 * 1024 * 1024
COMPRESSIBLE = ("text/html", "text/css", "text/javascript", "application/javascript", "application/json",
                "image/svg+xml", "text/plain")
NEVER = ("text/event-stream", "application/x-ndjson")

# Static files are the same bytes each time: (path, etag) -> compressed body
_STATIC_CACHE: OrderedDict = OrderedDict()
_STATIC_CACHE_MAX = 64


def _header(headers, name: bytes) -> bytes:
    for key, value in headers:
        if key.lower() == name:
            return value
    return b""


class GzipMiddleware:
    def __init__(self, app, level: int = 5):
        self.app = app
        self.level = level

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or b"gzip" not in _header(scope.get("headers", []), b"accept-encoding").lower() \
                or scope.get("method") == "HEAD":
            await self.app(scope, receive, send)
            return

        start = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped_send(message):
            nonlocal start, passthrough
            if passthrough:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                content_type = _header(headers, b"content-type").decode("latin-1").lower()
                length = _header(headers, b"content-length")
                if (message.get("status") != 200 or not length or _header(headers, b"content-encoding")
                        or content_type.startswith(NEVER) or not content_type.startswith(COMPRESSIBLE)
                        or not (MIN_SIZE <= int(length) <= MAX_SIZE)):
                    passthrough = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                await self._send_compressed(scope, start, b"".join(chunks), send)
                return
            await send(message)

        await self.app(scope, receive, wrapped_send)

    async def _send_compressed(self, scope, start, body: bytes, send) -> None:
        headers = [(k, v) for k, v in start.get("headers", []) if k.lower() not in (b"content-length", b"vary", b"etag")]
        vary = _header(start.get("headers", []), b"vary")
        etag = _header(start.get("headers", []), b"etag")
        cache_key = (scope.get("path"), etag) if etag and scope.get("path", "").startswith("/static/") else None
        compressed = _STATIC_CACHE.get(cache_key) if cache_key else None
        if compressed is None:
            compressed = gzip.compress(body, compresslevel=9 if cache_key else self.level, mtime=0)
            if cache_key:
                _STATIC_CACHE[cache_key] = compressed
                while len(_STATIC_CACHE) > _STATIC_CACHE_MAX:
                    _STATIC_CACHE.popitem(last=False)
        else:
            _STATIC_CACHE.move_to_end(cache_key)
        if len(compressed) >= len(body):
            headers.append((b"content-length", str(len(body)).encode()))
            if etag:
                headers.append((b"etag", etag))
            if vary:
                headers.append((b"vary", vary))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})
            return
        headers += [
            (b"content-encoding", b"gzip"),
            (b"content-length", str(len(compressed)).encode()),
            (b"vary", (vary + b", Accept-Encoding") if vary else b"Accept-Encoding"),
        ]
        if etag:
            # the same file, other bytes: a weak tag (still matched on If-None-Match)
            headers.append((b"etag", etag if etag.startswith(b"W/") else b"W/" + etag))
        await send({**start, "headers": headers})
        await send({"type": "http.response.body", "body": compressed})
