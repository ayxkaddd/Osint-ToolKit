"""The Email / Phone accounts view: phone hints put together (static/js/lib/hints.js), the overview,
and the flat and grouped layouts (static/js/result_renderers.js). Run in node, without a browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parent.parent / "static" / "js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _node(script, *args):
    run = subprocess.run(["node", "--input-type=module", "-e", script, *map(str, args)], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout.strip().splitlines()[-1])


def merge(*hints):
    """[(the number, how many digits are known, the hints in it)]"""
    out = _node("""
const { mergePhoneHints } = await import(process.argv[1]);
const hints = JSON.parse(process.argv[2]).map((text, i) => ({ text, source: `S${i}` }));
console.log(JSON.stringify(mergePhoneHints(hints)));
""", JS / "lib" / "hints.js", json.dumps(hints))
    return [(n["text"], n["known"], len(n["parts"])) for n in out]


def test_hints_that_agree_become_one_number():
    assert merge("+3****66**12", "+33**2**3*12") == [("+33**2663*12", 8, 2)]


@pytest.mark.parametrize("hints, merged", [
    (["+33******612", "*******12"], "+33******612"),            # only the end, no country
    (["+33612****12", "06 ** ** 34 12"], "+33612**3412"),       # a national number and its leading 0
    (["+1********55", "(415) ***-**55"], "+1415*****55"),
    (["+1 ••• ••• 1255", "ending in 55"], "+1******1255"),
    (["010-****-1234 (82)", "+82******1234"], "+8210****1234"), # Samsung's country in brackets
    (["+14155550123", "***-***-0123"], "+14155550123"),         # one site gives all of it
    (["+1****12", "+1415*****12"], "+1415*****12"),             # a mask that isn't one star a digit
])
def test_hints_of_different_shapes(hints, merged):
    [(text, _, parts)] = merge(*hints)
    assert text == merged and parts == 2


@pytest.mark.parametrize("hints", [
    ["+3****66**12", "+33**22**33**12"],    # not the same length
    ["+33*****6612", "+33*****7712"],       # a digit differs
    ["+33******612", "+49******612"],       # the country differs
    ["+33*******12", "+33612******"],       # nothing in common but the country
    ["******12", "*****345"],
])
def test_hints_that_disagree_or_say_too_little_stay_apart(hints):
    assert [parts for _, _, parts in merge(*hints)] == [1, 1]


def test_a_hint_that_fits_two_numbers_joins_neither():
    found = merge("+33612****12", "+33698****12", "****12")
    assert len(found) == 3 and all(parts == 1 for _, _, parts in found)


def test_the_same_hint_from_two_sites_is_one_and_not_called_merged():
    assert merge("+33******612", "+33 ****** 612", "no digits", "") == [("+33******612", 5, 1)]


VIEW = """
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const js = process.argv[1];
globalThis.window = globalThis;
globalThis.document = { addEventListener() {}, querySelectorAll: () => [], getElementById: () => null };
globalThis.localStorage = { values: {}, getItem(k) { return this.values[k] ?? null; }, setItem(k, v) { this.values[k] = v; } };
Object.assign(globalThis, await import(`${js}/lib/dom.js`), await import(`${js}/lib/hints.js`), await import(`${js}/lib/icons.js`));
const plain = (type, value, label) => `[${type} ${escapeHtml(label ?? value)}]`;
Object.assign(globalThis, { pivotText: plain, pivotChip: plain, pivotInText: escapeHtml });
globalThis.addEventListener = () => {};
for (const file of ['masonry.js', 'oi_cards.js', 'renderers/web.js', 'renderers/accounts.js'])
    vm.runInThisContext(readFileSync(`${js}/${file}`, 'utf8'), file);
const { data, opts } = JSON.parse(process.argv[2]);
console.log(JSON.stringify(vm.runInThisContext('renderEmailAccounts')(data, opts)));
"""


def account(site, category="social", **details):
    return {"id": site, "name": site.title(), "site": f"{site}.com", "category": category, "method": "signin",
            "details": details}


DATA = {"email": "jdoe@example.com", "stats": {"sites": 4}, "checks": {"not_registered": [{"id": "x", "name": "X"}]},
        "accounts": [
            account("plain", "shopping", **{"Phone (masked)": "+33****66*12"}),
            account("clerk", "tech", **{"Phone (masked)": ["+336*******2", "+336******12"], "Has phone": True,
                                        "Email (masked)": "j***@example.com"}),
            account("rich", Name="John Doe", Username="jdoe", Picture="https://cdn.test/a.jpg", Location="Lyon",
                    Email="other@example.com", Joined="2019-03-05", **{"Email hint": "w***k@corp.test"}),
            account("evil", "nonsense", Name="<b>x</b>", Username="jdoe")]}


def view(data=DATA, **opts):
    return _node(VIEW, JS, json.dumps({"data": data, "opts": opts}))


def test_the_overview_says_what_the_accounts_know():
    html = view()
    overview = html[html.index("username-category-section"):html.index("data-accounts ")]
    for said in ("John Doe", "[username jdoe]", "Lyon", "[email other@example.com]", "w***k@corp.test",
                 "cdn.test/a.jpg", "+336***66*12", "merged from", "2019"):
        assert said in overview, said
    assert "j***@example.com" not in overview       # only the address that was searched
    assert "<b>x</b>" not in html


def test_cards_are_flat_first_and_grouped_on_request():
    flat = view()
    assert flat.count("data-masonry-item") == 4 and flat.count("data-masonry-pack") == 1
    assert flat.index('data-account-category="social"') < flat.index('data-account-category="shopping"')   # a profile first
    grouped = view(view="grouped")
    assert grouped.count("data-masonry-item") == 4 and grouped.count("data-masonry-pack") == 4
    one = view(view="grouped", category="tech")
    assert one.count("username-category-section hidden") == 3
    # while answers come in, cards keep the order they came in
    running = view(running=True)
    assert running.index('data-account-category="shopping"') < running.index('data-account-category="social"')


def test_a_picture_opens_in_the_viewer():
    html = view()
    cards = html[html.index("data-accounts "):]
    assert 'data-image-view="https://cdn.test/a.jpg"' in cards and "username-avatar-preview-btn" in cards


def test_nothing_found_has_no_layout_to_choose():
    html = view({"phone": "+33612345612", "accounts": [], "checks": {}})
    assert "data-accounts " not in html and "Not registered on any" in html


def test_a_hint_of_the_searched_number_is_not_news():
    accounts = [account("a", **{"Phone (masked)": "+33*******12"}), account("b", **{"Phone (masked)": "+33*******99"})]
    html = view({"phone": "+33612345612", "accounts": accounts})
    overview = html[html.index("username-category-section"):html.index("data-accounts ")]
    assert "+33*******99" in overview and "+33*******12" not in overview
