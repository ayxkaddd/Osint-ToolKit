"""Uploads are cut off while they come in, whatever Content-Length says."""
import threading

import pytest

from conftest import png
from routes import investigation_routes
from utils import uploads


def _chunked(client, method, url, name, size, sent):
    """An upload without a Content-Length; ``sent`` counts what the server took."""
    def body():
        yield (f'--x\r\nContent-Disposition: form-data; name="{name}"; filename="a.png"\r\n'
               "Content-Type: image/png\r\n\r\n").encode()
        for _ in range(size // 1000):
            sent.append(1000)
            yield b"z" * 1000
        yield b"\r\n--x--\r\n"
    response = client.request(method, url, content=body(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert "content-length" not in response.request.headers
    return response


@pytest.mark.parametrize("method, path, field", [
    ("POST", "create", "picture"), ("PUT", "{inv}", "picture"),
    ("POST", "{inv}/note-images", "image"), ("POST", "{inv}/manual", "files")])
def test_the_form_is_refused_without_a_content_length(client, investigation, monkeypatch, method, path, field):
    monkeypatch.setattr(uploads, "FORM_ROOM", 1000)
    for limit in ("PICTURE_MAX_UPLOAD", "NOTE_IMAGE_MAX_UPLOAD", "MANUAL_UPLOAD_MAX"):
        monkeypatch.setattr(investigation_routes, limit, 5000)
    url = "/api/investigations/" + path.format(inv=investigation)
    response = _chunked(client, method, url, field, 100_000, [])
    assert response.status_code == 413 and "max" in response.json()["detail"]


def test_the_stream_is_not_read_past_the_limit(monkeypatch):
    monkeypatch.setattr(uploads, "FORM_ROOM", 1000)
    import asyncio
    from fastapi import HTTPException, Request
    taken = []

    async def receive():
        taken.append(1000)
        return {"type": "http.request", "body": b"z" * 1000, "more_body": True}

    request = Request({"type": "http", "method": "POST",
                       "headers": [(b"content-type", b"multipart/form-data; boundary=x")]}, receive)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(uploads.limited_form(request, 4000, "too much"))
    assert refused.value.status_code == 413 and len(taken) == 6


def test_a_picture_over_its_own_limit_is_refused(client, investigation, monkeypatch):
    monkeypatch.setattr(investigation_routes, "PICTURE_MAX_UPLOAD", 50)      # the form itself fits
    response = client.put(f"/api/investigations/{investigation}", files={"picture": ("a.png", png())})
    assert response.status_code == 413


def test_a_case_is_made_with_its_picture(client):
    made = client.post("/api/investigations/create", data={"name": " With a picture ", "description": "d"},
                       files={"picture": ("a.png", png())})
    info = made.json()["investigation"]
    assert made.status_code == 200 and info["name"] == "With a picture" and info["has_picture"]
    assert client.post("/api/investigations/create", data={"description": "no name"}).status_code == 400


def test_twenty_files_and_no_more(client, investigation):
    def add(count):
        return client.post(f"/api/investigations/{investigation}/manual", data={"title": "x"},
                           files=[("files", (f"{i}.txt", b"a")) for i in range(count)])
    assert add(20).status_code == 201
    refused = add(21)
    assert refused.status_code == 400 and "20" in refused.json()["detail"]
    assert len(client.get(f"/api/investigations/{investigation}/results").json()["results"]) == 1


@pytest.mark.parametrize("url, field", [
    ("/api/face-search/detect-faces", "image"), ("/api/face-search/search", "image"),
    ("/api/investigations/import", "file")])
def test_single_files_are_cut_off_too(client, monkeypatch, url, field):
    # their limits are set when the routes are made: more than both is a negative room here
    monkeypatch.setattr(uploads, "FORM_ROOM", 5000 - (4 * 1024 ** 3 if field == "file" else 20 * 1024 ** 2))
    response = _chunked(client, "POST", url, field, 100_000, [])
    assert response.status_code == 413 and "large" in response.json()["detail"]
    assert client.post(url, data={"other": "x"}).status_code == 400


def test_face_search_still_gets_its_picture(client, investigation, monkeypatch):
    from routes import face_search_routes as routes
    from services.face_search_service import FaceSearchResponse
    seen = []

    async def search(image):
        seen.append((image.filename, await image.read()))
        return FaceSearchResponse(results=[])

    monkeypatch.setattr(routes.face_search, "search", search)
    response = client.post("/api/face-search/search", files={"image": ("face.png", png())},
                           headers={"X-Investigation-ID": investigation})
    assert response.status_code == 200 and seen == [("face.png", png())]
    [saved] = client.get(f"/api/investigations/{investigation}/results").json()["results"]
    assert saved["target"] == "face.png"
    assert client.post("/api/face-search/search", data={"image": "not a file"}).status_code == 400


def test_pictures_are_not_decoded_on_the_event_loop(client, investigation, monkeypatch):
    from services.investigations import cases
    threads = []

    def process(data):
        threads.append(threading.current_thread().name)
        return data

    monkeypatch.setattr(cases, "process_picture", process)
    picture = {"picture": ("a.png", png())}
    assert client.post("/api/investigations/create", data={"name": "x"}, files=picture).status_code == 200
    assert client.put(f"/api/investigations/{investigation}", files=picture).status_code == 200
    assert len(threads) == 2 and all("worker" in name.lower() for name in threads)
