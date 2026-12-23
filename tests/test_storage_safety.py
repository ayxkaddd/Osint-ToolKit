"""A case file that can't be read (cut short by a power cut) is kept aside and made
again from what it was made of, never written over with an empty list."""
import pytest


@pytest.fixture
def store(tmp_path):
    from services.investigation_service import InvestigationService
    return InvestigationService(results_dir=str(tmp_path / "cases"))


def _case(store, name="Case", results=3):
    inv = store.create_investigation(name, "about it")
    for i in range(results):
        store.save_investigation_result(inv, "whois", "lookup", {"domain": f"site{i}.test"},
                                        {"email": f"owner.name{i}@gmail.com"})
    return inv


def _corrupt(path):
    path.write_text('{"cut short', encoding="utf-8")


def _kept_copies(path):
    return list(path.parent.glob(path.name + ".corrupt-*"))


def test_a_broken_list_of_cases_is_recovered_not_emptied(store):
    first, second = _case(store, "First"), _case(store, "Second")
    store.create_investigation("Newest", "")   # the copy kept before this write still has both names
    _corrupt(store.investigations_file)

    cases = {c["investigation_id"]: c for c in store.list_all_investigations()}
    assert {cases[str(first)]["name"], cases[str(second)]["name"]} == {"First", "Second"}
    assert cases[str(first)]["results_count"] == 3
    assert len(_kept_copies(store.investigations_file)) == 1

    # and a new case after that keeps all of them
    store.create_investigation("Later", "")
    assert len(store.list_all_investigations()) == 4


def test_a_case_missing_from_every_copy_comes_back_by_its_folder(store):
    inv = _case(store)
    _corrupt(store.investigations_file)
    store._investigations_backup().unlink()
    [case] = store.list_all_investigations()
    assert case["investigation_id"] == str(inv) and case["name"].startswith("Recovered case")


def test_a_broken_index_is_made_again_from_the_results(store):
    inv = _case(store)
    _corrupt(store._index_file(inv))
    assert len(store.get_investigation_results(inv)) == 3
    store.save_investigation_result(inv, "whois", "lookup", {"domain": "more.test"}, {"email": "x.y@gmail.com"})
    assert len(store.get_investigation_results(inv)) == 4   # not just the new one
    assert _kept_copies(store._index_file(inv))


def test_broken_identifiers_and_cards_are_made_again(store):
    from services.investigations import storage
    inv = store.create_investigation("Case", "")
    store.save_investigation_result(inv, "username", "lookup_username", {"kwargs": {"username": "jdoe"}}, {
        "username": "jdoe", "results": [{"site_name": "GitHub", "url": "https://github.com/jdoe", "category": "coding",
                                       "profile_data": {"fullname": "John Doe", "email": "john.doe@gmail.com"}}]})
    keys = {e["key"] for e in store.get_entities(inv)}
    cards = store._load_cards(inv)
    assert keys and cards
    _corrupt(store._entities_file(inv))
    _corrupt(store._cards_file(inv))
    storage._ENTITY_CACHE.clear()
    storage._CARD_CACHE.clear()
    assert {e["key"] for e in store.get_entities(inv)} == keys
    assert store._load_cards(inv) == cards


def test_writes_reach_the_disk_before_the_rename(store, monkeypatch):
    import os
    from services.investigations import storage
    synced = []
    real = os.fsync
    monkeypatch.setattr(storage.os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    _case(store, results=1)
    assert synced


def test_a_deleted_investigation_can_be_restored(store):
    inv = _case(store, "Gone")
    assert store.delete_investigation(inv)
    assert store.get_investigation_info(inv) is None
    [item] = store.list_trash()
    assert item["name"] == "Gone" and item["results_count"] == 3
    assert store.restore_investigation(item["trash_id"]) == inv
    assert store.get_investigation_info(inv)["name"] == "Gone"
    assert len(store.get_investigation_results(inv)) == 3
    assert store.list_trash() == []


def test_old_trash_is_emptied(store, monkeypatch):
    import json
    from services.investigations import cases
    inv = _case(store, results=0)
    store.delete_investigation(inv)
    [item] = store.list_trash()
    meta = store._trash_dir / item["trash_id"] / "trash.json"
    data = json.loads(meta.read_text(encoding="utf-8"))
    data["deleted_at"] = "2000-01-01T00:00:00"
    meta.write_text(json.dumps(data), encoding="utf-8")
    store._empty_old_trash()
    assert store.list_trash() == [] and cases.TRASH_DAYS == 30


def test_trash_endpoints(client, investigation):
    assert client.delete(f"/api/investigations/{investigation}").status_code == 200
    items = client.get("/api/investigations/trash").json()["items"]
    trash_id = next(i["trash_id"] for i in items if i["investigation_id"] == investigation)
    restored = client.post(f"/api/investigations/trash/{trash_id}/restore")
    assert restored.status_code == 200 and restored.json()["investigation"]["investigation_id"] == investigation
    assert client.post(f"/api/investigations/trash/{trash_id}/restore").status_code == 404
    assert client.post("/api/investigations/trash/..%2Fx/restore").status_code == 404


def test_a_note_saved_in_another_tab_is_not_written_over(client, investigation):
    base = f"/api/investigations/{investigation}/notes"
    created = client.post(base, json={"title": "n", "content": "first", "note_type": "manual"}).json()
    note_id, opened_at = created["note_id"], created["updated_at"]
    assert opened_at

    # tab A saves; tab B still has the version it opened
    a = client.put(f"{base}/{note_id}", json={"content": "from tab A", "base_updated_at": opened_at})
    assert a.status_code == 200 and a.json()["updated_at"] != opened_at
    b = client.put(f"{base}/{note_id}", json={"content": "from tab B", "base_updated_at": opened_at})
    assert b.status_code == 409 and b.json()["note"]["content"] == "from tab A"

    # "Keep mine": saved again from the version it was shown
    keep = client.put(f"{base}/{note_id}", json={"content": "from tab B",
                                                 "base_updated_at": b.json()["note"]["updated_at"]})
    assert keep.status_code == 200
    assert client.get(f"{base}/{note_id}").json()["note"]["content"] == "from tab B"
    # without a version (older pages, the CLI) a save still goes through
    assert client.put(f"{base}/{note_id}", json={"content": "plain"}).status_code == 200


def test_export_then_import_keeps_the_case(client, investigation):
    import io
    import json
    import zipfile
    from uuid import UUID
    from routes.investigation_routes import investigation_service as service

    inv = UUID(investigation)
    result_id = service.save_investigation_result(inv, "whois", "lookup", {"domain": "site.test"},
                                                  {"email": "owner.name@gmail.com"})
    service.set_result_triage(inv, result_id, "confirmed", "checked by hand")
    key = next(e["key"] for e in service.get_entities(inv) if e["type"] == "email")
    service.set_entity_triage(inv, key, "important", "the owner")
    base = f"/api/investigations/{investigation}"
    note = client.post(f"{base}/notes", json={"title": "n", "content": f"[[result:{result_id}|whois]]",
                                              "note_type": "manual"}).json()
    snapshot = client.post(f"{base}/snapshots", json={"result_id": result_id}).json()
    client.put(f"{base}/graph/state", json={"leads": {f"e:{key}": "dead_end"}})
    graph_before = service.get_graph_state(inv)

    exported = client.get(f"{base}/export", params={"format": "zip"})
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
        data = json.loads(z.read("investigation.json"))
    assert data["entities"] and data["graph_state"]

    answer = client.post("/api/investigations/import",
                         files={"file": ("case.zip", exported.content, "application/zip")})
    assert answer.status_code == 201, answer.text
    new = UUID(answer.json()["investigation"]["investigation_id"])
    assert new != inv and answer.json()["investigation"]["name"].endswith("(imported)")

    [summary] = service.get_investigation_results(new)
    assert summary["result_id"] == result_id and summary["triage"]["status"] == "confirmed"
    marked = next(e for e in service.get_entities(new) if e["key"] == key)
    assert (marked["status"], marked["note"]) == ("important", "the owner")
    [copied_note] = service.get_investigation_notes(new)
    assert copied_note["note_id"] == note["note_id"] and result_id in copied_note["content"]
    assert service.get_snapshot(new, snapshot["snapshot"]["snapshot_id"])
    assert service.get_graph_state(new).get("leads") == graph_before.get("leads")

    # the .json alone works too; anything else is refused
    plain = client.get(f"{base}/export").content
    assert client.post("/api/investigations/import", files={"file": ("c.json", plain)}).status_code == 201
    refused = client.post("/api/investigations/import", files={"file": ("x.json", b'{"no": 1}')})
    assert refused.status_code == 400


def test_import_takes_only_the_files_an_export_holds(client):
    import io
    import json
    import zipfile
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("investigation.json", json.dumps({"investigation": {"name": "Odd"}, "results": []}))
        z.writestr("../../escape.txt", "x")
        z.writestr("files/../../../escape2.txt", "x")
        z.writestr("files/" + "a" * 32 + ".txt", "kept")
    answer = client.post("/api/investigations/import", files={"file": ("odd.zip", buffer.getvalue())})
    assert answer.status_code == 201
    from routes.investigation_routes import investigation_service as service
    from uuid import UUID
    new = UUID(answer.json()["investigation"]["investigation_id"])
    assert [p.name for p in service._files_dir(new).iterdir()] == ["a" * 32 + ".txt"]
    assert not list(service.results_dir.parent.glob("escape*"))


def test_import_reads_an_upload_without_seekable(store):
    """Uploads are SpooledTemporaryFile, which has no seekable() before Python 3.11 and
    zipfile needs it (the import failed on 3.10)."""
    import io
    import json
    import zipfile

    class OldSpooled:   # what Python 3.10 hands over: read and seek, no seekable()
        def __init__(self, data):
            self._buffer = io.BytesIO(data)

        def read(self, *args):
            return self._buffer.read(*args)

        def seek(self, *args):
            return self._buffer.seek(*args)

        def tell(self):
            return self._buffer.tell()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("investigation.json", json.dumps({"investigation": {"name": "Old Python"}, "results": []}))
    upload = OldSpooled(buffer.getvalue())
    assert not hasattr(upload, "seekable")
    new = store.import_case(upload)
    assert store.get_investigation_info(new)["name"] == "Old Python (imported)"


def test_a_save_leaves_in_memory_what_the_files_say(store, monkeypatch):
    """Saving starts from entities.json and cards.json as parsed in memory and leaves what
    it wrote there: it must be what reading the files gives, and what readers held before
    the save must not change under them."""
    import copy
    import json
    from datetime import datetime
    from services.investigations import cards as cards_module
    built = cards_module.build_cards

    def with_python_types(record):
        # what a card reader may one day leave in a card: a tuple, a datetime
        return [{**card, "pair": ("url", "x"), "when": datetime(2026, 1, 2)} for card in built(record)]

    monkeypatch.setattr(cards_module, "build_cards", with_python_types)
    inv = _case(store, results=2)
    before_entities = store._entities_snapshot(inv)["raw"]
    before_cards = store._cards_snapshot(inv)["raw"]
    held = copy.deepcopy((before_entities, before_cards))
    # a username search: its cards hold (type, value) pairs built as tuples
    rid = store.save_investigation_result(inv, "username", "lookup_username", {"username": "kept"}, {
        "username": "kept", "results": [{"site_name": "GitHub", "url": "https://github.com/kept", "category": "coding",
                                         "profile_data": {"email": "kept@corp.test"}}]})
    assert (before_entities, before_cards) == held
    with open(store._entities_file(inv), encoding="utf-8") as f:
        assert store._entities_snapshot(inv)["raw"] == json.load(f)   # == tells a tuple from a list
    with open(store._cards_file(inv), encoding="utf-8") as f:
        on_disk = json.load(f)
    assert store._cards_snapshot(inv)["raw"] == on_disk and on_disk[rid]
    assert "email:kept@corp.test" in store._entities_snapshot(inv)["raw"]
    # and deleting goes on from there
    store.delete_result(inv, rid)
    with open(store._cards_file(inv), encoding="utf-8") as f:
        assert store._cards_snapshot(inv)["raw"] == json.load(f) and rid not in store._cards_snapshot(inv)["raw"]


def test_reindex_restores_missing_profile_names_without_rerunning_lookup(store):
    inv = store.create_investigation("Old case", "")
    store.save_investigation_result(inv, "email_accounts", "check_email", {"email": "one@mail.test"},
                                    {"accounts": [{"site": "alpha.test", "details": {"Name": "Jane Doe"}}]})
    entities = store._load_entities(inv)
    entities.pop("name:Jane Doe")
    entities["email:one@mail.test"]["note"] = "Keep this"
    store._save_entities(inv, entities)
    store._save_cards(inv, {})
    (store.results_dir / ".index_version").write_text("17", encoding="utf-8")
    store._rebuild_indexes_if_needed()
    entities = store._load_entities(inv)
    assert entities["email:one@mail.test"]["note"] == "Keep this"
    assert entities["name:Jane Doe"]["sources"][0]["path"] == "accounts[0].details.Name"
    graph = store.get_graph(inv)
    account = next(n for n in graph["nodes"] if n["id"].startswith("c:account:alpha:"))
    assert [chip["id"] for chip in account["chips"]] == ["e:name:Jane Doe"]


def _account(store, inv, username):
    """A saved lookup that has both identifiers and a card."""
    return store.save_investigation_result(inv, "username", "lookup_username", {"kwargs": {"username": username}}, {
        "username": username, "results": [{
            "site_name": "GitHub", "url": f"https://github.com/{username}", "category": "coding",
            "profile_data": {"email": f"{username}.held@gmail.com"}}]})


def _denied(code=5):
    error = PermissionError(13, "Access is denied")
    error.winerror = code
    return error


def _refuse(monkeypatch, name, times=None, error=None):
    """os.replace() refused for the file called ``name``, as Windows does while it is open."""
    from utils import files
    real, refused = files.os.replace, []

    def replace(source, target):
        if str(target).endswith(name) and (times is None or len(refused) < times):
            refused.append(str(target))
            raise error or _denied()
        real(source, target)
    monkeypatch.setattr(files.os, "replace", replace)
    monkeypatch.setattr(files.time, "sleep", lambda s: None)
    return refused


def test_a_file_held_open_on_windows_is_replaced_when_it_is_let_go(store, monkeypatch):
    refused = _refuse(monkeypatch, "entities.json", times=3)
    inv = _case(store, results=1)
    assert len(refused) == 3
    assert "owner.name0@gmail.com" in {e["value"] for e in store.get_entities(inv)}
    assert not store._reindex_marker(inv).exists()


def test_a_real_permission_problem_is_not_retried(tmp_path, monkeypatch):
    from utils.files import replace_file
    (tmp_path / "new").write_text("x", encoding="utf-8")
    refused = _refuse(monkeypatch, "old", error=PermissionError(13, "Permission denied"))
    with pytest.raises(PermissionError):
        replace_file(tmp_path / "new", tmp_path / "old")
    assert len(refused) == 1


def test_files_are_not_read_during_a_rename(tmp_path, monkeypatch):
    import threading
    from utils import files
    (tmp_path / "f").write_bytes(b"old")
    (tmp_path / "f.tmp").write_bytes(b"new")
    real, read = files.os.replace, []

    def replace(source, target):
        reader = threading.Thread(target=lambda: read.append(files.read_file(tmp_path / "f")))
        reader.start()
        reader.join(0.05)
        assert not read         # waits its turn
        real(source, target)
        readers.append(reader)
    readers = []
    monkeypatch.setattr(files.os, "replace", replace)
    files.replace_file(tmp_path / "f.tmp", tmp_path / "f")
    readers[0].join(5)
    assert read == [b"new"]


@pytest.mark.parametrize("held", ["index.json", "entities.json", "cards.json"])
def test_a_result_saved_without_its_identifiers_gets_them_with_the_next_save(store, monkeypatch, held):
    inv = _case(store, results=1)
    key = next(e["key"] for e in store.get_entities(inv) if e["value"] == "owner.name0@gmail.com")
    store.set_entity_triage(inv, key, "confirmed", "his")
    with monkeypatch.context() as m:
        _refuse(m, held)
        saved = _account(store, inv, "jdoe")
        assert saved and store.get_result(inv, saved)       # the lookup itself is kept
        assert store._reindex_marker(inv).exists()
    store.save_investigation_result(inv, "whois", "lookup", {"domain": "next.test"}, {"email": "next.one@gmail.com"})
    found = {e["value"]: e for e in store.get_entities(inv)}
    assert {"jdoe.held@gmail.com", "next.one@gmail.com"} <= set(found)
    assert found["owner.name0@gmail.com"]["status"] == "confirmed"
    assert len(store.get_investigation_results(inv)) == 3 and saved in store._load_cards(inv)
    assert not store._reindex_marker(inv).exists()


def test_results_that_lost_their_identifiers_before_are_found_once_at_start(store):
    """Cases saved by a version that gave up on the first refusal, which left no mark."""
    from services.investigations import storage
    from services.investigation_service import InvestigationService
    inv = _case(store, results=2)
    lost = _account(store, inv, "jdoe")
    entities = store._load_entities(inv)
    store._drop_entity_sources(entities, {lost})
    store._save_entities(inv, entities)
    store._update_cards(inv, removed=[lost])
    before = len(store.get_entities(inv))
    (store.results_dir / ".missed_saves_checked").unlink()
    storage._MIGRATED_DIRS.discard(str(store.results_dir.resolve()))
    again = InvestigationService(results_dir=str(store.results_dir))
    assert len(again.get_entities(inv)) > before and lost in again._load_cards(inv)
    assert (store.results_dir / ".missed_saves_checked").exists()
