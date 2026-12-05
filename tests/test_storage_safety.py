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
