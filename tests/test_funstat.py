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


# ---- answers shaped as Funstat's spec (funstat.info/swagger/v1/swagger.json) ----

TECH = {"request_cost": 0.1, "current_ballance": 41.5, "request_duration": "00:00:00.12"}


def test_username_usage_reaches_the_page_in_the_names_it_reads(client, funstat):
    """The answer used to go out under Funstat's camelCase names (actualUsers...), the page
    read actual_users..., so every lookup showed "no usage found"."""
    calls, answers = funstat
    answers["/api/v1/users/username_usage"] = {"success": True, "tech": TECH, "data": {
        "actualUsers": [{"id": 7, "username": "ann_x", "first_name": "Ann", "is_active": True, "is_bot": False}],
        "usageByUsersInThePast": [{"id": 8, "first_name": "Bob", "is_active": False, "is_bot": False}],
        "actualGroupsOrChannels": [{"id": 5, "title": "Ann's channel", "isPrivate": False, "isChannel": True,
                                    "username": "ann_x"}],
        "mentionByChannelOrGroupDesc": None}}
    data = client.get("/funstat/users/username_usage", params={"username": "ann_x"}).json()
    assert calls == [("/api/v1/users/username_usage", {"username": "ann_x"})]
    assert data["actual_users"][0]["id"] == 7 and data["usage_by_users_in_the_past"][0]["id"] == 8
    assert data["actual_groups_or_channels"][0]["is_channel"] is True
    assert "actualUsers" not in data


def test_groups_reach_the_page_in_the_names_it_reads(client, funstat):
    calls, answers = funstat
    answers["/api/v1/users/42/groups"] = {"success": True, "tech": TECH, "data": [
        {"chat": {"id": 5, "title": "Chat", "isPrivate": False, "username": "chatx"}, "lastMessageId": 9,
         "messagesCount": 31, "isAdmin": True, "isLeft": False}]}
    [group] = client.get("/funstat/users/42/groups").json()
    assert (group["messages_count"], group["is_admin"], group["chat"]["is_private"]) == (31, True, False)


def test_message_pages_as_documented(client, funstat):
    calls, answers = funstat
    message = {"date": "2024-05-01T10:00:00", "messageId": 77, "mediaCode": 1, "mediaName": "photo",
               "text": "hi", "group": {"id": 5, "title": "Chat", "isPrivate": False, "username": "chatx"}}
    paging = {"total": 1, "currentPage": 1, "pageSize": 20, "totalPages": 1}
    for data in ([[message]], [message]):   # a list of lists in the spec; a flat list read too
        answers["/api/v1/users/42/messages"] = {"success": True, "tech": TECH, "data": data, "paging": paging}
        page = client.get("/funstat/users/42/messages", params={"page": 1, "pageSize": 20}).json()
        [msg] = page["messages"]
        assert (msg["message_id"], msg["media_code"], msg["media_name"]) == (77, 1, "photo")
        assert page["paging"]["total_pages"] == 1


def test_the_balance_is_read_from_the_answer(monkeypatch):
    from services import funstat_service
    real = httpx.AsyncClient
    answer = {"success": True, "tech": TECH, "data": {"id": 1, "total_msg_count": 0, "msg_in_groups_count": 0,
                                                      "adm_in_groups": 0, "usernames_count": 0, "names_count": 0,
                                                      "total_groups": 0}}
    monkeypatch.setattr(funstat_service.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answer)), **kw))
    funstat_service.last_tech.clear()
    asyncio.run(funstat_service.FunstatService(api_key="x").get_user_stats_min(1))
    assert funstat_service.last_tech["balance"] == 41.5 and funstat_service.last_tech["last_cost"] == 0.1


def test_flagged_messages_keep_their_ids():
    from services.message_analyzer import MessageAnalyzer
    entry = MessageAnalyzer._message_entry({"message_id": 77, "date": "2024-05-01", "text": "x"}, "x", {})
    assert entry["message_id"] == 77
