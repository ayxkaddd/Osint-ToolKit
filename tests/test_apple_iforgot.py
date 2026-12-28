"""Apple's recovery page: reading the CAPTCHA, which address is asked from, and the switch. No network, no browser."""
import asyncio
import base64
import io

import pytest

from services import apple_iforgot as apple
from services.mailbox_service import CheckError

PROXIES = ["http://user-session-aa11:pw@one:8080", "http://user-session-bb22:pw@one:8080", "http://three:8080"]


def _image():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (160, 70), "white").save(out, "JPEG")
    return "data:image/jpeg;base64,\n" + base64.b64encode(out.getvalue()).decode()


def _piece(text, left, score="0.6"):
    return [[[left, 5], [left + 40, 5], [left + 40, 40], [left, 40]], text, score]


def test_pieces_of_a_captcha_are_put_together_left_to_right():
    assert apple._read_captcha(_image(), lambda image: ([_piece("UB", 87), _piece(" UAP", 2)], 0)) == "UAPUB"


def test_the_captcha_is_what_most_looks_at_it_say():
    answers = iter([[_piece("ESHIT", 3, 0.9)], [_piece("ESHHT", 3)], None, [_piece("ESHHT", 3)]])
    assert apple._read_captcha(_image(), lambda image: (next(answers), 0)) == "ESHHT"
    assert apple._read_captcha(_image(), lambda image: (None, 0)) == ""
    assert apple._read_captcha("data:,not an image", lambda image: (None, 0)) == ""


def _tries(monkeypatch, results, *, pool_on=False):
    asked = []

    async def attempt(appleid, proxy):
        asked.append(proxy)
        result = results[len(asked) - 1]
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(apple, "_attempt", attempt)
    monkeypatch.setattr(apple, "other_addresses", lambda count: PROXIES[:count])
    monkeypatch.setattr(apple.pool, "enabled", lambda: pool_on)
    return asked


def test_a_refused_address_goes_on_through_the_saved_proxies(monkeypatch):
    found = apple.AppleResult(True, ["(•••) •••-••10"])
    asked = _tries(monkeypatch, ["busy", RuntimeError("closed"), found])
    assert asyncio.run(apple.lookup("jane@example.com")) is found
    assert asked == [None, *PROXIES[:2]]


def test_with_the_pool_on_this_computers_address_is_never_used(monkeypatch):
    asked = _tries(monkeypatch, ["busy"] * 3, pool_on=True)
    with pytest.raises(CheckError, match="503"):
        asyncio.run(apple.lookup("jane@example.com"))
    assert asked == PROXIES


def test_the_phones_have_a_switch_in_settings(client):
    fields = [f for m in client.get("/api/settings").json()["modules"] for f in m["fields"]]
    assert [f["display"] for f in fields if f["key"] == "APPLE_PHONES"] == ["false"]
