"""BBC's check: only an answer given with the bot protection's pass counts."""
import asyncio

import pytest

from services import bbc_accounts as bbc
from services.email_accounts import NOT_REGISTERED, REGISTERED
from services.mailbox_service import CheckError


def test_an_answer_with_the_pass_is_read():
    found = bbc.read(200, '{"hasPassword":true,"exists":true,"dns":true}', True)
    assert found.status == REGISTERED and found.details == {"Signs in with": ["password"]}
    assert bbc.read(200, '{"hasPassword":false,"exists":true,"dns":true}', True).details == {}
    assert bbc.read(404, '{"exists":false,"dns":true}', True).status == NOT_REGISTERED


@pytest.mark.parametrize("answer", [
    (404, '{"exists":false,"dns":true}', False),        # what everyone is told without the pass
    (0, "", False),
    (403, '{"success":false,"message":"message.gracefulDeg.technicalProblems"}', True),
    (200, "<html>challenge</html>", True),
    (404, '{"exists":false,"error":["validation.generic.error"]}', True),
])
def test_anything_else_is_couldnt_tell(answer):
    with pytest.raises(CheckError):
        bbc.read(*answer)


def test_it_goes_through_the_pool_only_when_that_is_on(monkeypatch):
    used = []

    async def ask(email, proxy):
        used.append((email, proxy))
        return 404, '{"exists":false}', True
    monkeypatch.setattr(bbc, "_ask", ask)
    monkeypatch.setattr(bbc.pool, "pick", lambda: "http://u:p%40ss@proxy.example:80")
    for on in (True, False):
        monkeypatch.setattr(bbc.pool, "enabled", lambda on=on: on)
        assert asyncio.run(bbc.lookup(" jane@example.com ", None)).status == NOT_REGISTERED
    assert used == [("jane@example.com", "http://u:p%40ss@proxy.example:80"), ("jane@example.com", None)]
    assert bbc.browser_proxy(used[0][1]) == {"server": "http://proxy.example:80", "username": "u", "password": "p@ss"}
    assert bbc.browser_proxy(None) is None
