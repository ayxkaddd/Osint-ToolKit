"""Funstat routes (the API is mocked: every real call costs credits)."""
import asyncio

import httpx
import pytest
from fastapi import HTTPException

from services.investigations.cards import read_funstat


@pytest.fixture
def funstat(monkeypatch):
    """Records the Funstat API paths asked for and answers with ``answers[path]``."""
    from routes import funstat_routes
    calls, answers = [], {}

    async def request(method, endpoint, params=None, json_data=None):
        calls.append((endpoint, params))
        return answers.get(endpoint, {"success": True, "data": []})

    monkeypatch.setattr(funstat_routes.funstat_service, "_make_request", request)
    return calls, answers


@pytest.mark.parametrize("path", [
    "/funstat/users/1/names", "/funstat/users/1/usernames", "/funstat/users/1/groups_count",
    "/funstat/users/1/messages_count", "/funstat/bot/random", "/funstat/media/context/example",
    "/funstat/media/context/thread?chat_identifier=x&message_id=1", "/funstat/media/messages/media?chat_identifier=x",
    "/funstat/media/process/user_messages?user_id=1", "/api/analysis/user/complete_profile?user_id=1",
])
def test_unused_endpoints_are_gone(client, path):
    assert client.get(path).status_code in (404, 405)


def test_people_in_the_same_groups(client, funstat, investigation):
    calls, answers = funstat
    answers["/api/v1/users/42/common_groups_stat"] = {"data": [
        {"user_id": 7, "common_groups": 12, "first_name": "Ann", "username": "ann_x", "is_user_active": True}]}
    response = client.get("/funstat/users/42/common_groups_stat", headers={"X-Investigation-ID": investigation})
    assert response.status_code == 200 and response.json()[0]["common_groups"] == 12
    assert calls == [("/api/v1/users/42/common_groups_stat", None)]


def test_shared_groups_of_two_users(client, funstat):
    calls, answers = funstat
    answers["/api/v1/groups/common_groups"] = {"data": [
        {"id": -100123, "title": "Local chat", "isPrivate": False, "isChannel": False, "username": "localchat"}]}
    response = client.get("/funstat/groups/common_groups", params=[("id", 42), ("id", 7)])
    assert response.status_code == 200 and response.json()[0]["title"] == "Local chat"
    assert calls == [("/api/v1/groups/common_groups", {"id": [42, 7]})]


def test_sticker_packs_are_saved(client, funstat, investigation):
    from routes.investigation_routes import investigation_service
    from uuid import UUID
    calls, answers = funstat
    answers["/api/v1/users/42/stickers"] = {"data": [
        {"sticker_set_id": 99, "last_seen": "2024-05-01T00:00:00", "min_seen": "2022-01-01T00:00:00",
         "title": "Ann's cats", "short_name": "ann_cats", "stickers_count": 12}]}
    response = client.get("/funstat/users/42/stickers", headers={"X-Investigation-ID": investigation})
    assert response.status_code == 200
    saved = [r for r in investigation_service.get_investigation_results(UUID(investigation))
             if r["method_name"] == "stickers"]
    assert saved


def test_a_rejected_key_is_not_the_apps_own_login(monkeypatch):
    from services.funstat_service import FunstatService

    real = httpx.AsyncClient
    monkeypatch.setattr("services.funstat_service.httpx.AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="no")), **kw))
    with pytest.raises(HTTPException) as raised:
        asyncio.run(FunstatService(api_key="x")._make_request("GET", "/api/v1/users/1/stats_min"))
    assert raised.value.status_code == 502 and "rejected the API key" in raised.value.detail


def test_cards_from_the_new_results():
    [pack] = read_funstat([{"sticker_set_id": 99, "title": "Ann's cats", "short_name": "ann_cats",
                            "min_seen": "2022-01-01T00:00:00", "last_seen": "2024-05-01T00:00:00"}], "stickers", [])
    assert pack["kind"] == "record" and pack["url"] == "https://t.me/addstickers/ann_cats"
    [chat] = read_funstat([{"id": -100123, "title": "Local chat", "username": "localchat"}], "common_groups", [])
    assert chat["kind"] == "mention" and chat["key"] == "mention:telegram:-100123"
    usage = read_funstat({"actual_users": [{"id": 7, "first_name": "Ann", "username": "ann_x"}],
                          "usage_by_users_in_the_past": [{"id": 8, "first_name": "Bob"}],
                          "actual_groups_or_channels": [], "mention_by_channel_or_group_desc": None},
                         "username_usage", [])
    assert [c["relation"] for c in usage] == ["has this username", "had this username"]


def test_the_page_offers_the_new_actions(client):
    page = client.get("/funstat").text
    for action in ("getCommonGroupsStat", "getUserStickers", "getSharedGroups", 'id="usernameSearchTab"',
                   'data-args=\'["username"]\''):
        assert action in page
    assert "<style" not in page
