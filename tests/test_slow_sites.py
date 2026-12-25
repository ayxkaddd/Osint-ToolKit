"""A check that takes long is told to the page while it runs (site_slow), in Email and Phone accounts."""
import asyncio

import pytest

from helpers import patch_accounts
from services import email_accounts, phone_accounts
from services.email_accounts import NOT_REGISTERED, REGISTERED, Answer, Check, Health
from utils.stream_reducers import reduce_email_accounts


@pytest.fixture(params=[email_accounts, phone_accounts], ids=["email", "phone"])
def search(request, monkeypatch, tmp_path):
    async def quick(value, http):
        return Answer(NOT_REGISTERED)

    async def slow(value, http):
        await asyncio.sleep(0.2)
        return Answer(REGISTERED)
    checks = [Check("quick", "Quick", "quick.test", "social", "signin", quick),
              Check("slow", "Slow", "slow.test", "social", "signin", slow, timeout=90)]
    module = request.param
    for name, value in (("all_checks", lambda: checks), ("health", Health(tmp_path / "health.json"))):
        if module is email_accounts:
            patch_accounts(monkeypatch, name, value)
        else:
            monkeypatch.setattr(module, name, value)
    patch_accounts(monkeypatch, "SLOW_AFTER", 0.05)

    async def events():
        value = "jdoe@mail.test" if module is email_accounts else "+380501234567"
        return [e async for e in module.search(value)]
    return lambda: asyncio.run(events())


def test_only_the_slow_site_is_told_and_every_answer_still_comes(search):
    events = search()
    assert [e["data"] for e in events if e["event_type"] == "site_slow"] == [
        {"id": "slow", "name": "Slow", "site": "slow.test", "after": 0.05, "timeout": 90}]
    order = [(e["event_type"], e["data"].get("id")) for e in events if e["event_type"].startswith("site_")]
    assert order == [("site_result", "quick"), ("site_slow", "slow"), ("site_result", "slow")]
    assert events[-1]["event_type"] == "completed" and events[-1]["data"][REGISTERED] == 1


def test_a_lookup_followed_while_it_runs_lists_the_sites_waited_for(search):
    events = search()
    waiting = [e["event_type"] for e in events].index("site_slow") + 1
    assert reduce_email_accounts(events[:waiting])["checks"]["waiting"] == [
        {"id": "slow", "name": "Slow", "site": "slow.test"}]
    assert "waiting" not in reduce_email_accounts(events)["checks"]


def test_an_ordinary_check_gives_up_before_it_counts_as_slow():
    assert email_accounts.CHECK_TIMEOUT < 32 <= email_accounts.SLOW_AFTER
