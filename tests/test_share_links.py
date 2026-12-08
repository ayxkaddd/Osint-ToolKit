"""Share links: who shared a link or owns what it points to, and the share links found in any
result read on their own. No network: each site is answered by a fake client, with made-up people."""
import asyncio
import base64
import json
import struct
from typing import Any
from uuid import UUID

import pytest

from services import share_link_auto, share_links
from services.entities import detect, entities_from_parameters, extract_entities, norm_share_link


class Answer:
    def __init__(self, status, body: Any = "", url="", headers=None):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.url = url
        self.headers = headers or {}


class FakeClient:
    """Answers by URL (the first key the request's URL starts with); records the requests."""

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    async def get(self, url, headers=None):
        return await self.request("GET", url, headers=headers)

    async def request(self, method, url, headers=None, json=None, data=None, content=None):
        self.asked.append((method, url, json or data))
        for prefix, answer in self.answers.items():
            if url.startswith(prefix):
                return answer(method, url, json) if callable(answer) else answer
        return Answer(404, "not here", url)


def read(link, answers, hops=None):
    return asyncio.run(share_links.lookup(link, FakeClient(answers), FakeClient(hops or {})))


def fails(link, answers, hops=None) -> str:
    with pytest.raises(share_links.ShareLinkError) as caught:
        read(link, answers, hops)
    return str(caught.value)


def moved(to):
    return Answer(302, "", headers={"location": to})


# ---------------------------------------------------------------------------
# Which links are share links
# ---------------------------------------------------------------------------
def invite(creator: int, chat: int) -> str:
    return base64.urlsafe_b64encode(struct.pack(">II", creator, chat) + b"\x07" * 8).decode().rstrip("=")


def test_share_links_are_the_links_that_name_someone():
    shared = ["https://vm.tiktok.com/ZMjdoe123/", "vt.tiktok.com/ZSjdoe456", "https://pin.it/4AbCdEf",
              "https://www.instagram.com/reel/Cjdoe_1/?igsh=MWQ1ZGUxMzBkMA==", "https://discord.gg/jdoe-club",
              f"https://t.me/joinchat/{invite(123456789, 987654)}", "https://chatgpt.com/share/" + "a1b2c3d4-" * 4 + "a1b2",
              "https://docs.google.com/spreadsheets/d/1JdoeSheet00000000000000000000xyz/edit#gid=0",
              "https://jdoe.notion.site/Plans-0123456789abcdef0123456789abcdef",
              "https://github.com/jdoe/dots/commit/0a1b2c3d4e5f", "https://www.reddit.com/r/pics/s/AbC123xyz",
              "https://jdoe.substack.com/p/hello?r=2ab3c&utm_medium=ios",
              "https://contoso-my.sharepoint.com/:w:/g/personal/jane_doe_contoso_com/EabC"]
    for link in shared:
        assert norm_share_link(link), link
    # profiles, an Instagram post without its share code, a new invite (its code names nobody),
    # a phone link and a published Google Doc are not
    for link in ["https://www.tiktok.com/@jdoe", "https://github.com/jdoe", "https://t.me/jdoe_channel",
                 "https://www.instagram.com/p/Cjdoe_1/", "https://t.me/+AbCdEfGhIjKlMnOp", "https://t.me/+380501234567",
                 "https://docs.google.com/document/d/e/2PACX-1vJdoePublished000000000000000/pub"]:
        assert norm_share_link(link) is None, link
    # cut to the part that says what it is
    assert norm_share_link("https://docs.google.com/document/d/1JdoeDoc000000000000000000000000/edit?usp=sharing") \
        == "https://docs.google.com/document/d/1JdoeDoc000000000000000000000000"
    assert norm_share_link("https://substack.com/@jdoe/note/c-1?r=4o8c5e&utm_source=x") \
        == "https://substack.com/@jdoe/note/c-1?r=4o8c5e"


def test_share_links_are_found_in_any_result_and_typed_ones_go_to_the_module():
    found = extract_entities({"messages": [{"text": "join discord.gg/jdoe-club or https://vm.tiktok.com/ZMjdoe123/ !"}],
                              "links": ["https://pin.it/4AbCdEf"]})
    assert sorted(e.value for e, _ in found if e.type == "share_link") == [
        "https://discord.gg/jdoe-club", "https://pin.it/4AbCdEf", "https://vm.tiktok.com/ZMjdoe123"]
    assert detect("https://vm.tiktok.com/ZMjdoe123/")[0].type == "share_link"
    # an invite isn't the username "joinchat"; profiles keep their readings
    assert [e.type for e in detect(f"https://t.me/joinchat/{invite(1, 2)}")][0] == "share_link"
    assert "telegram_username" not in [e.type for e in detect(f"https://t.me/joinchat/{invite(1, 2)}")]
    assert detect("https://t.me/jdoe_channel")[0].type == "telegram_username"
    # what a lookup was run on
    assert [e.key for e in entities_from_parameters({"link": "https://pin.it/4AbCdEf"}, "share_link")] \
        == ["share_link:https://pin.it/4AbCdEf"]
    assert [e.key for e in entities_from_parameters({"links": ["https://discord.gg/jdoe-club"]}, "share_link")] \
        == ["share_link:https://discord.gg/jdoe-club"]
    from services.module_registry import modules_for
    assert [m.id for m in modules_for("share_link")] == ["share_link"]


def test_which_reader_reads_a_link():
    assert share_links.site_of("vm.tiktok.com/ZMjdoe123") == "tiktok_share"
    assert share_links.site_of("https://github.com/jdoe") == "github"
    assert share_links.site_of("https://github.com/jdoe/dots/commit/0a1b2c3") == "commit"
    assert share_links.site_of("https://github.com/settings") is None
    assert share_links.site_of("https://www.youtube.com/@jdoe") == "youtube"
    assert share_links.site_of("https://example.com/") is None


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------
TIKTOK_PAGE = ('<script>{"webapp.reflow.global.shareUser":{"shareUser":{"id":"6800000000000000001",'
               '"uniqueId":"jdoe.shares","nickname":"Jane","avatarLarger":"https:\\u002F\\u002Fp16.test\\u002Fa.jpg",'
               '"signature":"dancing","followerCount":12,"privateAccount":false}},"share_region":"DE",'
               '"utm_medium":"android","utm_source":"copy","timestamp":"1700000000"}</script>')


def test_tiktok_names_who_shared_the_link_from_where_and_when():
    final = "https://www.tiktok.com/@jdoe.dance/video/7300000000000000001?_r=1"
    r = read("https://vm.tiktok.com/ZMjdoe123/", {"https://vm.tiktok.com/": Answer(200, "", final),
                                                  final: Answer(200, TIKTOK_PAGE, final)})
    assert r["username"] == "jdoe.shares" and r["user_id"] == "6800000000000000001" and r["name"] == "Jane"
    assert r["relation"] == "shared the link" and r["avatar_url"] == "https://p16.test/a.jpg"
    assert r["details"]["Country"] == "Germany" and r["details"]["Device"] == "android"
    assert r["details"]["Shared through"] == "copy" and r["date"] == "2023-11-14 22:13:20 UTC"
    assert r["entities"]["username"] == ["jdoe.shares"]
    # a link that no longer opens a video says so
    assert "no longer opens" in fails("https://vm.tiktok.com/ZMgone/", {
        "https://vm.tiktok.com/": Answer(200, "", "https://www.tiktok.com/")})


def test_instagram_names_who_shared_while_the_link_is_fresh():
    page = '"user_for_shid_logged_out":{"id":"4242","username":"jdoe.pics","full_name":"Jane Doe","profile_pic_url":"https%3A%2F%2Fcdn.test%2Fp.jpg"}'
    link = "https://www.instagram.com/reel/Cjdoe_1/?igsh=MWQ1ZGUxMzBkMA=="
    r = read(link, {"https://www.instagram.com/": Answer(200, page)})
    assert (r["username"], r["name"], r["avatar_url"]) == ("jdoe.pics", "Jane Doe", "https://cdn.test/p.jpg")
    assert "few days" in fails(link, {"https://www.instagram.com/": Answer(200, "<html></html>")})


def test_pinterest_follows_the_short_link_to_its_invite():
    hops = {"https://api.pinterest.com/url_shortener/4AbCdEf/redirect/":
            moved("https://www.pinterest.com/pin/111222/sent/?invite_code=abc123def&sender=1")}
    client = FakeClient({"https://www.pinterest.com/resource/InviteCodeMetadataResource/get/": Answer(200, {
        "resource_response": {"data": {"sender": {"id": "77", "username": "jdoepins", "full_name": "Jane D",
                                                  "image_large_url": "https://i.test/j.jpg"}}}})})
    r = asyncio.run(share_links.lookup("https://pin.it/4AbCdEf", client, FakeClient(hops)))
    assert r["username"] == "jdoepins" and r["profile_url"] == "https://www.pinterest.com/jdoepins/"
    assert "invite_code%22%3A+%22abc123def" in client.asked[0][1]
    assert "invite code" in fails("https://pin.it/4AbCdEf", {}, {
        "https://api.pinterest.com/": moved("https://www.pinterest.com/pin/111222/")})


def test_substack_names_whose_referral_link_it_is():
    data = {"referringUser": {"id": 9, "name": "Jane Doe", "handle": "jdoe", "photo_url": "https://s.test/j.png",
                              "profile_set_up_at": "2024-02-01T10:00:00.000Z"}}
    page = f"<script>window._preloads = JSON.parse({json.dumps(json.dumps(data))})</script>"
    r = read("https://jdoe.substack.com/p/hello?r=2ab3c", {"https://jdoe.substack.com/": Answer(200, page)})
    assert (r["username"], r["name"]) == ("jdoe", "Jane Doe")
    assert r["details"]["Profile made"] == "2024-02-01 10:00:00 UTC"


def test_reddit_gives_the_posts_author_and_says_it_isnt_the_sharer():
    hops = {"https://www.reddit.com/r/pics/s/AbC123xyz":
            moved("https://www.reddit.com/r/pics/comments/1abcde/my_cat/?share_id=x")}
    r = read("https://www.reddit.com/r/pics/s/AbC123xyz", {
        "https://www.reddit.com/r/pics/comments/1abcde/my_cat.json": Answer(200, [
            {"data": {"children": [{"data": {"author": "jdoe_cats", "subreddit": "pics", "title": "My cat"}}]}}])}, hops)
    assert r["username"] == "jdoe_cats" and r["relation"] == "posted it"
    assert "doesn't say who shared" in r["note"]


def test_a_discord_invite_names_who_made_it():
    body = {"guild": {"id": "1000000000000000000", "name": "Jdoe club"}, "approximate_member_count": 40,
            "inviter": {"id": "80351110224678912", "username": "jdoe", "global_name": "Jane", "avatar": "a_abc"}}
    r = read("https://discord.gg/jdoe-club", {"https://discord.com/api/v9/invites/jdoe-club": Answer(200, body)})
    assert (r["username"], r["user_id"], r["name"]) == ("jdoe", "80351110224678912", "Jane")
    assert r["avatar_url"].endswith("/a_abc.gif") and r["details"]["Account made"] == "2015-08-10 17:26:37 UTC"
    assert r["details"]["Server"] == "Jdoe club"
    assert "server's own link" in fails("https://discord.gg/jdoe-club", {
        "https://discord.com/": Answer(200, {"guild": {"id": "1", "name": "Jdoe club"}})})
    assert "expired" in fails("https://discord.gg/gone", {"https://discord.com/": Answer(404, {"code": 10006})})


def test_links_read_from_themselves():
    r = read("https://discord.com/channels/1000000000000000000/1100000000000000000/1200000000000000000", {})
    assert r["details"]["Kind"] == "Server message" and r["details"]["Message sent"] == "2024-01-25 08:51:34 UTC"
    r = read(f"https://t.me/joinchat/{invite(123456789, 1407653784)}", {})
    assert r["user_id"] == "123456789" and r["entities"]["telegram_id"] == ["123456789"]
    assert r["details"]["As a channel or supergroup"] == "-1001407653784"
    assert "user_id" not in read(f"https://t.me/joinchat/{invite(0, 55)}", {})
    assert "random" in fails("https://t.me/+AbCdEfGhIjKlMnOp", {})
    assert read("https://t.me/c/1407653784/12", {})["details"]["Channel ID"] == "-1001407653784"
    for path, email in [("jane_doe_contoso_com", "jane.doe@contoso.com"), ("john_smith_jdoe_co_uk", "john.smith@jdoe.co.uk"),
                        ("jane_contoso_onmicrosoft_com", "jane@contoso.onmicrosoft.com")]:
        r = read(f"https://contoso-my.sharepoint.com/:x:/g/personal/{path}/EabC", {})
        assert r["email"] == email and r["entities"]["email"] == [email]


def test_shared_chats_name_who_shared_them():
    r = read("https://chatgpt.com/share/0123abcd-0000-4000-8000-0123456789ab", {"https://chatgpt.com/": Answer(
        200, '<meta property="og:description" content="Shared by Jane Doe via ChatGPT">')})
    assert r["name"] == "Jane Doe" and r["entities"]["name"]
    r = read("https://claude.ai/share/0123abcd-0000-4000-8000-0123456789ab", {"https://claude.ai/api/chat_snapshots/": Answer(
        200, {"creator": {"full_name": "Jane Doe", "uuid": "11111111-2222-3333-4444-555555555555"}})})
    assert r["name"] == "Jane Doe" and r["user_id"] == "11111111-2222-3333-4444-555555555555"
    assert "browser check" in fails("https://claude.ai/share/0123abcd-0000-4000-8000-0123456789ab", {
        "https://claude.ai/": Answer(403, "<html>Just a moment...</html>")})


def test_a_google_file_names_its_owner():
    file_id = "1JdoeSheet00000000000000000000xyz"
    body = {"title": "Budget", "mimeType": "application/vnd.google-apps.spreadsheet",
            "createdDate": "2024-03-01T09:00:00.000Z", "modifiedDate": "2024-04-01T09:00:00.000Z",
            "permissions": [{"id": "anyoneWithLink", "type": "anyone", "role": "reader", "withLink": True},
                            {"id": "112233445566778899001", "name": "Jane Doe", "emailAddress": "jane.doe@jdoe-mail.test",
                             "role": "owner", "photoLink": "https://lh3.test/j.jpg"},
                            {"id": "998877665544332211001", "name": "John Roe", "emailAddress": "jroe@example.org",
                             "role": "writer"}]}
    client = FakeClient({f"https://clients6.google.com/drive/v2beta/files/{file_id}": Answer(200, body)})
    r = asyncio.run(share_links.lookup(f"https://docs.google.com/spreadsheets/d/{file_id}/edit", client, FakeClient({})))
    assert (r["name"], r["email"], r["user_id"]) == ("Jane Doe", "jane.doe@jdoe-mail.test", "112233445566778899001")
    assert r["details"]["File"] == "Budget" and r["details"]["Anyone with the link can"] == "reader"
    assert r["others"] == [{"name": "John Roe", "email": "jroe@example.org", "role": "writer"}]
    assert r["entities"]["gaia_id"] == ["112233445566778899001"]
    assert set(r["entities"]["email"]) == {"jane.doe@jdoe-mail.test", "jroe@example.org"}
    assert r["link"] == f"https://docs.google.com/spreadsheets/d/{file_id}"
    assert "isn't shared" in fails(f"https://drive.google.com/file/d/{file_id}/view", {"https://clients6": Answer(404, {})})


def test_a_notion_page_names_who_edited_it():
    page = "0123456789abcdef0123456789abcdef"
    jane, john = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"

    def notion(method, url, payload):
        if url.endswith("getPublicPageData"):
            return Answer(200, {"spaceId": "s1", "spaceName": "Jdoe workspace", "spaceDomain": "jdoe"})
        if url.endswith("loadPageChunk"):
            return Answer(200, {"recordMap": {"block": {page: {"value": {"created_by_id": jane, "last_edited_by_id": john}}}}})
        return Answer(200, {"recordMap": {"notion_user": {
            jane: {"value": {"value": {"id": jane, "name": "Jane Doe", "email": "jane@jdoe.test"}}},
            john: {"value": {"value": {"id": john, "given_name": "John", "family_name": "Roe"}}}}}})
    r = read(f"https://www.notion.so/Plans-{page}", {"https://www.notion.so/api/v3/": notion})
    assert (r["name"], r["email"]) == ("Jane Doe", "jane@jdoe.test") and r["others"][0]["name"] == "John Roe"
    assert r["details"]["Workspace"] == "Jdoe workspace"
    assert "isn't public" in fails(f"https://www.notion.so/{page}", {"https://www.notion.so/": Answer(400, {"errorId": "x"})})


def test_a_commit_names_its_author():
    # GitHub's API names the author and the account the commit is linked to
    r = read("https://github.com/jdoe/dots/commit/0a1b2c3d4e5f", {
        "https://api.github.com/repos/jdoe/dots/commits/0a1b2c3d4e5f": Answer(200, {
            "commit": {"author": {"name": "Jane Doe", "email": "jane@jdoe.dev", "date": "2024-01-02T09:00:00Z"},
                       "message": "Add dots\n\nmore"},
            "author": {"login": "jdoe", "html_url": "https://github.com/jdoe"}})})
    assert (r["name"], r["email"], r["username"], r["relation"]) == ("Jane Doe", "jane@jdoe.dev", "jdoe", "wrote the commit")
    assert r["details"]["Message"] == "Add dots"
    # without the API (its hourly limit), the commit's .patch
    patch = "From 0a1b2c Mon Sep 17 00:00:00 2001\nFrom: \"Doe, Jane\" <jane@jdoe.dev>\nDate: Tue, 2 Jan 2024 10:00:00 +0100\n"
    r = read("https://github.com/jdoe/dots/commit/0a1b2c3d4e5f", {
        "https://api.github.com/": Answer(403, {"message": "API rate limit exceeded"}),
        "https://github.com/jdoe/dots/commit/0a1b2c3d4e5f.patch": Answer(200, patch)})
    assert (r["name"], r["email"]) == ("Doe, Jane", "jane@jdoe.dev")
    noreply = "From: Jane <12345+jdoe@users.noreply.github.com>\n"
    r = read("https://github.com/jdoe/dots/pull/3/commits/0a1b2c3d4e5f", {
        "https://api.github.com/": Answer(403, {}), "https://github.com/": Answer(200, noreply)})
    assert r["username"] == "jdoe" and "private address" in r["note"]
    r = read("https://gitlab.com/jdoe/group/dots/-/commit/0a1b2c3d", {
        "https://gitlab.com/jdoe/group/dots/-/commit/0a1b2c3d.patch": Answer(200, "From: Jane <jane@jdoe.dev>\n")})
    assert r["site"] == "GitLab" and r["details"]["Repository"] == "jdoe/group/dots"
    assert "private" in fails("https://github.com/jdoe/secret/commit/0a1b2c3", {})
    assert "private" in fails("https://github.com/jdoe/secret/commit/0a1b2c3", {"https://api.github.com/": Answer(403, {})})


def test_a_github_profile_gives_the_addresses_of_its_commits():
    events = [{"type": "PushEvent", "payload": {"commits": [
        {"author": {"email": "jane@jdoe.dev", "name": "Jane Doe"}},
        {"author": {"email": "1+jdoe@users.noreply.github.com", "name": "Jane"}},
        {"author": {"email": "work@jdoe-corp.test", "name": "J. Doe"}}]}}, {"type": "WatchEvent"}]
    r = read("https://github.com/jdoe", {"https://api.github.com/users/jdoe/events/public": Answer(200, events)})
    assert r["email"] == "jane@jdoe.dev" and r["others"] == [{"email": "work@jdoe-corp.test", "name": "J. Doe"}]
    assert r["details"]["Private addresses"] == ["1+jdoe@users.noreply.github.com"]
    assert "60 an hour" in fails("https://github.com/jdoe", {"https://api.github.com/": Answer(403, {})})


def test_many_links_each_say_what_they_found_or_why_not():
    rows = asyncio.run(share_links.lookup_many(
        ["https://discord.gg/gone", "https://contoso-my.sharepoint.com/:x:/g/personal/jane_doe_contoso_com/E"],
        FakeClient({"https://discord.com/": Answer(404, {})}), FakeClient({})))
    assert rows[0] == {"link": "https://discord.gg/gone", "site": "Discord",
                       "error": "Discord says this invite doesn't exist or has expired"}
    assert rows[1]["email"] == "jane.doe@contoso.com"


# ---------------------------------------------------------------------------
# The module, the cards, and links read on their own
# ---------------------------------------------------------------------------
READING = {"link": "https://discord.gg/jdoe-club", "site": "Discord", "relation": "made the invite",
           "username": "jdoe", "user_id": "80351110224678912", "entities": {"username": ["jdoe"]}}


def test_the_page_and_its_answers(client, investigation, monkeypatch):
    assert client.get("/share-link").status_code == 200
    answer = client.get("/api/share-link/lookup", params={"link": "https://example.com/page"})
    assert answer.status_code == 422 and "Not a link this can read" in answer.json()["detail"]

    async def one(link, http, hops=None):
        if "gone" in link:
            raise share_links.ShareLinkError("Discord says this invite doesn't exist or has expired")
        return {**READING, "link": share_links.canonical(link)}
    monkeypatch.setattr(share_links, "lookup", one)
    client.post("/api/investigations/set", data={"investigation_id": investigation})
    answer = client.get("/api/share-link/lookup", params={"link": "discord.gg/gone"})
    assert answer.status_code == 422 and "expired" in answer.json()["detail"]
    answer = client.post("/api/share-link/lookup", json={"links": ["https://discord.gg/jdoe-club", "discord.gg/gone",
                                                                   "https://example.com/x"]})
    data = answer.json()
    assert [r.get("username") or r.get("error")[:7] for r in data["results"]] == ["jdoe", "Discord"]
    assert data["not_read"] == ["https://example.com/x"] and answer.headers.get("x-investigation-result-id")
    assert client.post("/api/share-link/find", json={"text": "see discord.gg/jdoe-club"}).json() == {
        "links": ["https://discord.gg/jdoe-club"]}


def save(investigation, service, result, parent=None, partial=False):
    from services.investigation_service import investigation_service
    return investigation_service.save_investigation_result(UUID(investigation), service, "messages", {"user_id": 1},
                                                           result, parent_result_id=parent, partial=partial)


def test_share_links_in_a_saved_result_are_read_once_under_it(investigation, monkeypatch):
    from services.investigation_service import investigation_service
    from services.job_manager import job_manager
    asked = []

    async def many(links, http, hops=None):
        asked.append(list(links))
        return [{**READING, "link": link} for link in links]
    monkeypatch.setattr(share_links, "lookup_many", many)
    monkeypatch.setattr(share_link_auto, "enabled", lambda: True)
    text = {"messages": [{"text": "join discord.gg/jdoe-club"}, {"text": "and https://pin.it/4AbCdEf"}]}

    async def run():
        share_link_auto.bind(asyncio.get_running_loop())
        first = save(investigation, "funstat", text)
        await asyncio.gather(*share_link_auto._runs.values())
        # the same links again, a partial save, and a reading itself: nothing more is read
        save(investigation, "funstat", text)
        save(investigation, "funstat", {"text": "https://vm.tiktok.com/ZMjdoe123"}, partial=True)
        save(investigation, "share_link", {"link": "https://vm.tiktok.com/ZMjdoe123"})
        await asyncio.gather(*share_link_auto._runs.values())
        return first
    try:
        first = asyncio.run(run())
    finally:
        share_link_auto.bind(None)
    assert asked == [["https://discord.gg/jdoe-club", "https://pin.it/4AbCdEf"]]
    child = investigation_service.get_result(UUID(investigation), first)["children"][-1]
    assert child["service_name"] == "share_link" and child["parameters"] == {"links": asked[0]}
    job = next(j for j in job_manager.list(investigation) if j["module_id"] == "share_link")
    assert job["status"] == "done" and job["summary"] == "2 of 2 read" and job["value"] == "2 links"
    # the readings of the result's links, for its page
    assert [r["link"] for r in share_link_auto.readings(UUID(investigation), first)] == asked[0]
    # the sharer's card hangs under the link
    cards = investigation_service._load_cards(UUID(investigation))[first]
    assert any(c.get("under") == "share_link:https://discord.gg/jdoe-club" for c in cards)


def test_with_the_setting_off_a_page_still_gets_its_readings(client, investigation, monkeypatch):
    async def many(links, http, hops=None):
        return [{**READING, "link": link} for link in links]
    monkeypatch.setattr(share_links, "lookup_many", many)
    monkeypatch.setattr(share_link_auto, "enabled", lambda: False)
    result_id = save(investigation, "funstat", {"messages": [{"text": "https://discord.gg/jdoe-off"}]})
    assert not share_link_auto._runs
    answer = client.get(f"/api/share-link/for-result/{result_id}", params={"investigation_id": investigation})
    assert [r["link"] for r in answer.json()["results"]] == ["https://discord.gg/jdoe-off"]
    assert client.get("/api/share-link/for-result/../x", params={"investigation_id": investigation}).status_code in (400, 404)


def test_cards_of_a_reading_and_of_sharetraces_old_results():
    from services.investigations.cards import build_cards
    record = {"result_id": "r1", "service_name": "share_link", "method_name": "auto",
              "parameters": {"links": ["https://discord.gg/jdoe-club", "https://docs.google.com/document/d/1JdoeDoc000000000000000000000000"]},
              "result": {"links": 2, "results": [
                  READING,
                  {"link": "https://docs.google.com/document/d/1JdoeDoc000000000000000000000000", "site": "Google",
                   "relation": "owns the file", "name": "Jane Doe", "email": "jane.doe@jdoe-mail.test",
                   "entities": {"email": ["jane.doe@jdoe-mail.test"]}}]}}
    account, person = build_cards(record)
    assert account["kind"] == "account" and account["key"] == "account:discord:jdoe"
    assert account["under"] == "share_link:https://discord.gg/jdoe-club" and account["relation"] == "made the invite"
    assert person["kind"] == "person" and "email:jane.doe@jdoe-mail.test" in person["own"]
    old = {"result_id": "r2", "service_name": "sharetrace", "method_name": "enrich_links", "parameters": {"links": []},
           "result": {"total_links": 1, "results": [{"url": "https://vm.tiktok.com/ZMold", "platform": "tiktok",
                                                     "data": {"username": "jdoe.old", "nickname": "Jane"}}]}}
    (card,) = build_cards(old)
    assert card["key"] == "account:tiktok:jdoe.old" and card["subtitle"] == "Jane"


# ---------------------------------------------------------------------------
# Readers beyond ShareTrace's
# ---------------------------------------------------------------------------
FORM_ID = base64.urlsafe_b64encode(
    UUID("a1b2c3d4-0000-4000-8000-00000000c0de").bytes_le + UUID("66666666-7777-4888-9999-aaaaaaaaaaaa").bytes_le
    + b"T7V40FQPAMKS7PNDZWG6F1QJG8..").decode().rstrip("=")
TENANT = "https://login.microsoftonline.com/"
REGION = {TENANT: Answer(200, {"tenant_region_scope": "EU"})}


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_new_share_links_keep_the_part_that_names_someone():
    links = {
        f"https://calendar.google.com/calendar/event?eid={b64('ev123abcdef456 jane.doe@m')}&ctz=Europe/Berlin": "google_calendar",
        "https://teams.microsoft.com/l/chat/0/0?users=jane@contoso.test,bob@contoso.test": "teams",
        f"https://forms.office.com/Pages/ResponsePage.aspx?id={FORM_ID}&embed=true": "forms",
        "https://outlook.office365.com/owa/calendar/Sales@contoso.test/bookings/": "bookings",
        "https://www.icloud.com/sharedalbum/#B0aGWZuqDGQnHrz": "icloud",
        "https://www.icloud.com/iclouddrive/0abCDefGhIJkLmnOPqrsTUvwx#Plans": "icloud",
        "https://1drv.ms/f/c/0123456789abcdef/EgJdoeToken?e=abc": "onedrive",
        "https://s.team/p/cdfg-hjkm/ABCDEFGH": "steam",
        "https://go.bsky.app/JdoePk1": "bluesky",
        "https://xhslink.com/a/AbCd1234": "xiaohongshu",
        "https://www.linkedin.com/posts/jdoe_plans-activity-7254000000000000000-AbCd?utm_source=share&rcm=ACoAAB0jdoe123456": "linkedin",
    }
    for link, site in links.items():
        cut = norm_share_link(link)
        assert cut and share_links.site_of(cut) == site, link
    # what names the person stays in the link; what doesn't is cut
    assert norm_share_link(next(iter(links))).endswith(b64("ev123abcdef456 jane.doe@m"))
    assert "rcm=ACoAAB0jdoe123456" in norm_share_link(list(links)[-1])
    assert norm_share_link("https://s.team/p/cdfg-hjkm/ABCDEFGH") == "https://s.team/p/cdfg-hjkm"
    # a Xiaohongshu link keeps when it was copied (after appuid)
    assert norm_share_link("https://www.xiaohongshu.com/user/profile/5a1b2c3d4e5f60718293a4b5?xhsshare=CopyLink"
                           "&appuid=60a1b2c3d4e5f60718293a4c&apptime=1736785199").endswith("&apptime=1736785199")
    # a LinkedIn post without its sharer, a calendar page and Teams' home are not share links
    for link in ["https://www.linkedin.com/posts/jdoe_plans-activity-7254000000000000000-AbCd",
                 "https://calendar.google.com/calendar/u/0/r", "https://teams.microsoft.com/",
                 "https://www.icloud.com/", "https://bsky.app/profile/jdoe.test"]:
        assert norm_share_link(link) is None, link


def test_a_calendar_link_holds_the_address_it_was_copied_from():
    r = read(f"https://calendar.google.com/calendar/event?eid={b64('ev123abcdef456 jane.doe@m')}", {})
    assert r["email"] == "jane.doe@gmail.com" and r["relation"] == "copied it from their calendar"
    assert r["details"]["Event ID"] == "ev123abcdef456" and r["entities"]["email"] == ["jane.doe@gmail.com"]
    cal = read("https://calendar.google.com/calendar/u/0?cid=" + base64.b64encode(b"jdoe.cal@jdoe-mail.test").decode(), {})
    assert cal["email"] == "jdoe.cal@jdoe-mail.test" and cal["relation"] == "owns the calendar"
    group = read(f"https://calendar.google.com/calendar/event?eid={b64('ev1abcdef c_abc123@g')}", {})
    assert "email" not in group and group["details"]["Calendar"] == "c_abc123@group.calendar.google.com"
    assert "calendar's address" in fails("https://calendar.google.com/calendar/event?eid=!!!", {})


def test_teams_links_name_the_organizer_or_the_people_in_the_chat():
    context = json.dumps({"Tid": "a1b2c3d4-0000-4000-8000-00000000c0de", "Oid": "11111111-2222-3333-4444-555555555555"})
    from urllib.parse import quote
    meeting = read(f"https://teams.microsoft.com/l/meetup-join/19%3ameeting_Abc%40thread.v2/0?context={quote(context)}",
                   REGION)
    assert meeting["user_id"] == "11111111-2222-3333-4444-555555555555" and meeting["relation"] == "organized the meeting"
    assert meeting["details"]["Organization (tenant) ID"] == "a1b2c3d4-0000-4000-8000-00000000c0de"
    assert meeting["details"]["Organization's region"] == "Europe"
    chat = read("https://teams.microsoft.com/l/chat/0/0?users=Jane@contoso.test,bob@contoso.test&topicName=Plans", {})
    assert chat["email"] == "jane@contoso.test" and chat["others"] == [{"email": "bob@contoso.test", "role": "in the chat"}]
    assert chat["entities"]["email"] == ["jane@contoso.test", "bob@contoso.test"]


def test_a_form_id_holds_its_organization_and_owner():
    r = read(f"https://forms.office.com/Pages/ResponsePage.aspx?id={FORM_ID}", REGION)
    assert r["user_id"] == "66666666-7777-4888-9999-aaaaaaaaaaaa"
    assert r["details"]["Organization (tenant) ID"] == "a1b2c3d4-0000-4000-8000-00000000c0de"
    # a short link is followed to its form
    short = read("https://forms.office.com/r/AbCd1234", REGION,
                 {"https://forms.office.com/r/": moved(f"https://forms.office.com/Pages/ResponsePage.aspx?id={FORM_ID}")})
    assert short["user_id"] == r["user_id"] and short["opened"].endswith(FORM_ID)
    personal = base64.urlsafe_b64encode(UUID(share_links.CONSUMER_TENANT).bytes_le + bytes(8) + b"\x01" * 8 + b"x").decode()
    mine = read(f"https://forms.office.com/Pages/ResponsePage.aspx?id={personal}", {})
    assert mine["details"] == {"Account": "a personal Microsoft account"}


def test_a_bookings_link_holds_its_mailbox():
    r = read("https://outlook.office365.com/owa/calendar/Sales@contoso.test/bookings/", {})
    assert r["email"] == "sales@contoso.test" and r["site"] == "Microsoft Bookings"


ALBUM = "https://p36-sharedstreams.icloud.com/B0aGWZuqDGQnHrz/sharedstreams/webstream"


def test_an_icloud_album_names_its_owner_and_who_added_photos():
    calls = []

    def album(method, url, body):
        calls.append(url)
        if url.startswith("https://p36-"):           # the album lives on another server
            return Answer(330, {}, headers={"x-apple-mme-host": "p71-sharedstreams.icloud.com"})
        return Answer(200, {"streamName": "Trip", "userFirstName": "Jane", "userLastName": "Doe", "photos": [
            {"contributorFullName": "Jane Doe", "dateCreated": "2026-05-01T10:00:00Z"},
            {"contributorFullName": "Bob Roe", "dateCreated": "2026-05-02T10:00:00Z"}]})
    r = read("https://www.icloud.com/sharedalbum/#B0aGWZuqDGQnHrz", {"https://p": album})
    assert calls[0] == ALBUM and calls[1].startswith("https://p71-sharedstreams.icloud.com/B0aGWZuqDGQnHrz/")
    assert r["name"] == "Jane Doe" and r["details"]["Album"] == "Trip" and r["details"]["Photos"] == 2
    assert r["others"] == [{"name": "Bob Roe", "role": "added photos"}]
    assert "no such album" in fails("https://www.icloud.com/sharedalbum/#B0aGWZuqDGQnHrz", {"https://p": Answer(404, {})})


def test_an_icloud_file_names_its_owner():
    owner = {"userRecordName": "_abc123", "nameComponents": {"givenName": "Jane", "familyName": "Doe"},
             "lookupInfo": {"emailAddress": "jane.doe@icloud.test"}}
    answer = {"results": [{"ownerIdentity": owner, "share": {"participants": [
        {"userIdentity": owner}, {"userIdentity": {"userRecordName": "_x", "nameComponents": {"givenName": "Bob", "familyName": "Roe"}}}]}}]}
    r = read("https://www.icloud.com/iclouddrive/0abCDefGhIJkLmnOPqrsTUvwx#Plans_2026",
             {"https://ckdatabasews.icloud.com/": Answer(200, answer)})
    assert r["name"] == "Jane Doe" and r["email"] == "jane.doe@icloud.test" and r["details"]["Title"] == "Plans 2026"
    assert r["others"] == [{"name": "Bob Roe", "role": "shared with"}] and r["entities"]["name"] == ["Jane Doe", "Bob Roe"]
    assert "invited people" in fails("https://www.icloud.com/notes/0abCDefGhIJkLmnOPqrsTUvwx",
                                     {"https://ckdatabasews.icloud.com/": Answer(200, {"results": [{}]})})


def test_a_onedrive_link_names_its_owner():
    item = {"name": "plans.docx", "createdDateTime": "2026-05-01T10:00:00Z",
            "shared": {"owner": {"user": {"displayName": "Jane Doe", "id": "0123456789abcdef"}}},
            "createdBy": {"user": {"displayName": "Jane Doe"}}, "lastModifiedBy": {"user": {"displayName": "Bob Roe"}}}
    answers = {"https://api-badgerp.svc.ms/": Answer(200, {"token": "TKN"}),
               "https://my.microsoftpersonalcontent.com/": Answer(200, item)}
    r = read("https://1drv.ms/w/c/0123456789abcdef/EgJdoeToken?e=abc", answers)
    assert r["user_id"] == "0123456789abcdef" and r["name"] == "Jane Doe"
    assert r["details"] == {"File": "plans.docx", "Made": "2026-05-01 10:00:00 UTC", "Last changed by": "Bob Roe"}
    # the CID is in the link even when OneDrive won't say more
    bare = read("https://1drv.ms/w/c/0123456789abcdef/EgJdoeToken", {})
    assert bare["user_id"] == "0123456789abcdef" and "name" not in bare


def test_a_steam_invite_is_its_account():
    assert share_links.steam_invite_id("cdfg-hjkm") == 76561198265685624      # each letter is one hex digit of the account ID
    xml = ("<profile><steamID><![CDATA[jdoe]]></steamID><customURL><![CDATA[jdoe_games]]></customURL>"
           "<avatarFull><![CDATA[https://avatars.test/j.jpg]]></avatarFull><realname><![CDATA[Jane]]></realname>"
           "<memberSince>May 1, 2020</memberSince></profile>")
    r = read("https://s.team/p/cdfg-hjkm/ABCDEFGH", {"https://steamcommunity.com/profiles/76561198265685624": Answer(200, xml)})
    assert r["user_id"] == "76561198265685624" and r["username"] == "jdoe_games" and r["name"] == "jdoe"
    assert r["profile_url"] == "https://steamcommunity.com/id/jdoe_games" and r["details"]["Account ID"] == 305419896
    # without the profile, the decoded account still stands
    assert read("https://s.team/p/cdfg-hjkm", {})["profile_url"] == "https://steamcommunity.com/profiles/76561198265685624"


def test_a_bluesky_starter_pack_names_its_maker():
    hops = {"https://go.bsky.app/JdoePk1": moved("https://bsky.app/start/did:plc:jdoe123/3kabc")}
    answers = {"https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile": Answer(200, {
                   "did": "did:plc:jdoe123", "handle": "jdoe.test", "displayName": "Jane", "followersCount": 40}),
               "https://public.api.bsky.app/xrpc/app.bsky.graph.getStarterPack": Answer(200, {
                   "starterPack": {"record": {"name": "Geology"}, "joinedAllTimeCount": 9}})}
    r = read("https://go.bsky.app/JdoePk1", answers, hops)
    assert r["username"] == "jdoe.test" and r["user_id"] == "did:plc:jdoe123" and r["relation"] == "made the starter pack"
    assert r["details"] == {"Followers": 40, "Starter pack": "Geology", "Joined through it": 9}


def test_a_xiaohongshu_link_names_who_copied_it():
    target = ("https://www.xiaohongshu.com/discovery/item/5a1b2c3d4e5f60718293a4b5?xhsshare=CopyLink"
              "&appuid=60a1b2c3d4e5f60718293a4c&apptime=1700000000")
    r = read("https://xhslink.com/a/AbCd1234", {}, {"https://xhslink.com/": moved(target)})
    assert r["user_id"] == "60a1b2c3d4e5f60718293a4c" and r["relation"] == "shared the link"
    assert r["profile_url"].endswith("/60a1b2c3d4e5f60718293a4c") and r["date"] == "2023-11-14 22:13:20 UTC"
    assert r["details"] == {"Shared via": "CopyLink", "Note shared": "5a1b2c3d4e5f60718293a4b5"}
    assert "copied in the app" in fails("https://xhslink.com/a/AbCd1234", {}, {
        "https://xhslink.com/": moved("https://www.xiaohongshu.com/discovery/item/5a1b2c3d4e5f60718293a4b5")})


def test_a_linkedin_post_copied_with_its_share_button_names_the_copier():
    link = ("https://www.linkedin.com/posts/jdoe_plans-activity-7254000000000000000-AbCd"
            "?utm_source=share&utm_medium=member_desktop&rcm=ACoAAB0jdoe123456")
    page = ('<script type="application/ld+json">{"author": {"name": "Jane Doe", "url": "https://www.linkedin.com/in/jdoe"},'
            ' "headline": "Plans"}</script>')
    r = read(link, {"https://www.linkedin.com/posts/": Answer(200, page)})
    assert r["user_id"] == "ACoAAB0jdoe123456" and r["relation"] == "shared the link"
    assert r["profile_url"] == "https://www.linkedin.com/in/ACoAAB0jdoe123456"
    assert r["others"] == [{"name": "Jane Doe", "role": "posted it"}]
    assert r["details"]["Posted"] == "2024-10-21 05:26:12 UTC" and r["details"]["Post"] == "Plans"
    # LinkedIn's wall doesn't hide the copier
    walled = read(link, {"https://www.linkedin.com/posts/": Answer(999, "")})
    assert walled["user_id"] == "ACoAAB0jdoe123456" and "others" not in walled


def test_cards_of_the_new_people_sites():
    from services.investigations.cards import build_cards
    record = {"result_id": "r3", "service_name": "share_link", "method_name": "lookup", "parameters": {},
              "result": {"link": "https://teams.microsoft.com/l/chat/0/0?users=jane@contoso.test", "site": "Microsoft Teams",
                         "relation": "the chat is with", "email": "jane@contoso.test",
                         "entities": {"email": ["jane@contoso.test"]}}}
    (card,) = build_cards(record)
    assert card["kind"] == "person" and "email:jane@contoso.test" in card["own"]
    steam = {"result_id": "r4", "service_name": "share_link", "method_name": "lookup", "parameters": {},
             "result": {"link": "https://s.team/p/cdfg-hjkm", "site": "Steam", "relation": "made the invite",
                        "user_id": "76561198265685624", "username": "jdoe_games", "entities": {}}}
    (card,) = build_cards(steam)
    assert card["kind"] == "account" and card["key"] == "account:steam:jdoe_games"


LOOM_PAGE = ('<script>window.__APOLLO_STATE__ = {"RegularUserVideo:abc": {"owner_id": 77, "name": "Plans walkthrough",'
             ' "createdAt": "2026-05-01T10:00:00Z", "owner": {"__ref": "RegularUser:77"}, "organization": null},'
             ' "RegularUser:77": {"id": "77", "first_name": "Jane", "display_name": "Jane Doe", "avatars": [{"__ref":'
             ' "Avatar:{\\"thumb\\":\\"https://secure.gravatar.com/avatar/0123456789abcdef0123456789abcdef?d=x\\"}"}]}};'
             '</script>')


def test_a_loom_video_names_who_recorded_it():
    r = read("https://www.loom.com/share/0123456789abcdef0123456789abcdef?sid=x",
             {"https://www.loom.com/share/": Answer(200, LOOM_PAGE)})
    assert r["name"] == "Jane Doe" and r["user_id"] == "77" and r["relation"] == "recorded the video"
    assert r["details"] == {"Video": "Plans walkthrough", "Recorded": "2026-05-01 10:00:00 UTC",
                            "Gravatar hash": "0123456789abcdef0123456789abcdef"}
    assert r["entities"]["name"] == ["Jane Doe"]
    assert "no such video" in fails("https://www.loom.com/share/0123456789abcdef0123456789abcdef",
                                    {"https://www.loom.com/share/": Answer(404, "gone")})


def test_a_box_link_names_its_owners_box_account():
    page = ('<script>Box.postStreamData = {"/app-api/enduserapp/shared-item": {"itemID": 5, "itemType": "file"},'
            ' "/app-api/enduserapp/item/f_5": {"items": [{"type": "file", "name": "plans.pdf", "userID": 229000001,'
            ' "ownerEnterpriseID": 4512}]}};</script>')
    r = read("https://jdoe-corp.box.com/s/abcdefghij0123456789abcd", {"https://jdoe-corp.box.com/s/": Answer(200, page)})
    assert r["user_id"] == "229000001" and r["relation"] == "owns the file"
    assert r["details"] == {"Name": "plans.pdf", "Organization": "jdoe-corp", "Enterprise ID": 4512}
    assert norm_share_link("https://app.box.com/s/abcdefghij0123456789abcd") == "https://app.box.com/s/abcdefghij0123456789abcd"
    assert "owns it" in fails("https://app.box.com/s/abcdefghij0123456789abcd",
                              {"https://app.box.com/s/": Answer(200, '<script>Box.postStreamData = {"x": {}};</script>')})
