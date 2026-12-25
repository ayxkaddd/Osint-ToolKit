"""Masked phones that sites show, put together on the graph as the Email accounts page does."""
import json
import subprocess

from conftest import REPO
from test_case_views import accounts
from test_graph import _graph, _save

from utils.hints import merge_phone_hints, parse_phone_hint

FILL = [(f"site{i}", "forum") for i in range(20)]


def phones(nodes):
    return [n for n in nodes.values() if n["kind"] == "fact" and n["fact"] == "phone"]


def link(name, phone):
    return name, "shopping", {"Phone (masked)": phone}


def test_parts_two_sites_show_are_one_number(client, investigation):
    accounts(investigation, "jdoe@example.com", link("link", "+1********43"), link("samsung", "(30*) *71-**43 (US)"),
             link("other", "+1********88"), *FILL)
    _, nodes, edges = _graph(client, investigation)
    phone, = phones(nodes)
    assert phone["label"] == "+130**71**43" and phone["count"] == 2
    # both accounts are out of their groups, each link saying what its site shows
    said = {nodes[a]["title"]: e["label"] for (a, b), e in edges.items() if b == phone["id"]}
    assert said == {"Link": "+1********43", "Samsung": "(30*) *71-**43 (US)"}
    detail = client.get(f"/api/investigations/{investigation}/graph/node", params={"node": phone["id"]}).json()
    assert {p["text"] for p in detail["node"]["parts"]} == set(said.values()) and len(detail["cards"]) == 2
    # another lookup adds digits: the same node, so its place and marks stay
    accounts(investigation, "jdoe@example.com", link("wise", "+1305***1243"))
    after, = phones(_graph(client, investigation)[1])
    assert after["id"] == phone["id"] and after["label"] == "+1305*711243" and after["count"] == 3


def test_numbers_that_differ_stay_apart(client, investigation):
    accounts(investigation, "jdoe@example.com", link("link", "+1********43"), link("samsung", "+44********43"),
             link("wise", "+1********12"))
    assert not phones(_graph(client, investigation)[1])


def test_two_people_need_more_digits_in_common(client, investigation):
    accounts(investigation, "jdoe@example.com", link("link", "+1********43"))
    accounts(investigation, "other@example.org", link("samsung", "+130**71**43"))
    assert not phones(_graph(client, investigation)[1])
    accounts(investigation, "third@example.net", link("wise", "+130**71*243"))
    phone, = phones(_graph(client, investigation)[1])
    assert {p["title"] for p in phone["parts"]} == {"Samsung", "Wise"}


def test_a_part_of_a_number_the_case_has_goes_to_it(client, investigation):
    accounts(investigation, "jdoe@example.com", link("link", "+1********43"), link("samsung", "+1305*****43"),
             ("github", "coding", {"Phone": "+13052711243"}), *FILL)
    _, nodes, edges = _graph(client, investigation)
    assert not phones(nodes)
    to = {nodes[a]["title"]: e.get("label") for (a, b), e in edges.items() if b == "e:phone:+13052711243"}
    assert set(to) == {"Github", "Link", "Samsung"} and to["Link"] == "+1********43"


def test_the_number_searched_is_not_put_together_again(client, investigation):
    _save(investigation, "phone_accounts", "search", {"phone": "+13052711243"}, {"phone": "+13052711243", "accounts": [
        {"id": n, "name": n, "site": f"{n}.com", "category": "shopping", "method": "signin", "details": {"Phone (masked)": "+1********43"}}
        for n in ("arbys", "zoho")]})
    assert not phones(_graph(client, investigation)[1])


def test_card_numbers_and_dates_are_no_phones(client, investigation):
    accounts(investigation, "jdoe@example.com", ("a", "x", {"Card numbers (masked)": "**** 4243"}), ("b", "x", {"Saved cards": "Visa **43"}),
             ("c", "x", {"Phone ends in": "43"}), ("d", "x", {"Phone": "**"}))
    assert not phones(_graph(client, investigation)[1])


def test_put_together_as_the_page_does():
    sets = [["+1********43", "(30*) *71-**43 (US)", "+1********88"], ["*12", "+33*****6612", "ends in 12", "+44*******12"],
            ["+7916*****12", "8 (916) ***-34-12", "*3412", "+380*****3412"], ["+49…55", "***1255", "0171***1255"], ["*43"], []]
    code = f"""import {{ mergePhoneHints }} from '{REPO}/static/js/lib/hints.js';
        const sets = {json.dumps(sets)};
        console.log(JSON.stringify(sets.map((s) => mergePhoneHints(s.map((text, i) => ({{ text, source: String(i) }})))
            .map((g) => [g.text, g.parts.flatMap((p) => p.sources).sort()]).sort())));"""
    page = json.loads(subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True,
                                     encoding="utf-8", check=True).stdout)
    here = [sorted([whole.raw, sorted(s for _, s in parts)]
                   for whole, parts in merge_phone_hints([(parse_phone_hint(t), str(i)) for i, t in enumerate(s)])) for s in sets]
    assert here == page
