"""A check run before the app on each request, as plain ASGI.

``app.middleware("http")`` wraps a function in Starlette's BaseHTTPMiddleware, which
hands every answer, and each chunk of a streamed lookup, through a task and a queue
of its own. The app's checks (login, setup, requests from other sites) only need to
look at the request and maybe add headers to the answer, which this does directly.

``check(request)`` returns:
  * a Response: answered with it, the app is not called;
  * None: the request goes on unchanged;
  * a function: the request goes on, and the function gets the answer's headers
    (MutableHeaders) before they are sent.
"""
from typing import Awaitable, Callable, Optional, Union

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import Response

AfterHook = Callable[[MutableHeaders], None]
Check = Callable[[Request], Awaitable[Optional[Union[Response, AfterHook]]]]


class HTTPCheck:
    def __init__(self, app, check: Check):
        self.app = app
        self.check = check

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        outcome = await self.check(Request(scope))
        if isinstance(outcome, Response):
            await outcome(scope, receive, send)
            return
        if outcome is None:
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", []))
                outcome(MutableHeaders(scope=message))
            await send(message)

        await self.app(scope, receive, send_with_headers)


def cookie_hook(apply: Callable[[Response], None]) -> AfterHook:
    """Adds to the app's answer the cookies ``apply(response)`` would set on a response."""
    carrier = Response()
    apply(carrier)
    cookies = [value.decode("latin-1") for key, value in carrier.raw_headers if key == b"set-cookie"]

    def add(headers: MutableHeaders) -> None:
        for cookie in cookies:
            headers.append("set-cookie", cookie)

    return add
