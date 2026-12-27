"""Uploads limited while they come in.

The form parser writes every file to a temporary file before a route sees it, and a
``File()`` parameter is parsed before the route runs at all, so neither can stop an upload
that is too large. Content-Length can only refuse one early: it may be missing."""
from typing import Awaitable, Callable

from fastapi import HTTPException, Request
from starlette.datastructures import FormData, UploadFile

# Room in a form for its text fields and the multipart wrapping around its files
FORM_ROOM = 1024 * 1024


async def limited_form(request: Request, limit: int, too_large: str, **limits) -> FormData:
    """The request's form, refused (413, ``too_large``) once more than ``limit`` bytes of
    files, plus FORM_ROOM, came in. ``limits``: the parser's own (max_files, ...)."""
    refusal = HTTPException(status_code=413, detail=too_large)
    limit += FORM_ROOM
    if int(request.headers.get("content-length") or 0) > limit:
        raise refusal
    received = 0

    async def receive():
        nonlocal received
        message = await request.receive()
        received += len(message.get("body", b""))
        if received > limit:
            raise refusal
        return message

    return await Request(request.scope, receive).form(**limits)


def limited_file(field: str, limit: int, too_large: str) -> Callable[[Request], Awaitable[UploadFile]]:
    """In place of ``File(...)``: ``image: UploadFile = Depends(limited_file("image", ...))``."""
    async def read(request: Request) -> UploadFile:
        upload = (await limited_form(request, limit, too_large, max_files=1)).get(field)
        if not isinstance(upload, UploadFile):
            raise HTTPException(status_code=400, detail="No file in the request")
        if (upload.size or 0) > limit:
            raise HTTPException(status_code=413, detail=too_large)
        return upload
    return read
