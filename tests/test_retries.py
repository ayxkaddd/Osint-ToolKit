"""A retry's answers join the result it retried instead of being saved as another one."""
import asyncio
import json
import re

import pytest

from services import email_accounts, email_finder, phone_accounts
from services.investigation_service import investigation_service
from services.investigations.retries import MERGERS
from utils.stream_reducers import reduce_username_search


def _site(site, status, **more):
    return {"event_type": "site_result", "data": {"id": site, "name": site.title(), "site": f"{site}.com",
                                                  "status": status, **more}}


def _stream(monkeypatch, module, subject, runs):
    """The module's searches answer with ``runs``, one after the other."""
    runs = iter(runs)

    async def search(value, *_args):
        answers = next(runs)
        yield {"event_type": "started", "data": {subject: value, "checks": answers}}
        for event in answers:
            yield event
        yield {"event_type": "completed", "data": {"duration": 1}}
    monkeypatch.setattr(module, "find" if module is email_finder else "search", search)


def _named(response):
    """The saved result the stream names first."""
    return json.loads(re.match(r"event: saved_result\ndata: (.*)\n\n", response.text).group(1))["data"]


def _results(client, investigation):
    return investigation_service.get_investigation_results(investigation)


@pytest.mark.parametrize("module, path, subject, value", [
    (email_accounts, "/api/email-accounts/stream", "email", "jdoe@example.com"),
    (phone_accounts, "/api/phone-accounts/stream", "phone", "+12125550142"),
])
def test_retried_sites_join_the_first_result(client, investigation, monkeypatch, module, path, subject, value):
    _stream(monkeypatch, module, subject, [
        [_site("alpha", "registered"), _site("beta", "error", reason="timeout"),
         _site("gamma", "error", reason="timeout"), _site("delta", "not_registered")],
        [_site("beta", "registered", details={"Name": "J"}), _site("gamma", "error", reason="blocked")],
        [_site("gamma", "not_registered")]])
    ask = {subject: value, "investigation_id": investigation}
    first = _named(client.get(path, params=ask))
    assert first["investigation_id"] == investigation
    for _ in range(2):   # a retry of a retry too
        again = _named(client.get(path, params={**ask, "checks": ["beta"], "retry_of": first["result_id"]}))
        assert again == first

    [entry] = _results(client, investigation)
    record = investigation_service.get_result(investigation, entry["result_id"])
    result = record["result"]
    assert entry["result_id"] == first["result_id"] and record["retried_at"]
    assert "checks" not in record["parameters"]["kwargs"] or not record["parameters"]["kwargs"]["checks"]
    assert [a["id"] for a in result["accounts"]] == ["alpha", "beta"]
    assert {k: sorted(e["id"] for e in v) for k, v in result["checks"].items()} == {"not_registered": ["delta", "gamma"]}
    assert (result["stats"]["sites"], result["stats"]["registered"]) == (4, 2)


def test_a_retry_of_a_deleted_or_other_result_is_saved_on_its_own(client, investigation, monkeypatch):
    _stream(monkeypatch, email_accounts, "email", [[_site("alpha", "error")]] * 3)
    ask = {"email": "jdoe@example.com", "investigation_id": investigation}
    path = "/api/email-accounts/stream"
    first = _named(client.get(path, params=ask))["result_id"]
    other = {**ask, "email": "other@example.com", "retry_of": first}
    client.get(path, params=other)
    assert len(_results(client, investigation)) == 2
    investigation_service.delete_result(investigation, first)
    assert _named(client.get(path, params={**ask, "retry_of": first}))["result_id"] != first
    assert len(_results(client, investigation)) == 2


def test_email_finder_retry_joins_and_an_error_never_replaces_an_answer(client, investigation, monkeypatch):
    def box(domain, status):
        return {"event_type": "mailbox_result", "data": {"provider": "Mail", "email": f"jdoe@{domain}", "status": status}}
    _stream(monkeypatch, email_finder, "username", [
        [box("a.com", "found"), box("b.com", "error"), box("c.com", "error")],
        [box("a.com", "error"), box("b.com", "found"), box("c.com", "not_found")]])
    ask = {"username": "jdoe", "investigation_id": investigation}
    first = _named(client.get("/api/email-finder/stream", params=ask))["result_id"]
    client.get("/api/email-finder/stream", params={**ask, "providers": ["Mail"], "retry_of": first})
    [entry] = _results(client, investigation)
    result = investigation_service.get_result(investigation, entry["result_id"])["result"]
    assert [m["email"] for m in result["mailboxes"]] == ["jdoe@a.com", "jdoe@b.com"]
    assert [e["domain"] for e in result["mailbox_checks"]["not_found"]] == ["c.com"]
    assert (result["stats"]["found"], result["stats"]["errors"]) == (2, 0)


def test_username_sites_and_mailboxes_join():
    def site(name, status):
        return {"event_type": "site_result", "data": {"site_name": name, "status": status, "url": f"https://{name}/jdoe"}}
    start = {"event_type": "search_started", "data": {"username": "jdoe", "total_sites": 4}}
    old = reduce_username_search([start, site("a", "found"), site("b", "error"), site("c", "rate_limited"),
                                  site("d", "not_found")])
    assert old["stats"]["errors"] == 2
    new = reduce_username_search([start, site("b", "found"), site("c", "error")])
    merged = MERGERS["username"](old, new)
    assert [r["site_name"] for r in merged["results"]] == ["a", "b"]
    assert {k: merged["stats"][k] for k in ("total", "found", "errors")} == {"total": 4, "found": 2, "errors": 1}
    # only the email providers asked again: the sites stay as they were
    boxes = reduce_username_search([start, {"event_type": "mailbox_result", "data": {
        "provider": "Mail", "email": "jdoe@a.com", "status": "found"}}])
    merged = MERGERS["username"](merged, boxes)
    assert (len(merged["results"]), len(merged["mailboxes"]), merged["stats"]["errors"]) == (2, 1, 1)


def test_a_retry_that_ends_before_its_search_is_added_when_that_is_saved(investigation):
    """Email providers can be retried while the sites are still being checked."""
    from starlette.requests import Request
    from starlette.responses import StreamingResponse

    from utils.investigation_decorator import RESULT_ID_HEADER, save_investigation

    @save_investigation("username", "lookup_username", stream_reducer=reduce_username_search)
    async def route(events: list):
        async def gen():
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    def request(query):
        return Request({"type": "http", "query_string": query.encode(), "headers": []})

    async def read(response):
        async for _ in response.body_iterator:
            pass

    async def run():
        start = {"event_type": "search_started", "data": {"username": "jdoe"}}
        box = {"provider": "Mail", "email": "jdoe@a.com"}
        inv = f"investigation_id={investigation}"
        search = await route(events=[start, {"event_type": "mailbox_result", "data": {**box, "status": "error"}}],
                             _investigation_request=request(inv), _investigation_response=None)
        result_id = search.headers[RESULT_ID_HEADER]
        retry = await route(events=[start, {"event_type": "mailbox_result", "data": {**box, "status": "found"}}],
                            _investigation_request=request(f"{inv}&retry_of={result_id}"), _investigation_response=None)
        await read(retry)
        assert investigation_service.get_investigation_results(investigation) == []
        await read(search)
        return result_id

    result_id = asyncio.run(run())
    [entry] = investigation_service.get_investigation_results(investigation)
    result = investigation_service.get_result(investigation, result_id)["result"]
    assert entry["result_id"] == result_id
    assert len(result["mailboxes"]) == 1 and "error" not in result["mailbox_checks"]


def test_running_a_failed_lookup_again_replaces_it(investigation):
    params = {"args": [], "kwargs": {"q": "x"}}

    def save(result):
        return investigation_service.save_retry(investigation, rid, "plug", "run", params, result, whole=True)

    rid = investigation_service.save_investigation_result(investigation, "plug", "run", params,
                                                          {"items": [{"a": 1}, {"a": 2}], "error": "limit"})
    items = lambda: len(investigation_service.get_result(investigation, rid)["result"]["items"])  # noqa: E731
    assert save({"items": [], "error": "limit"}) == rid and items() == 2   # failed with less: the earlier stays
    assert save({"items": [{"a": 1}]}) == rid and items() == 1
    assert investigation_service.save_retry(investigation, rid, "plug", "run", {"args": [], "kwargs": {"q": "y"}},
                                            {"items": []}, whole=True) is None
    assert len(investigation_service.get_investigation_results(investigation)) == 1


def test_a_job_run_again_names_the_failed_result(client, investigation, monkeypatch):
    from uuid import UUID

    from services.job_manager import job_manager
    investigation_service.set_current_investigation(UUID(investigation))
    seen = {}

    async def nothing():
        pass

    def run(job, module, base_url, auth_cookie, rerun_of=None, transport=None):
        seen["rerun_of"] = rerun_of     # when the job is made: its task may start after the answer
        return nothing()
    monkeypatch.setattr(job_manager, "_run", run)
    response = client.post("/api/jobs", json={"module": "email_accounts", "type": "email",
                                              "value": "jdoe@example.com", "rerun_of": "abc"})
    assert response.status_code == 200, response.text
    assert seen == {"rerun_of": "abc"}
