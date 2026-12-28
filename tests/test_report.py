"""The case report's summary, light graph and choice of sections."""
import re
import xml.etree.ElementTree as ET
from uuid import UUID

from test_case_views import accounts, save

from services import report_graph, report_results
from services.investigation_service import investigation_service as service


def report(client, investigation, query=""):
    response = client.get(f"/api/investigations/{investigation}/report{query}")
    assert response.status_code == 200, response.text
    return response.text


def fill(investigation, sites=30):
    accounts(investigation, "jdoe@example.com",
             ("github", "coding", {"Name": "John <Doe>", "Website": "https://johndoe.dev"}, "https://github.com/jdoe"),
             *((f"site{i}", "forum", {}, f"https://site{i}.com/jdoe") for i in range(sites)),
             breaches=[{"name": "Spotify", "domain": "spotify.com", "date": "2020", "data": ["Email", "Password"]}])


def test_starts_with_a_written_summary_and_a_light_graph(client, investigation):
    fill(investigation)
    page = report(client, investigation)
    assert page.index("<h2>Summary</h2>") < page.index("<h2>Graph</h2>") < page.index("Lookup log</h2>")
    assert "1 lookup with 1 module was made" in page and "31 accounts were found" in page
    drawing = re.search(r'<figure class="tree">(<svg.*?</svg>)', page, re.S).group(1)
    root = ET.fromstring(drawing)      # well formed: names from sites are escaped
    said = " ".join(root.itertext())
    assert "jdoe@example.com" in said and "Spotify" in said and "password leaked" in said
    assert "#ffffff" in drawing and "<image" not in drawing


def test_sections_can_be_chosen(client, investigation):
    fill(investigation, 3)
    page = report(client, investigation, "?show=summary&show=log&show=nonsense")
    heads = re.findall(r"<h2>(.*?)</h2>", page)
    assert heads == ["Summary", "Lookup log"]
    assert 'value="summary" checked' in page and 'value="graph" >' in page
    assert "<h2>Results</h2>" in report(client, investigation, "?include=all")
    # nothing ticked: the usual report, not an empty page
    assert "<h2>Summary</h2>" in report(client, investigation, "?show=")


def test_long_links_wrap_inside_the_page(client, investigation):
    link = "https://checkout.stripe.com/c/pay/cs_live_" + "a1B2" * 60 + "#" + "fidkdWxOYHwnPyd1" * 30
    save(investigation, "payment_link", "lookup", {"link": link}, {"link": link, "status": "paid"})
    page = report(client, investigation, "?include=all")
    assert "cs_live_a1B2" in re.search(r'<p class="summary">.*?</p>', page, re.S).group(0)
    # the text of the page breaks long words, and so do the cells and headings that hold a link
    assert re.search(r"\.page \{[^}]*overflow-wrap: break-word", page)
    assert re.search(r"td\.any \{[^}]*overflow-wrap: anywhere", page)
    assert re.search(r"\.finding \.head > :first-child \{[^}]*min-width: 0", page)
    log = page[page.index("Lookup log</h2>"):]
    assert re.search(r'<td class="v">https://checkout\.stripe\.com', log) and '<td class="any">' in log


def test_an_empty_case_has_a_report(client, investigation):
    page = report(client, investigation)
    assert "<h2>Summary</h2>" not in page and "<h2>Graph</h2>" not in page


def test_a_long_tree_is_cut_into_pages(investigation):
    fill(investigation, 60)
    save(investigation, "whois", "lookup", {"domain": "example.org"}, {"domain": "example.org", "registrar": "X"})
    drawn = report_graph.figures(service.get_graph(UUID(investigation)))
    for svg in drawn["svgs"]:
        assert int(re.search(r'height="(\d+)"', svg).group(1)) <= (report_graph.FIGURE_ROWS + report_graph.CHILDREN) * report_graph.ROW

    nodes = [{"id": "e:a", "kind": "identifier", "value": "a", "type": "username", "searched_by": 1, "home": None}]
    for i in range(8):
        nodes.append({"id": f"c:{i}", "kind": "card", "card": "account", "title": f"Site {i}", "home": "e:a", "rank": i})
        nodes += [{"id": f"e:{i}-{j}", "kind": "identifier", "value": f"x{i}-{j}", "type": "email", "home": f"c:{i}"} for j in range(12)]
    drawn = report_graph.figures({"nodes": nodes, "edges": []})
    assert len(drawn["svgs"]) > 1 and "continued" in drawn["svgs"][1] and "and 4 more" in drawn["svgs"][0]


def test_a_loop_in_the_links_ends():
    nodes = [{"id": "e:r", "kind": "identifier", "value": "r", "type": "email", "searched_by": 1},
             {"id": "c:a", "kind": "card", "card": "account", "title": "A", "home": "e:r"},
             {"id": "c:b", "kind": "card", "card": "account", "title": "B", "home": "c:c"},
             {"id": "c:c", "kind": "card", "card": "account", "title": "C", "home": "c:b"}]
    assert len(report_graph.figures({"nodes": nodes, "edges": []})["svgs"]) == 1


def test_results_show_what_was_found_and_their_hashes(client, investigation):
    fill(investigation, 3)
    inv = UUID(investigation)
    [rid] = [r["result_id"] for r in service.get_investigation_results(inv)]
    save(investigation, "whois", "follow_up", {"domain": "example.org"}, {"domain": "example.org", "registrar": "Some Registrar"},
         parent_result_id=rid)
    page = report(client, investigation, "?show=details&show=hashes")
    assert "John &lt;Doe&gt;" in page and "https://github.com/jdoe" in page and "Spotify" in page and "https://site2.com/jdoe" in page
    assert "Follow-up: follow up" in page and "Some Registrar" in page
    kept = service.originals_of(inv, [rid])[rid]
    assert len(kept) == 2 and all(o["unchanged"] and o["sha256"] in page and o["file"] in page for o in kept)
    assert "match this hash" not in page and "<img" not in page
    # a changed original is said, next to its result
    service.get_original_path(inv, kept[0]["file"].partition("/")[2]).chmod(0o600)
    service.get_original_path(inv, kept[0]["file"].partition("/")[2]).write_bytes(b"other")
    assert report(client, investigation, "?show=hashes").count("match this hash") == 1
    short = report(client, investigation, "?show=findings")
    assert "Some Registrar" not in short and kept[0]["sha256"] not in short


def test_long_and_cardless_results():
    card = {"kind": "account", "title": "Site", "key": "a", "facts": [["Email", "a@b.co"]], "exposed": ["email:a@b.co", "username:ab"],
            "url": "javascript:alert(1)"}
    many = report_results.found({"service_name": "x"}, [{**card, "key": str(i)} for i in range(report_results.RECORDS_MAX + 7)], {}, dict)
    [group] = many["groups"]
    assert many["left_out"] == 7 and len(group["rows"]) == report_results.RECORDS_MAX
    assert group["rows"][0]["url"] == "" and group["rows"][0]["identifiers"] == [{"type": "Username", "values": ["ab"]}]

    sectioned = report_results.found({"service_name": "dns_recon"}, [
        {"kind": "network", "title": "Outside", "key": "n1"}, {"kind": "network", "title": "ns1.test", "key": "n2"},
        {"kind": "section", "label": "Name servers", "cards": ["n2"], "members": ["domain:ns2.test"]}], {}, dict)
    assert [(g["title"], [r["title"] for r in g["rows"]]) for g in sectioned["groups"]] == [("", ["Outside"]), ("Name servers", ["ns1.test"])]
    assert sectioned["groups"][1]["identifiers"][0]["values"] == ["ns2.test"]

    history = {"result": {"records": [{"registrar": "R", "emails": ["a@b.co", "c@d.co"]}, {"note": "x" * 999}], "stats": {"n": 1}, "none": None}}
    cardless = report_results.found({"service_name": "whois"}, [], {}, lambda: history)
    [cardless] = cardless["groups"]
    assert cardless["fields"][:2] == [("records 1 · registrar", "R"), ("records 1 · emails", "a@b.co, c@d.co")]
    assert len(cardless["fields"]) == 3 and len(cardless["fields"][2][1]) == report_results.VALUE_MAX
    # a plugin that found nothing says why, not its own bookkeeping
    nothing = {"result": {"kind": "plugin_result", "plugin": "p", "name": "P", "items": [], "note": "No profile"}}
    assert report_results.found({"service_name": "p"}, [], {}, lambda: nothing)["groups"][0]["fields"] == [("note", "No profile")]
    empty = {"service_name": "email_accounts", "target": "A@b.co"}
    assert report_results.found(empty, [], {}, lambda: {"result": {"email": "a@b.co", "accounts": [], "checks": {"x": [1]}}})["groups"] == []
