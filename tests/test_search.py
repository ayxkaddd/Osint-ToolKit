"""The Ctrl+K search over every investigation, and what the home page shows."""
import json
import shutil
import subprocess
import time
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from services.investigation_service import investigation_service as store

REPO = Path(__file__).resolve().parent.parent


def _case(client, name, description=""):
    data = client.post("/api/investigations/create", data={"name": name, "description": description}).json()
    return UUID(data.get("investigation_id") or data["investigation"]["investigation_id"])


@pytest.fixture
def cases(client):
    """Two cases that share words made for this test, so other tests' cases don't show."""
    tag = "zq" + uuid4().hex[:8]
    first, second = _case(client, f"Shop {tag}"), _case(client, "Second case", f"about {tag}")
    store.save_investigation_result(first, "email_accounts", "stream", {"email": f"{tag}@mail.test"},
                                    {"email": f"{tag}@mail.test", "results": []})
    store.save_investigation_result(second, "whois", "lookup", {"domain": f"{tag}.test"},
                                    {"email": f"owner.{tag}@mail.test", "phone": "+12125550142"})
    return tag, first, second


def _search(client, q):
    response = client.get("/api/search", params={"q": q})
    assert response.status_code == 200, response.text
    return response.json()


def test_it_finds_cases_identifiers_results_and_notes(client, cases):
    tag, first, second = cases
    store.create_note(first, "Forum lead", f"Seen with [[email:x@y.test|{tag}]] on the forum")
    found = _search(client, tag.upper())
    # by its name before by its description
    assert [c["investigation_id"] for c in found["cases"]] == [str(first), str(second)]
    values = [e["value"] for e in found["identifiers"]]
    assert values.index(f"{tag}@mail.test") < values.index(f"owner.{tag}@mail.test")
    assert {(r["module"], r["target"]) for r in found["results"]} == {
        ("Email accounts", f"{tag}@mail.test"), ("WHOIS", f"{tag}.test")}
    [note] = found["notes"]
    assert note["title"] == "Forum lead" and tag in note["snippet"] and "[[" not in note["snippet"]


def test_the_current_case_comes_first(client, cases):
    tag, first, second = cases
    for case in (first, second):
        store.set_current_investigation(case)
        assert _search(client, tag)["results"][0]["investigation_id"] == str(case)


def test_a_number_is_found_however_it_is_written(client, cases):
    second = str(cases[2])
    for q in ("+1 (212) 555-0142", "212 555 0142", "5550142"):
        assert any(e["value"] == "+12125550142" and e["investigation_id"] == second
                   for e in _search(client, q)["identifiers"]), q


def test_every_word_must_be_there_and_changes_show_at_once(client, cases):
    tag, first, _ = cases
    assert _search(client, f"{tag} nothinglikethis") == {"cases": [], "identifiers": [], "results": [], "notes": []}
    assert not any(_search(client, "  ").values())
    assert _search(client, f"whois {tag}")["results"][0]["module"] == "WHOIS"
    key = next(e["key"] for e in store.get_entities(first) if e["value"] == f"{tag}@mail.test")
    store.set_entity_triage(first, key, "false_positive", None)
    assert f"{tag}@mail.test" not in [e["value"] for e in _search(client, tag)["identifiers"]]


def test_a_deleted_case_is_not_found(client, cases):
    tag, first, _ = cases
    store.delete_investigation(first)
    assert str(first) not in json.dumps(_search(client, tag))


def test_a_large_case_is_searched_quickly(client):
    case = _case(client, "Large")
    for batch in range(7):          # a result keeps at most 3000 identifiers
        store.save_investigation_result(case, "whois", "lookup", {"domain": f"large{batch}.test"}, {
            "emails": [f"person{batch * 2900 + i}.quick@mail.test" for i in range(2900)]})
    assert len(store.get_entities(case)) > 20000
    _search(client, "person1")
    best = 9.0
    for _ in range(3):
        start = time.perf_counter()
        assert _search(client, "person199")["identifiers"]
        best = min(best, time.perf_counter() - start)
    assert best < 0.4
    store.delete_investigation(case)


def test_the_search_needs_a_login(anon):
    assert anon.get("/api/search?q=test").status_code == 401


def test_the_last_lookup_of_a_case(client, cases):
    _, first, _ = cases
    last = client.get(f"/api/investigations/{first}/last").json()["last"]
    assert last["module"] == "Email accounts" and last["result_id"] and last["timestamp"]
    empty = _case(client, "Empty")
    assert client.get(f"/api/investigations/{empty}/last").json() == {"last": None}
    assert client.get(f"/api/investigations/{uuid4()}/last").status_code == 404


def test_every_module_has_a_short_line_for_its_card(client):
    modules = [m for m in client.get("/api/resources/").json()["modules"] if "Plugin" not in m["tags"]]
    assert modules[0]["name"] == "Username Search"
    for module in modules:
        # one line of the card at the page's width
        assert module["short"] and len(module["short"]) <= 32, module["name"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_box_lists_modules_and_links_to_what_was_found():
    script = """
const element = { querySelectorAll: () => [], querySelector: () => null, addEventListener() {} };
globalThis.document = { ...element, getElementById: () => null, body: element, documentElement: element };
globalThis.MutationObserver = class { observe() {} };
globalThis.window = globalThis; globalThis.addEventListener = () => {};
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { pathname: '/', search: '', hash: '' };
const { matchingModules, searchSections } = await import(process.argv[1]);
const modules = [{ name: 'WHOIS History', endpoint: '/whois', icon: 'clock', description: 'records of a domain' },
                 { name: 'Domain tool', endpoint: '/d', icon: 'globe', short: 'Short', description: 'Long' }];
const none = { cases: [], identifiers: [], results: [], notes: [] };
console.log(JSON.stringify({
    names: matchingModules(modules, 'domain').map((m) => m.title),
    settings: matchingModules(modules, 'sett').map((m) => m.href),
    all: matchingModules(modules, '').length,
    empty: searchSections(none),
    found: searchSections({ ...none,
        identifiers: [{ investigation_id: 'a', case: 'C', type: 'email', value: 'a+b@x.test', display: 'a+b@x.test' }],
        notes: [{ investigation_id: 'a', case: 'C', note_id: 'n1', title: 'T', snippet: 's' }] }),
}));
process.exit(0);
"""
    run = subprocess.run(["node", "--input-type=module", "-e", script, str(REPO / "static/js/lib/search_box.js")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["names"] == ["Domain tool", "WHOIS History"]     # by name, then by what it does
    assert out["settings"] == ["/settings"] and out["all"] == 7 and out["empty"] == []
    [[label, [email]], [_, [note]]] = out["found"]
    assert label == "Identifiers" and email["note"] == "Email · C"
    assert email["href"] == "/api/investigations/a/view?identifier=a%2Bb%40x.test#identifiers"
    assert note["href"] == "/api/investigations/a/notes/view#note-n1"
