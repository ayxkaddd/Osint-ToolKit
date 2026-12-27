"""Originals are kept as they were collected, and the log says what happened to them since."""
import gzip
import json
from uuid import UUID

import pytest

from services.investigation_service import InvestigationService
from services.investigations.custody import read_log, sha256


@pytest.fixture
def store(tmp_path):
    return InvestigationService(results_dir=str(tmp_path / "cases"))


@pytest.fixture
def case(store):
    return store.create_investigation("Case", "about it")


def originals(store, inv):
    folder = store._originals_dir(inv)
    return {p.name: p.read_bytes() for p in folder.glob("*")} if folder.is_dir() else {}


def actions(store, inv):
    return [e["action"] for e in store.read_case_log(inv)[0]]


def lookup(store, inv, domain="site.test", **more):
    return store.save_investigation_result(inv, "whois", "lookup", {"domain": domain}, {"email": f"owner@{domain}"}, **more)


def problems(store, inv):
    return [p["what"] for p in store.check_case(inv, log=False)["problems"]]


def test_an_original_is_never_written_again(store, case):
    rid = lookup(store, case, collection={"started_at": "2026-01-01T00:00:00+00:00", "shortened_by": "reduce_x"})
    first = originals(store, case)
    [data] = [json.loads(gzip.decompress(raw)) for raw in first.values()]
    assert data["result"] == {"email": "owner@site.test"} and data["kind"] == "lookup"
    assert data["collection"]["started_at"] == "2026-01-01T00:00:00+00:00" and data["collection"]["shortened_by"] == "reduce_x"
    assert data["collection"]["finished_at"].endswith("+00:00") and data["collection"]["toolkit"]

    store.set_result_triage(case, rid, "confirmed", "it is them")
    store.set_results_triage(case, [rid], "important")
    for found in ("old", "new"):        # the same follow-up twice: the working copy has the last, both are kept
        store.save_investigation_result(case, "whois", "more", {"domain": "site.test"}, {"found": found}, parent_result_id=rid)
    assert store.save_retry(case, rid, "whois", "lookup", {"domain": "site.test"}, {"email": "second@site.test"}, whole=True) == rid
    now = originals(store, case)
    assert {name: now[name] for name in first} == first and len(now) == 4
    assert [c["result"] for c in store.get_result(case, rid)["children"]] == [{"found": "new"}]
    assert store.get_result(case, rid)["result"] == {"email": "second@site.test"}
    assert actions(store, case) == ["log_started", "collected", "assessed", "assessed", "follow_up", "follow_up", "retried"]
    assert problems(store, case) == []
    told = store.result_custody(case, rid)
    assert len(told["originals"]) == 4 and told["originals"][0]["sha256"] == sha256(first[f"{rid}.json.gz"])


def test_the_log_does_not_name_who_was_searched(store, case):
    rid = lookup(store, case, "secret-person.test")
    store.set_result_triage(case, rid, "confirmed", "secret-person note")
    store.delete_result(case, rid)
    assert b"secret-person" not in store._log_file(case).read_bytes()


def test_assessing_does_not_save_a_new_analysis_over_the_old(store, case):
    history = {"domain": "x.test", "records": [{"registrarName": "NameCheap", "registrantContact": {"email": "jo@owner.test"}}],
               "analysis": {"contacts": ["as it was"]}}
    rid = store.save_investigation_result(case, "whois", "lookup_whois_history", {"domain": "x.test"}, history)
    assert store.get_result(case, rid)["result"]["analysis"] != history["analysis"]       # shown by today's rules
    store.set_result_triage(case, rid, "confirmed", None)
    store.set_results_triage(case, [rid], "important")
    assert store._stored_result(case, rid)["result"] == history
    assert store.get_full_results(case)[0]["result"] == history


def test_changes_are_found(store, case):
    rid, other = lookup(store, case), lookup(store, case, "other.test")
    added = store.add_manual_result(case, "A file", files=[("a.txt", b"as it was")])["result_id"]
    assert store.check_case(case)["problems"] == [] and store.last_check(case)["originals"] == 3
    assert store.last_check(case)["files"] == 1

    path = store._result_file(case, rid).parent.parent / "originals" / f"{rid}.json.gz"
    good = path.read_bytes()
    path.write_bytes(gzip.compress(b"{}"))
    [found] = store.check_case(case)["problems"]
    assert (found["what"], found["result_id"]) == ("changed", rid)
    path.write_bytes(good)

    store._originals_dir(case).joinpath(f"{other}.json.gz").unlink()
    [stored] = store._files_dir(case).iterdir()
    stored.write_bytes(b"changed since")
    found = store.check_case(case)["problems"]
    assert sorted((p["what"], p["result_id"]) for p in found) == sorted([("missing", other), ("changed", added)])


def test_a_changed_or_missing_line_is_found(store, case):
    rid = lookup(store, case)
    store.set_result_triage(case, rid, "confirmed", None)
    store.set_result_triage(case, rid, "false_positive", None)
    log = store._log_file(case)
    lines = log.read_bytes().splitlines(keepends=True)
    assert read_log(b"".join(lines))[1] == []
    assert [p["what"] for p in read_log(b"".join(lines).replace(b'"after":"confirmed"', b'"after":"important"'))[1]] == ["log_changed"]
    assert [p["what"] for p in read_log(b"".join(lines[:2] + lines[3:]))[1]] == ["log_missing"]
    assert read_log(lines[0] + b"\xff{\n" + b"".join(lines[1:]))[1] == [{"what": "log_unreadable", "line": 2}]
    log.write_bytes(lines[0])       # the last lines gone: the original has no line
    assert problems(store, case) == ["not_logged", "no_original"]


def test_a_line_cut_short_is_set_aside(store, case):
    rid = lookup(store, case)
    log = store._log_file(case)
    whole = log.read_bytes()
    log.write_bytes(whole + b'{"n":3,"at":"2026-')
    store.set_result_triage(case, rid, "confirmed", None)
    assert log.read_bytes().startswith(whole) and problems(store, case) == []
    assert actions(store, case)[-1] == "assessed" and len(list(log.parent.glob("log.jsonl.cut-*"))) == 1


def test_an_original_whose_line_was_lost_gets_one(store, case):
    lookup(store, case)
    log = store._log_file(case)
    log.write_bytes(log.read_bytes().splitlines(keepends=True)[0])
    assert store._catch_up_custody(case) == 1 and store._catch_up_custody(case) == 0
    assert actions(store, case) == ["log_started", "logged_late"] and problems(store, case) == []


def test_cases_from_before_are_sealed_as_they_are(store, case):
    import shutil
    rid = lookup(store, case)
    store.add_manual_result(case, "A file", files=[("a.txt", b"as it was")])
    store.set_result_triage(case, rid, "confirmed", None)
    shutil.rmtree(store._originals_dir(case))
    store._log_file(case).unlink()
    before = {p: p.read_bytes() for p in store._inv_dir(case).rglob("*") if p.is_file()}
    assert store._catch_up_custody(case) == 3
    assert all(p.read_bytes() == data for p, data in before.items())
    assert originals(store, case)[f"{rid}.json.gz"] == store._result_file(case, rid).read_bytes()
    assert actions(store, case) == ["log_started", "sealed", "sealed"] and problems(store, case) == []
    # stopped half way: the copies are there, the log isn't
    store._log_file(case).unlink()
    assert store._catch_up_custody(case) == 3 and problems(store, case) == [] and len(originals(store, case)) == 2


def test_deleting_and_restoring(store, case):
    rid = store.add_manual_result(case, "A file", files=[("a.txt", b"as it was")])["result_id"]
    note = store.create_note(case, "Note", "words")
    before = {p.relative_to(store._inv_dir(case)): p.read_bytes() for d in ("results", "originals", "files", "notes")
              for p in (store._inv_dir(case) / d).rglob("*") if p.is_file()}
    assert store.delete_result(case, rid) and store.delete_note(case, note)
    assert not any((store._inv_dir(case) / p).exists() for p in before) and store.get_investigation_results(case) == []
    assert problems(store, case) == []
    items = {i["kind"]: i for i in store.list_deleted()}
    assert items["result"]["name"] == "A file" and items["note"]["name"] == "Note"
    for item in items.values():
        assert store.restore_deleted(item["trash_id"])["investigation_id"] == str(case)
        assert store.restore_deleted(item["trash_id"]) is None
    assert {p: (store._inv_dir(case) / p).read_bytes() for p in before} == before
    assert [r["result_id"] for r in store.get_investigation_results(case)] == [rid] and problems(store, case) == []
    assert store.get_investigation_info(case)["notes_count"] == 1


def test_what_changed_in_the_trash_is_found_once_restored(store, case):
    rid = lookup(store, case)
    store.delete_result(case, rid)
    [path] = store._deleted_dir(case).rglob("originals/*.json.gz")
    path.write_bytes(b"something else")
    store.restore_deleted(store.list_deleted()[0]["trash_id"])
    assert problems(store, case) == ["changed"]


def test_deleting_for_good_leaves_only_the_line(store, case):
    rid = lookup(store, case, "gone.test")
    store.delete_result(case, rid)
    [item] = store.list_deleted()
    assert store.purge_deleted(item["trash_id"]) and not store.purge_deleted(item["trash_id"])
    assert store.list_deleted() == [] and list(store._deleted_dir(case).iterdir()) == []
    assert not any(b"gone.test" in p.read_bytes() for p in store._inv_dir(case).rglob("*") if p.is_file())
    assert actions(store, case)[-2:] == ["deleted", "purged"] and problems(store, case) == []
    assert not store.purge_deleted(f"{case}_../../x") and not store.purge_case("..")


def test_old_deleted_results_are_removed(store, case):
    store.delete_result(case, lookup(store, case))
    store.delete_result(case, lookup(store, case))
    [old, _] = sorted(store._deleted_dir(case).iterdir())
    item = json.loads((old / "item.json").read_text(encoding="utf-8"))
    (old / "item.json").write_text(json.dumps({**item, "deleted_at": "2000-01-01T00:00:00"}), encoding="utf-8")
    store._empty_old_trash()
    assert len(store.list_deleted()) == 1 and actions(store, case)[-1] == "purged"


def test_a_purged_case_leaves_a_line_without_its_name(store, case):
    lookup(store, case)
    store.update_investigation(case, name="Somebody")
    store.delete_investigation(case)
    assert store.purge_case(store.list_trash()[0]["trash_id"])
    raw = (store.results_dir / "deleted.jsonl").read_bytes()
    [line], wrong = read_log(raw)
    assert line["results"] == 1 and line["investigation_id"] == str(case) and not wrong and b"Somebody" not in raw


def test_a_deleted_case_comes_back_whole(store, case):
    lookup(store, case)
    store.delete_investigation(case)
    store.restore_investigation(store.list_trash()[0]["trash_id"])
    assert problems(store, case) == [] and actions(store, case)[-2:] == ["case_deleted", "case_restored"]


def test_moving_takes_the_originals_along(store, case):
    target = store.create_investigation("Other", "")
    rid = store.add_manual_result(case, "A file", files=[("a.txt", b"as it was")])["result_id"]
    store.save_investigation_result(case, "whois", "more", {}, {"a": 1}, parent_result_id=rid)
    before = originals(store, case)
    assert store.move_results(case, target, [rid]) == [rid]
    assert originals(store, target) == before and originals(store, case) == {}
    assert problems(store, case) == problems(store, target) == []
    assert actions(store, case)[-1] == "moved_out" and actions(store, target)[-1] == "moved_in"


def test_files_a_snapshot_shows_stay_and_are_still_checked(store, case):
    rid = store.add_manual_result(case, "A file", files=[("a.txt", b"as it was")])["result_id"]
    store.create_snapshot(case, rid)
    store.delete_result(case, rid)
    assert len(list(store._files_dir(case).iterdir())) == 1 and store.check_case(case)["files"] == 1
    store.restore_deleted(store.list_deleted()[0]["trash_id"])
    assert len(list(store._files_dir(case).iterdir())) == 1 and problems(store, case) == []


def test_lookups_without_an_answer_are_logged(client, investigation, monkeypatch):
    from fastapi import HTTPException

    from routes import whois_routes
    from services.investigation_service import investigation_service as live

    async def refuse(domain):
        raise HTTPException(status_code=502, detail="key=abc refused") if domain == "a.test" else RuntimeError("key=abc")
    monkeypatch.setattr(whois_routes.whois_service, "lookup_whois", refuse)
    for domain in ("a.test", "b.test"):
        assert client.get("/api/domain/whois", params={"domain": domain, "investigation_id": investigation}).status_code >= 500
    lines = [line for line in live.read_case_log(UUID(investigation))[0] if line["action"] == "no_answer"]
    assert [(line["module"], line["query"]) for line in lines] == [("whois", "a.test"), ("whois", "b.test")]
    assert lines[0]["why"] == "HTTP 502" and "key=abc" not in json.dumps(lines)
    assert live.get_investigation_results(UUID(investigation)) == []


def test_how_an_answer_was_collected_is_kept(investigation):
    """Empty answers, streams, and the fields left out of what is saved."""
    import asyncio

    from fastapi.responses import StreamingResponse

    from services.investigation_service import investigation_service as live
    from utils.investigation_decorator import save_investigation

    inv = UUID(investigation)

    def reduce_it(events):
        return {"found": [e["name"] for e in events if "name" in e]}

    @save_investigation("demo", "plain", skip_if=lambda found: not found["names"])
    async def plain(username, investigation_id):
        return {"names": username, "account": {"secret": "s", "access_token": "t"}}

    @save_investigation("demo", "stream", stream_reducer=reduce_it, skip_if=lambda found: not found["found"])
    async def stream(username, investigation_id):
        async def events():
            if username:
                yield f'data: {json.dumps({"name": username})}\n\n'
        return StreamingResponse(events(), media_type="text/event-stream")

    async def run():
        for value in ("jdoe", ""):
            await plain(username=value, investigation_id=investigation, _investigation_request=None, _investigation_response=None)
            answer = await stream(username=value, investigation_id=investigation, _investigation_request=None, _investigation_response=None)
            async for _ in answer.body_iterator:
                pass
    asyncio.run(run())
    lines = live.read_case_log(inv)[0]
    assert [(e["action"], e.get("method"), e.get("why")) for e in lines[1:]] == [
        ("collected", "plain", None), ("collected", "stream", None),
        ("no_answer", "plain", "nothing found"), ("no_answer", "stream", "nothing found")]
    kept = {d["method_name"]: d for raw in originals(live, inv).values() for d in [json.loads(gzip.decompress(raw))]}
    assert kept["plain"]["result"] == {"names": "jdoe", "account": {}}
    assert kept["plain"]["collection"]["fields_removed"] == ["access_token", "secret"]
    assert kept["stream"]["collection"]["shortened_by"] == "reduce_it" and "fields_removed" not in kept["stream"]["collection"]
    assert kept["stream"]["collection"]["started_at"] <= kept["stream"]["collection"]["finished_at"]


def test_the_endpoints(client, investigation):
    from services.investigation_service import investigation_service as live
    rid = lookup(live, UUID(investigation))
    base = f"/api/investigations/{investigation}"
    assert client.get(f"{base}/custody").json() == {"check": None}
    assert client.post(f"{base}/custody/check").json()["check"]["problems_count"] == 0
    shown = client.get(f"{base}/custody?log=1").json()
    assert shown["check"]["originals"] == 1 and [line["action"] for line in shown["lines"]] == ["checked", "collected", "log_started"]
    [original] = client.get(f"{base}/results/{rid}/custody").json()["originals"]
    got = client.get(f"{base}/originals/{original['name']}")
    assert sha256(got.content) == original["sha256"] and "attachment" in got.headers["content-disposition"]
    assert client.get(f"{base}/originals/..%2Flog.jsonl").status_code == 404

    client.delete(f"{base}/results/{rid}")
    [item] = [i for i in client.get("/api/investigations/trash").json()["items"] if i["investigation_id"] == investigation]
    assert item["kind"] == "result"
    assert client.post(f"/api/investigations/trash/{item['trash_id']}/restore").json()["restored"]["id"] == rid
    client.delete(f"{base}/results/{rid}")
    [item] = [i for i in client.get("/api/investigations/trash").json()["items"] if i["investigation_id"] == investigation]
    assert client.delete(f"/api/investigations/trash/{item['trash_id']}").status_code == 200
    assert client.delete(f"/api/investigations/trash/{item['trash_id']}").status_code == 404
