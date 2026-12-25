"""The investigation page's overview, table and map (services/investigations/findings.py), and
which domains are leads."""
import csv
import io
from uuid import UUID

import pytest

from services.geodata import locate
from services.investigation_service import investigation_service as service


def save(inv, module, method, parameters, result, **kw):
    return service.save_investigation_result(UUID(inv), module, method, parameters, result, **kw)


def accounts(inv, email="jdoe@example.com", *rows, breaches=None):
    return save(inv, "email_accounts", "search", {"email": email}, {
        "email": email, "accounts": [{"id": r[0], "name": r[0].title(), "site": f"{r[0]}.com", "category": r[1], "method": "signin",
                                      "details": r[2] if len(r) > 2 else {}, "url": r[3] if len(r) > 3 else None} for r in rows],
        "breaches": {"breaches": breaches or []}})


@pytest.mark.parametrize("text,name,precision", [
    ("Lyon, France", "Lyon", "city"), ("Київ", "Kyiv", "city"), ("Харків, Україна", "Kharkiv", "city"),
    ("10 Main St, Springfield, IL 62701, USA", "Springfield, Illinois", "city"), ("Paris, TX", "Paris, Texas", "city"),
    ("NYC", "New York City", "city"), ("🇺🇦", "Ukraine", "country"), ("Georgia, US", "Georgia, United States", "region"),
    ("48.8566, 2.3522", "48.85660, 2.35220", "point"), ("Berlin / Kyiv", "Berlin", "city")])
def test_places_as_people_write_them(text, name, precision):
    found = locate(text)
    assert found["name"].startswith(name) and found["precision"] == precision


@pytest.mark.parametrize("text", ["Moon", "somewhere over the rainbow", "Remote", "Home", "0.0, 0.0", "91.5, 10.2", "IT", "", None, "🌍"])
def test_what_is_no_place_is_not_put_on_the_map(text):
    assert locate(text) is None


def test_a_country_fact_may_be_its_code():
    assert locate("FR", country=True)["name"] == "France" and locate("ZZ", country=True) is None
    assert locate("Cambridge")["guess"] and not locate("Cambridge, UK")["guess"]


def test_sites_accounts_are_on_are_no_leads(client, investigation):
    accounts(investigation, "jdoe@example.com", ("canva", "design", {}, "https://www.canva.com/jdoe"),
             ("github", "coding", {"Website": "https://johndoe.dev"}, "https://github.com/jdoe"),
             breaches=[{"name": "Spotify", "domain": "spotify.com", "date": "2020", "data": ["Email", "Password"]}])
    leads = client.get(f"/api/investigations/{investigation}/overview").json()["leads"]
    domains = {lead["value"] for lead in leads["next"] if lead["type"] == "domain"}
    assert "johndoe.dev" in domains
    assert not domains & {"canva.com", "spotify.com", "github.com"}
    # the analyst's word brings one back
    key = "domain:canva.com"
    if any(e["key"] == key for e in service.get_entities(UUID(investigation))):
        client.patch(f"/api/investigations/{investigation}/entities", json={"key": key, "status": "important"})
        leads = client.get(f"/api/investigations/{investigation}/overview").json()["leads"]
        assert "canva.com" in {lead["value"] for lead in leads["next"]}


def test_overview_of_a_case(client, investigation):
    result = accounts(investigation, "jdoe@example.com", ("github", "coding", {"Name": "John Doe", "Username": "jdoe77", "Location": "Lyon, France"}))
    data = client.get(f"/api/investigations/{investigation}/overview").json()
    assert data["results"] == 1 and data["recent"][0]["result_id"] == result
    assert data["recent"][0]["module"] == "Email accounts" and data["accounts"] == {"coding": 1}
    assert data["watches"] == [] and [n["value"] for n in data["names"]] == ["John Doe"]
    assert client.get("/api/investigations/00000000-0000-4000-8000-000000000000/overview").status_code == 404


def test_an_empty_case_has_an_overview(client, investigation):
    data = client.get(f"/api/investigations/{investigation}/overview").json()
    assert data["results"] == 0 and data["recent"] == [] and data["leads"]["next"] == []
    for part in ("table", "places", "people"):
        assert client.get(f"/api/investigations/{investigation}/{part}").status_code == 200


def test_the_table_and_its_csv(client, investigation):
    accounts(investigation, "jdoe@example.com",
             ("github", "coding", {"Username": "jdoe77", "Phone": "+33 6 12 34 56 78", "Bio": "=HYPERLINK(\"http://evil\")"}),
             ("spotify", "music", {"Name": "=cmd|' /C calc'!A0"}),
             breaches=[{"name": "Canva", "domain": "canva.com", "date": "2019-05", "data": ["Password"]}])
    rows = client.get(f"/api/investigations/{investigation}/table").json()["rows"]
    assert [r["kind"] for r in rows] == ["account", "account", "breach"]
    github = rows[0]
    assert github["who"] == "jdoe77" and github["site"] == "github.com" and github["searched"][0]["value"] == "jdoe@example.com"
    assert rows[2]["flags"] == ["password"]
    response = client.get(f"/api/investigations/{investigation}/table?format=csv")
    assert "attachment" in response.headers["content-disposition"]
    text = response.content.decode("utf-8-sig")
    lines = list(csv.reader(io.StringIO(text)))
    assert lines[0][:2] == ["Kind", "Site or record"] and len(lines) == 4
    # a site's text can't become a formula in the spreadsheet
    assert not [c for line in lines[1:] for c in line if c.startswith(("=", "@"))]


def test_places_of_a_case(client, investigation):
    accounts(investigation, "jdoe@example.com", ("github", "coding", {"Location": "Lyon, France"}), ("vimeo", "video", {"City": "Lyon", "Country": "France"}),
             ("odd", "other", {"Location": "between two worlds"}), ("steam", "gaming", {"Country": "UA"}))
    save(investigation, "ip", "ip_lookup", {"ip": "8.8.8.8"}, {"ip": "8.8.8.8", "basic_info": {"city": "Mountain View", "region": "California", "country": "US", "org": "Google"}})
    data = client.get(f"/api/investigations/{investigation}/places").json()
    lyon, ukraine, network = data["places"]
    assert lyon["name"].startswith("Lyon") and len(lyon["records"]) == 2 and not lyon["approximate"]
    assert ukraine["name"] == "Ukraine" and ukraine["approximate"]
    assert network["network"] and network["approximate"] and "provider" in network["note"]
    assert data["unplaced"] == ["between two worlds"]
