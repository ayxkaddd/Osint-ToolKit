"""Watched identifiers, recipes, pasted lists and pages saved as proof."""
import asyncio
import hashlib
import time
from uuid import UUID

import pytest

from services import page_capture, recipes, watches
from services.bulk_input import read_list
from services.investigation_service import investigation_service as service
from services.job_manager import job_manager
from tests.test_case_views import accounts
from utils.public_hosts import NotPublic, check_public


def result(*names, **details):
    return {"email": "jdoe@example.com", "accounts": [
        {"id": n, "name": n.title(), "site": f"{n}.com", "category": "x", "method": "signin", "details": details.get(n, {})} for n in names]}


def add(client, inv, **kw):
    body = {"type": "email", "value": "JDoe@example.com", "modules": ["email_accounts"], "every": "daily", **kw}
    return client.post(f"/api/investigations/{inv}/watches", json=body)


def ran(inv, watch, found):
    saved = service.save_investigation_result(UUID(inv), "email_accounts", "search", {"email": "jdoe@example.com"}, found)
    return service.watch_ran(UUID(inv), watch, "email_accounts", "email_accounts", "Email accounts", saved), saved


def test_only_what_was_never_found_before_is_news(client, investigation):
    watch = add(client, investigation).json()["watch"]["id"]
    news, first = ran(investigation, watch, result("github", "spotify", github={"Name": "John Doe"}))
    assert news is None         # the first answer is what is known
    news, second = ran(investigation, watch, result("github", github={"Name": "John Doe"}))
    assert news is None and service.get_result(UUID(investigation), second) is None     # nothing new: not kept
    news, _ = ran(investigation, watch, result("github", "spotify", github={"Name": "John Doe"}))
    assert news is None         # a site that didn't answer once is back
    news, third = ran(investigation, watch, result("github", "spotify", "vimeo", github={"Name": "Johnny Doe"}))
    assert [c["title"] for c in news["cards"]] == ["Vimeo"]
    assert {"title": "Github", "label": "Name", "before": "John Doe", "after": "Johnny Doe"} in news["changed"]
    assert service.get_result(UUID(investigation), first) and service.get_result(UUID(investigation), third)
    listed = client.get(f"/api/investigations/{investigation}/watches").json()["watches"][0]
    assert listed["unseen"] == 1 and "known" not in listed
    client.patch(f"/api/investigations/{investigation}/watches/{watch}", json={"seen": True})
    assert client.get(f"/api/investigations/{investigation}/overview").json()["watches"][0]["unseen"] == 0


def test_what_the_case_already_holds_is_known(client, investigation):
    accounts(investigation, "jdoe@example.com", ("github", "x"))
    watch = add(client, investigation).json()["watch"]["id"]
    news, _ = ran(investigation, watch, result("github", "vimeo"))
    assert [c["title"] for c in news["cards"]] == ["Vimeo"]


def test_paid_modules_need_a_yes(client, investigation):
    response = add(client, investigation, modules=["oathnet"])
    assert response.status_code == 409 and "credits" in response.json()["detail"]
    assert add(client, investigation, modules=["oathnet"], allow_paid=True).status_code == 201
    assert add(client, investigation, modules=["ip_info"]).status_code == 400
    assert add(client, investigation, every="hourly").status_code == 400
    assert add(client, investigation, value="nonsense").status_code == 400


def test_when_a_watch_is_due(client, investigation):
    watch = add(client, investigation).json()["watch"]
    due = lambda: [w["id"] for _, w in service.due_watches()]      # noqa: E731
    url = f"/api/investigations/{investigation}/watches/{watch['id']}"
    assert watch["id"] in due()
    service.watch_finished(UUID(investigation), watch["id"])
    assert watch["id"] not in due()
    client.patch(url, json={"run_now": True})
    assert watch["id"] in due()
    client.patch(url, json={"paused": True})
    assert watch["id"] not in due()
    assert client.patch(url, json={"every": "weekly"}).json()["watch"]["every"] == "weekly"
    # the same identifier again changes its watch
    assert add(client, investigation, every="monthly").json()["watch"]["id"] == watch["id"]
    assert client.delete(url).status_code == 200 and client.delete(url).status_code == 404


def test_a_watch_runs_through_the_app_itself(client, app, investigation):
    """The whole way: a job, the module's own route, saved to the watch's case, compared."""
    watch = service.add_watch(UUID(investigation), "phone", "+380501234567", ["phone_info", "hlr"], "daily")
    asyncio.run(watches.run_watch(app, investigation, watch))
    after = service.get_watches(UUID(investigation))[0]
    assert after["runs"]["phone_info"]["error"] is None and after["runs"]["phone_info"]["result_id"]
    assert after["runs"]["hlr"]["error"]        # no key, and it costs
    assert after["next_at"] > after["last_at"] and watches.running is None
    assert [r["service_name"] for r in service.get_investigation_results(UUID(investigation))] == ["phone"]


# --- recipes ---

def test_a_recipe_follows_what_it_finds_and_asks_before_paying(investigation, monkeypatch):
    asked = []

    async def status(module):
        return {"id": module.id, "name": module.name, "ready": module.id != "ghunt", "cost": "paid" if module.id == "oathnet" else "free",
                "cost_note": "", "problems": []}

    async def run_job(job, module, *a):
        asked.append((module.id, job.value))
        found = {"email_accounts": result("github", github={"Username": "jdoe77", "Phone": "+33612346612"})}.get(module.id, {"nothing": 1})
        job.result_id = service.save_investigation_result(UUID(investigation), module.service, "search", {job.entity_type: job.value}, found)
        job.status = "done"
    monkeypatch.setattr(recipes, "module_status", status)
    monkeypatch.setattr(job_manager, "_run", run_job)

    async def go(chosen):
        asked.clear()
        run = recipes.start("email", "email", "jdoe@example.com", investigation, 2, "http://x", "")
        for _ in range(300):
            if run.status == "asking":
                assert [a["module"] for a in run.asking] == ["oathnet"] and ("oathnet", "jdoe@example.com") not in asked
                assert recipes.answer(run.id, chosen)
            if run.status in ("done", "failed"):
                break
            await asyncio.sleep(0.02)
        return run
    run = asyncio.run(go([]))
    assert run.status == "done" and len(run.steps) == 2
    assert ("username", "jdoe77") in asked and not any(m == "oathnet" for m, _ in asked)
    assert run.public()["steps"][0]["skipped"] == ["Google account (GHunt)"]
    # again: what the case holds isn't asked twice, the paid one now runs
    run = asyncio.run(go([0]))
    assert run.status == "done" and asked == [("oathnet", "jdoe@example.com")]


def test_recipes_offered(client):
    offered = client.get("/api/recipes?type=email").json()["recipes"]
    assert offered[0]["id"] == "email" and len(offered[0]["steps"]) == 3
    assert client.get("/api/recipes?type=ip").json()["recipes"] == []
    assert client.delete("/api/recipes/runs/none").status_code == 404
    from services.module_registry import MODULES_BY_ID
    for recipe in recipes.RECIPES:      # every step has a module for what it takes
        for step in recipe["steps"]:
            kinds = step.get("take") or recipe["for"]
            assert all(m in MODULES_BY_ID and set(kinds) & set(MODULES_BY_ID[m].accepts) for m in step["modules"]), step


# --- a pasted list ---

def test_a_list_and_a_csv_are_read():
    found = read_list("jdoe@example.com\n+380501234567\n@durov\nexample.com\njdoe\nJDOE@example.com\n8.8.8.8\n???\n")
    assert [i["type"] for i in found["items"]] == ["email", "phone", "telegram_username", "domain", "username", "ip"]
    assert found["repeated"] == 1 and [u["text"] for u in found["unclear"]] == ["???"]
    table = read_list('name;email;phone\n"Doe, John";jd@example.com;+33612346612\nAnna;anna@example.org;\n')
    assert [(i["type"], i["value"]) for i in table["items"]] == [("email", "jd@example.com"), ("phone", "+33612346612"), ("email", "anna@example.org")]


def test_a_number_without_its_country_is_asked_about():
    found = read_list("050 123 45 67", ["UA"])
    assert not found["items"] and found["unclear"][0]["suggestions"][0]["value"].startswith("+380")


def test_the_pasted_list_page_calls(client, investigation, monkeypatch):
    async def run_job(job, module, *a):
        job.status = "done"
    monkeypatch.setattr(job_manager, "_run", run_job)
    client.post("/api/investigations/set", data={"investigation_id": investigation})
    found = client.post("/api/lookup/list", json={"text": "+380501234567\n+380501234568"}).json()
    assert len(found["items"]) == 2 and "phone_info" in {m["id"] for m in found["modules"]["phone"]}
    lookups = [{"module": "phone_info", "type": i["type"], "value": i["value"]} for i in found["items"]]
    started = client.post("/api/jobs/list", json={"lookups": lookups + [{"module": "hlr", "type": "phone", "value": "+380501234567"}]}).json()
    assert started["started"] == 2 and started["skipped"] == 1
    jobs = client.get(f"/api/jobs?batch={started['batch']}&limit=2000").json()["jobs"]
    assert {j["value"] for j in jobs} == {"+380501234567", "+380501234568"}


# --- a page as proof ---

@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/", "http://localhost/", "http://192.168.0.1/", "http://[::1]/", "file:///etc/passwd",
                                 "http://169.254.169.254/latest/", "http://0x7f000001/", "ftp://example.com/", "http://[::ffff:10.0.0.1]/"])
def test_nothing_on_this_network_is_opened(url):
    with pytest.raises(NotPublic):
        asyncio.run(check_public(url))


def test_a_saved_page_is_kept_with_its_hashes(client, investigation, monkeypatch):
    from datetime import datetime, timezone
    html = b"<html>webmaster@example.net</html>"

    async def capture(url):
        return {"asked": url, "url": url, "title": "jdoe", "status": 200, "at": datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
                "browser": "Chromium 1", "cut": False, "files": [("page.png", b"\x89PNG"), ("page.html", html)]}
    monkeypatch.setattr(page_capture, "capture", capture)
    parent = accounts(investigation, "jdoe@example.com", ("github", "x"))
    saved = client.post(f"/api/investigations/{investigation}/capture",
                        json={"url": "https://github.com/jdoe", "title": "GitHub", "parent_result_id": parent}).json()
    assert saved["result_id"] == parent
    page = service.manual_items(UUID(investigation))[0]
    assert page["files"][1]["sha256"] == hashlib.sha256(html).hexdigest() and "10:00:00 UTC" in page["text"]
    # the page's own addresses aren't taken for the case's
    assert not [e for e in service.get_entities(UUID(investigation)) if e["value"] == "webmaster@example.net"]
    report = client.get(f"/api/investigations/{investigation}/report").text
    assert page["files"][0]["sha256"] in report


def test_a_page_the_case_has_is_not_saved_again(client, investigation, monkeypatch):
    from datetime import datetime, timezone
    opened = []

    async def capture(url):
        opened.append(url)
        return {"asked": url, "url": url, "title": "jdoe", "status": 200, "at": datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
                "browser": "Chromium 1", "cut": False, "files": [("page.png", b"\x89PNG")]}
    monkeypatch.setattr(page_capture, "capture", capture)
    url = f"/api/investigations/{investigation}"
    assert client.get(url + "/captures").json() == {"pages": []}
    first = client.post(url + "/capture", json={"url": "https://github.com/jdoe"}).json()
    again = client.post(url + "/capture", json={"url": "https://GitHub.com/jdoe/"}).json()
    assert not first["already"] and again["already"] and again["result_id"] == first["result_id"] and again["saved_at"]
    assert opened == ["https://github.com/jdoe"]
    assert [p["result_id"] for p in client.get(url + "/captures").json()["pages"]] == [first["result_id"]]
    # asked for, it is: the page may have changed. Both stay
    newer = client.post(url + "/capture", json={"url": "https://github.com/jdoe", "again": True}).json()
    assert not newer["already"] and newer["result_id"] != first["result_id"]
    assert [p["result_id"] for p in client.get(url + "/captures").json()["pages"]] == [first["result_id"], newer["result_id"]]
    assert client.post(url + "/capture", json={"url": "https://github.com/jdoe"}).json()["result_id"] == newer["result_id"]
    assert client.delete(f"{url}/results/{newer['result_id']}").status_code == 200 and opened.pop()
    # another page of the site is another page; and a deleted one can be saved again
    client.post(url + "/capture", json={"url": "https://github.com/jdoe?tab=stars"})
    assert client.delete(f"{url}/results/{first['result_id']}").status_code == 200
    assert not client.post(url + "/capture", json={"url": "https://github.com/jdoe"}).json()["already"]
    assert len(opened) == 3


def test_a_page_that_cannot_be_opened_says_why(client, investigation):
    response = client.post(f"/api/investigations/{investigation}/capture", json={"url": "http://127.0.0.1:8000/settings"})
    assert response.status_code == 502 and "public" in response.json()["detail"]


def test_the_scheduler_stops_with_the_app():
    async def go():
        task = asyncio.create_task(watches.run_forever(None))
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    start = time.perf_counter()
    asyncio.run(go())
    assert time.perf_counter() - start < 2
