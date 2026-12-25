"""The case report's summary, light graph and choice of sections."""
import re
import xml.etree.ElementTree as ET
from uuid import UUID

from test_case_views import accounts, save

from services import report_graph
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
