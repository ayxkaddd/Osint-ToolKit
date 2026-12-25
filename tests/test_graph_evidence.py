"""What records have in common on the graph besides phones, how strong each link is, and join dates."""
import pytest
from test_case_views import accounts
from test_graph import _graph, _save


def facts(nodes, kind):
    return [n for n in nodes.values() if n["kind"] == "fact" and n["fact"] == kind]


def into(nodes, edges, target):
    return {nodes[a]["title"]: (e.get("label"), e.get("level")) for (a, b), e in edges.items() if b == target and a.startswith("c:")}


def test_masked_emails_go_to_the_email_they_fit(client, investigation):
    accounts(investigation, "night@example.com", ("github", "coding", {"Email": "jdoe77@gmail.com"}),
             ("wise", "money", {"Email (masked)": "jd***7@gmail.com"}), ("adobe", "design", {"Email (masked)": "n***@example.com"}))
    _, nodes, edges = _graph(client, investigation)
    assert into(nodes, edges, "e:email:jdoe77@gmail.com")["Wise"] == ("jd***7@gmail.com", "fair")
    assert not facts(nodes, "email")        # Adobe's is the one searched
    detail = client.get(f"/api/investigations/{investigation}/graph/node", params={"node": "e:email:jdoe77@gmail.com"}).json()
    assert [(f["title"], f["text"]) for f in detail["fits"]] == [("Wise", "jd***7@gmail.com")]


def test_masked_emails_of_an_unknown_address_are_put_together(client, investigation):
    accounts(investigation, "night@example.com", ("a", "x", {"Email (masked)": "jd***@gmail.com"}),
             ("b", "x", {"Email hint": "j****7@gmail.com"}), ("c", "x", {"Email (masked)": "jd***@mail.test"}))
    fact, = facts(_graph(client, investigation)[1], "email")
    assert fact["label"] == "jd***7@gmail.com" and fact["count"] == 2 and fact["link"] == "fair"


def test_a_masked_email_of_someone_else_needs_more_letters(client, investigation):
    accounts(investigation, "jdoe77@gmail.com", ("github", "coding"))
    accounts(investigation, "night@example.com", ("wise", "money", {"Email (masked)": "j***@gmail.com"}))
    _, nodes, edges = _graph(client, investigation)
    assert "Wise" not in into(nodes, edges, "e:email:jdoe77@gmail.com")


def test_masked_names(client, investigation):
    accounts(investigation, "jdoe@example.com", ("github", "coding", {"Name": "John Doe"}), ("vtex", "shop", {"Name (masked)": "J*** D**"}),
             ("other", "shop", {"Name (masked)": "P*** D**"}))
    _, nodes, edges = _graph(client, investigation)
    to = into(nodes, edges, "e:name:John Doe")
    assert to["Vtex"] == ("J*** D**", "weak") and "Other" not in to


@pytest.mark.parametrize("one,two,shown", [
    ("Visa •••• 4242", "VISA, 4242, 12", "Visa •••• 4242"), ("************4242", "Visa ending in 4242", "Visa •••• 4242"),
    ("Visa •••• 4242", "Mastercard •••• 4242", None), ("Visa •••• 4242", "Visa •••• 4343", None),
    ("since 2019", "since 2019", None), ("Visa **43", "Visa **43", None)])
def test_bank_cards(client, investigation, one, two, shown):
    accounts(investigation, "jdoe@example.com", ("a", "x", {"Default payment": one}), ("b", "x", {"Saved cards": two}))
    assert [f["label"] for f in facts(_graph(client, investigation)[1], "card")] == ([shown] if shown else [])


def test_a_city_is_one_however_it_is_written(client, investigation):
    accounts(investigation, "jdoe@example.com", ("a", "x", {"City": "Kyiv"}), ("b", "x", {"Location": "Київ"}),
             ("c", "x", {"Location": "Kyiv, Ukraine"}), ("d", "x", {"City": "Springfield"}), ("e", "x", {"City": "springfield"}))
    _, nodes, edges = _graph(client, investigation)
    cities = {f["label"]: f for f in facts(nodes, "city")}
    assert cities["Kyiv"]["count"] == 3 and cities["Springfield"]["count"] == 2       # (there are many: as written)
    assert cities["Kyiv"]["link"] == "weak" and cities["Kyiv"]["why"]
    assert {level for _, level in into(nodes, edges, cities["Kyiv"]["id"]).values()} == {"weak"}


def test_a_password_says_more_than_a_common_one(client, investigation):
    _save(investigation, "oathnet", "run", {"plugin_id": "oathnet", "value": "jdoe@mail.test"}, {
        "kind": "plugin_result", "plugin": "oathnet", "name": "OathNet", "items": [
            {"title": "jdoe@mail.test", "fields": [["Dbname", f"db{i}.test"], ["Password", password]]}
            for i, password in enumerate(("hunter22x", "hunter22x", "123456", "123456"))]})
    levels = {f["label"][0]: f["link"] for f in facts(_graph(client, investigation)[1], "password")}
    assert levels == {"h": "strong", "1": "weak"}


def test_when_an_account_was_made_is_its_date(client, investigation):
    accounts(investigation, "jdoe@example.com", ("a", "x", {"Joined": "2019-04-02"}), ("b", "x", {"Birthday": "1990-01-01"}))
    dates = {n["title"]: n["date"] for n in _graph(client, investigation)[1].values() if n["kind"] == "card"}
    assert dates == {"A": "2019-04-02", "B": None}


def test_people_name_the_node_they_were_searched_by(client, investigation):
    accounts(investigation, "jdoe@example.com", ("a", "x"), ("b", "x"))
    person = client.get(f"/api/investigations/{investigation}/people").json()["people"][0]
    assert person["why"][0]["key"] == "email:jdoe@example.com" and person["why"][0]["searched"]


def test_the_time_bar_has_every_dated_record(client, investigation):
    accounts(investigation, "jdoe@example.com", ("a", "x", {"Joined": "2019-04-02"}), ("b", "x"), ("c", "x", {"Joined": "2999-01-01"}),
             *[(f"s{i}", "forum", {"Joined": "2020-01-05"}) for i in range(30)],
             breaches=[{"name": "One", "date": "2021-07", "data": ["Passwords"]}, {"name": "Two", "date": "2016"}])
    times = client.get(f"/api/investigations/{investigation}/graph/times").json()
    by = {e["title"]: e for e in times["events"]}
    assert len(times["events"]) == 33 and times["undated"] == 2         # (folded ones too; no date, one to come)
    assert by["A"]["date"] == "2019-04-02" and by["A"]["made"] and by["A"]["home"] == "e:email:jdoe@example.com"
    assert by["One"]["date"] == "2021-07" and by["One"]["password"] and by["Two"]["date"] == "2016"
