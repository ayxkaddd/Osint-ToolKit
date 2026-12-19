"""People's names as identifiers: found in results (by field), typed in the lookup box."""
import pytest

from services.entities import extract_entities, make_entity, norm_name


def names(result, service=""):
    return {e.value for e, _ in extract_entities(result, service) if e.type == "name"}


@pytest.mark.parametrize("value,expected", [
    ("John Smith", "John Smith"),
    ("ПЕТРЕНКО Олександр Іванович", "Петренко Олександр Іванович"),
    ("Ім'я Коваль", "Ім'я Коваль"),
    ("Анна-Марія Ковальчук", "Анна-Марія Ковальчук"),
    ("O'BRIEN Sean", "O'Brien Sean"),
    ("Ludwig van Beethoven", "Ludwig van Beethoven"),
    ("J. R. Tolkien", None),               # one full word
    ("Ivan", None),                        # one word
    ("Ivan Petrov 2", None),
    ("Ivаn Petrov", None),                 # a Cyrillic "а" inside a Latin name
    ("Redacted For Privacy", None),
    ("Acme Holdings LLC", None),
    ("ТОВ Ромашка", None),
])
def test_found_names(value, expected):
    assert norm_name(value) == expected


def test_typed_names_only_need_the_shape():
    assert make_entity("name", "redacted for privacy", typed=True).value == "Redacted For Privacy"
    assert make_entity("name", "Redacted For Privacy") is None


def test_names_from_fields():
    assert names({"registrant": {"name": "John Smith", "email": "j@acme.io"},
                  "registrars": [{"name": "Godaddy Com Llc", "first_seen": "2020"}],
                  "tech": {"name": "REDACTED FOR PRIVACY", "email": "x@acme.io"}}, "whois") == {"John Smith"}
    assert names({"id": 123456789, "first_name": "Иван", "last_name": "Петров"}, "funstat") == {"Иван Петров"}
    assert names({"profile": {"names": {"PROFILE": {"fullname": "Jane Doe"}}}}, "ghunt") == {"Jane Doe"}
    assert names({"full_name": "linus torvalds"}, "gitfive") == {"Linus Torvalds"}


def test_a_name_field_alone_is_not_a_person():
    """Sites, registrars and plugins have names too: "name" counts next to a person's fields."""
    assert names({"items": [{"site_name": "Stack Overflow", "name": "Stack Overflow",
                             "url": "https://stackoverflow.com/u/x"}]}, "username") == set()
    assert names({"profile": {"name": "Олена Коваль", "bio": "hi"}}, "username") == {"Олена Коваль"}


def test_free_text_in_module_results_is_not_read_for_names():
    assert names({"bio": "John Smith\nworks at Acme"}, "username") == set()


@pytest.mark.parametrize("service,result", [
    ("email_accounts", {"accounts": [{"details": {"Name": "Jane Doe", "Picture": "icon"}}]}),
    ("phone_accounts", {"accounts": [{"details": {"First name": "Jane", "Last name": "Doe"}}]}),
    ("username", {"results": [{"profile_data": {"name": "Jane Doe"}}]}),
    ("username", {"mailboxes": [{"details": {"name": "Jane Doe"}}]}),
    ("email_finder", {"yandex": {"name": "Jane Doe"}}),
    ("ghunt", {"PROFILE_CONTAINER": {"maps": {"profile": {"name": "Jane Doe"}}}}),
    ("ghunt", {"users": [{"name": "Jane Doe", "role": "reader"}]}),
    ("gitfive", {"fullnames": ["Jane Doe"]}),
    ("website", {"accounts": [{"profile": {"name": "Jane Doe"}}]}),
    ("payment_link", {"kind": "person", "provider": "Example", "name": "Jane Doe"}),
    ("share_link", {"results": [{"others": [{"name": "Jane Doe"}]}]}),
    ("sharetrace", {"data": {"name": "Jane Doe"}}),
    ("oathnet", {"extras": {"ghunt": {"name": "Jane Doe"}}}),
    ("oi", {"modules": [{"name": "Jane Doe"}]}),
    ("oi", {"modules": [{"fields": [{"label": "Display name", "value": "Jane Doe"}]}]}),
    ("plugin", {"kind": "plugin_result", "items": [{"kind": "person", "fields": [
        ["First name", "Jane"], ["Last name", "Doe"]]}]}),
])
def test_name_in_profile_does_not_require_a_second_field(service, result):
    assert names(result, service) == {"Jane Doe"}


def test_only_profile_names_are_people():
    assert not names({"accounts": [{"name": "Open Music", "details": {
        "Name": "J*** Doe", "Company": "Blue River", "Other names": ["Redacted For Privacy"],
        "Verified accounts": [{"name": "Open Music"}]}}]}, "email_accounts")
    assert not names({"modules": [{"name": "Blue River", "breach": True, "email": "x@mail.test"},
                                  {"name": "Blue River", "registered": False}]}, "oi")
    assert not names({"kind": "business", "name": "Blue River", "phone": "123"}, "payment_link")
    assert not names({"site": {"name": "Blue River", "emails": []}}, "website")
    # face search: people who look alike, not the person searched
    assert not names({"results": [{"name": "Jane Doe", "city": "York"}]}, "face_search")
    assert not names({"kind": "plugin_result", "items": [{"kind": "network",
                     "fields": [["Name", "Blue River"]]}]}, "plugin")


def test_alternate_names_retain_each_account_path():
    result = {"accounts": [{"details": {"Other names": ["Jane Doe", "Jane Brown"]}},
                           {"details": {"Names on commits": ["Jane Doe"]}}]}
    places = []
    extract_entities(result, "email_accounts", everywhere=places)
    assert [path for key, path in places if key == "name:Jane Doe"] == [
        "accounts[0].details.Other names[0]", "accounts[1].details.Names on commits[0]"]
