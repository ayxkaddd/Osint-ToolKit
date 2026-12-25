import re
from pathlib import Path

from services.entities import extract_entities
from services.investigations.cards import read_whois
from services.ns_attribution import parse_whois
from services.whois_service import analyze_whois_history
from utils import whois_privacy
from utils.whois_privacy import is_private

PROXY = "abc123.protect@withheldforprivacy.com"


def _record(contact, role="registrantContact", date="2026-01-31"):
    return {"audit": {"updatedDate": date}, role: contact}


def test_a_privacy_services_contact_is_not_real_whatever_else_it_holds():
    service = {"organization": "Privacy service provided by Withheld for Privacy ehf", "email": PROXY,
               "telephone": "3544212434", "street": "Kalkofnsvegur 2", "city": "Reykjavik"}
    records = [_record({**service, "name": "Redacted for Privacy"}), _record(service, "technicalContact"),
               _record({"organization": "WITHHELD FOR PRIVACY LLC", "telephone": "13022061391"}),
               _record({"name": "REDACTED FOR PRIVACY", "telephone": "+1.5555550100"}),
               _record({"telephone": "+354.4212434", "email": "https://registrar.test/contact-form"})]
    result = {"domain": "x.test", "records": records, "analysis": analyze_whois_history(records)}
    assert result["analysis"]["real_contacts"] == 0
    assert not read_whois(result, "lookup_whois_history", [])
    found = {e.type for e, _ in extract_entities(result, "whois")}
    assert not found & {"phone", "email", "name"}


def test_what_redaction_leaves_is_still_real():
    assert not is_private({"name": "Redacted for Privacy", "organization": "Acme Private Limited"})
    assert not is_private({"name": "Jo Smith", "email": PROXY})
    assert not is_private({"email": "jo@owner.test"})
    assert is_private({"organization": "Domains By Proxy, LLC", "name": "Registration Private"})
    assert is_private({"name": "Private Person"})
    assert is_private({"email": "registrar-abuse@registrar.test", "telephone": "16503198930"})
    contacts = analyze_whois_history([_record({"name": "Redacted for Privacy", "organization": "Acme Ltd",
                                                "email": PROXY})])["contacts"]
    assert (contacts[0]["privacy"], contacts[0]["name"], contacts[0]["email"]) == (False, None, None)


def test_ns_page_agrees():
    assert parse_whois({"registrant": "Privacy service provided by Withheld for Privacy ehf",
                        "email": PROXY})["contacts"][0]["redacted"]
    assert not parse_whois({"registrant": "Acme Private Limited"})["contacts"][0]["redacted"]
    js = Path(__file__).parents[1].joinpath("static/js/services/ns_attribution.js").read_text(encoding="utf-8")
    for pattern in (whois_privacy.SERVICE, whois_privacy.HIDDEN, whois_privacy.SERVICE_DOMAIN,
                    whois_privacy.DESK_EMAIL):
        assert re.search(re.escape("/" + pattern.replace("/", "\\/") + "/i"), js)


def test_an_ip_networks_record_is_not_the_domains():
    network = {"registrarName": "ARIN", "createdDateISO8601": "2014-03-28", "cleanText": "NetRange: 104.16.0.0",
               "registrantContact": {"organization": "Cloudflare, Inc."},
               "technicalContact": {"organization": "Admin", "email": "rir@cdn.test", "telephone": "16503198930"}}
    domain = {"registrarName": "NameCheap, Inc.", "registrantContact": {"email": "jo@owner.test"}}
    records = [network, domain]
    analysis = analyze_whois_history(records)
    assert [c["email"] for c in analysis["contacts"]] == ["jo@owner.test"]
    assert [r["name"] for r in analysis["registrars"]] == ["NameCheap, Inc."]
    assert analysis["first_registered"] is None
    found = {e.value for e, _ in extract_entities({"records": records, "analysis": analysis}, "whois")}
    # a history saved before this, its stored analysis naming the network, reads the same
    stale = {"records": records, "analysis": {"contacts": [{"organization": "Cloudflare, Inc.", "privacy": False}]}}
    assert [c["title"] for c in read_whois(stale, "lookup_whois_history", [])] == ["jo@owner.test"]
    assert "rir@cdn.test" not in found and "jo@owner.test" in found
