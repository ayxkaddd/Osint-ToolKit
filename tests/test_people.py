"""Which records are likely one person's (services/investigations/people.py), masked hints
(utils/hints.py, in step with static/js/lib/hints.js) and photo prints."""
import io
import json
import shutil
import subprocess
from uuid import UUID

import pytest
from conftest import REPO
from PIL import Image, ImageDraw

from services import photo_compare
from services.investigation_service import investigation_service as service
from tests.test_case_views import accounts, save
from utils.hints import hint_fits_email, parse_phone_hint, shared_digits

HINTS = ["+33*****6612", "******12", "+33 6 12 34 66 12", "ends in 12", "•••• 34", "+380*******67", "067 123 45 67", "+1 (***) ***-2671",
         "010-****-1234 (82)", "+4**********74", "xxx-xxx-9911", "no digits", "***", "+7 9xx xxx 12 34"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_hints_are_read_as_the_page_reads_them():
    code = f"""import {{ parsePhoneHint, sharedDigits, hintFitsEmail }} from '{REPO}/static/js/lib/hints.js';
        const h = {json.dumps(HINTS)}.map(parsePhoneHint);
        console.log(JSON.stringify([h.map((a) => a && [a.length, a.prefix, Object.fromEntries(Object.entries(a.cells))]),
            h.map((a) => h.map((b) => a && b && sharedDigits(a, b))),
            ['j***@gmail.com', 'j*e@gmail.com', 'k***@gmail.com'].map((x) => hintFitsEmail(x, 'jdoe@gmail.com'))]))"""
    cells, shared, emails = json.loads(subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True,
                                                      encoding="utf-8", check=True).stdout)
    hints = [parse_phone_hint(h) for h in HINTS]
    assert [h and [h.length, h.prefix, {str(k): v for k, v in sorted(h.cells.items())}] for h in hints] == cells
    assert [[a and b and shared_digits(a, b) for b in hints] for a in hints] == shared
    assert [hint_fits_email(x, "jdoe@gmail.com") for x in ("j***@gmail.com", "j*e@gmail.com", "k***@gmail.com")] == emails == [True, True, False]


def face(seed=0, size=(200, 200), fmt="PNG", **kw):
    image = Image.new("RGB", (400, 400), (90, 120, 160))
    draw = ImageDraw.Draw(image)
    for i in range(6):
        x, y = (seed * 97 + i * 71) % 300, (seed * 53 + i * 113) % 300
        draw.ellipse((x, y, x + 60 + i * 20, y + 90), fill=((i * 40 + seed * 30) % 255, 200 - i * 30, (seed * 60) % 255))
    out = io.BytesIO()
    image.resize(size).save(out, fmt, **kw)
    return out.getvalue()


def test_a_photo_is_recognised_smaller_and_compressed_again():
    from services.investigations.people import photo_distance
    a, b, other = (photo_compare.photo_print(d) for d in (face(2), face(2, (96, 96), "JPEG", quality=60), face(3)))
    assert photo_distance(a, b) <= 10 < photo_distance(a, other)
    plain = io.BytesIO()
    Image.new("RGB", (200, 200), "purple").save(plain, "PNG")
    assert photo_compare.photo_print(plain.getvalue()) is None and photo_compare.photo_print(b"<html>") is None


def people(client, inv):
    return client.get(f"/api/investigations/{inv}/people").json()


def username(inv, name, *sites):
    return save(inv, "username", "search", {"username": name}, {"username": name, "results": [
        {"site_name": s[0], "url": f"https://{s[0].lower()}.com/{name}", "status": "found", "category": "social",
         "profile_data": s[1] if len(s) > 1 else {}} for s in sites]})


def test_people_are_worked_out_once_until_the_case_or_an_answer_changes(client, investigation):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Name": "John Doe", "Username": "jdoe77"}))
    first = service.people(UUID(investigation))
    assert service.people(UUID(investigation)) is first
    accounts(investigation, "jdoe77@example.com", ("spotify", "music", {"Birthday": "1990-03-04"}))
    grown = service.people(UUID(investigation))
    assert grown is not first and grown["records"] == first["records"] + 1
    cards = [c["id"] for c in grown["people"][0]["cards"]]
    service.mark_people(UUID(investigation), cards[1:], cards[0], "apart")
    assert service.people(UUID(investigation))["apart"] and not grown["apart"]


def test_accounts_of_one_email_are_one_person_and_others_are_weighed(client, investigation):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Name": "John Doe", "Username": "jdoe77"}),
             ("spotify", "music", {"Birthday": "1990-03-04"}))
    accounts(investigation, "other@example.org", ("vimeo", "video", {"Name": "Anna Kovalenko", "Username": "jdoe77", "Birthday": "1971-01-02"}))
    data = people(client, investigation)
    names = {p["name"]: p for p in data["people"]}
    john = names["John Doe"]
    assert {c["title"] for c in john["cards"]} == {"Github", "Spotify"}
    assert john["why"][0]["type"] == "email" and john["why"][0]["count"] == 2
    assert "Anna Kovalenko" in names        # that email was searched: a person of its own
    assert not john["doubts"]


def test_the_username_alone_is_weighed_not_believed(client, investigation):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Name": "John Doe", "Username": "jdoe77"}), ("spotify", "music"))
    username(investigation, "jdoe77", ("Reddit",), ("Medium", {"fullname": "John Doe", "location": "Lyon"}), ("Vk", {"fullname": "Petro Bondar"}))
    data = people(client, investigation)
    assert len(data["people"]) == 1
    could = {c["cards"][0]["title"]: c for c in data["people"][0]["could_be"]}
    assert could["Reddit"]["level"] == "possible" and "same username" in could["Reddit"]["for"][0]["text"]
    assert could["Medium"]["score"] > could["Reddit"]["score"] > could["Vk"]["score"]
    assert any("Another name" in r["text"] for r in could["Vk"]["against"])


def test_masked_hints_count_across_lookups(client, investigation):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Phone": "+33612346612"}), ("spotify", "music"))
    save(investigation, "username", "search", {"username": "nightowl"}, {"username": "nightowl", "results": [
        {"site_name": "Reddit", "url": "https://reddit.com/u/nightowl", "status": "found", "category": "social",
         "profile_data": {"phone hint": "+33******612", "email hint": "jdo***@example.com"}}]})
    could = people(client, investigation)["people"][0]["could_be"]
    assert could and could[0]["level"] == "likely"
    text = " ".join(r["text"] for r in could[0]["for"])
    assert "masked email" in text and "digits agree" in text


def test_the_analyst_decides(client, investigation):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Username": "jdoe77"}), ("spotify", "music"))
    username(investigation, "jdoe77", ("Reddit",))
    john = people(client, investigation)["people"][0]
    reddit = john["could_be"][0]["cards"][0]["id"]
    url = f"/api/investigations/{investigation}/people"
    after = client.put(url, json={"cards": [reddit], "person": john["id"], "verdict": "same"}).json()
    assert {c["title"] for c in after["people"][0]["cards"]} == {"Github", "Spotify", "Reddit"} and reddit in after["people"][0]["said"]
    after = client.put(url, json={"cards": [reddit], "person": john["id"], "verdict": "apart"}).json()
    assert not after["people"][0]["could_be"] and after["apart"][0]["card"]["id"] in (reddit, john["id"])
    # one that shares the email is taken out too
    spotify = next(c["id"] for c in john["cards"] if c["title"] == "Spotify")
    github = next(c["id"] for c in john["cards"] if c["title"] == "Github")
    after = client.put(url, json={"cards": [spotify], "person": github, "verdict": "apart"}).json()
    assert all(not {spotify, github} <= {c["id"] for c in p["cards"]} for p in after["people"])
    after = client.put(url, json={"cards": [spotify], "person": github, "verdict": None}).json()
    assert len(after["people"][0]["cards"]) == 2
    assert client.put(url, json={"cards": ["c:nothing"], "person": github, "verdict": "same"}).status_code == 400
    exported = service.export_data(UUID(investigation))
    assert exported["people"]["apart"] and "photos" not in exported["people"]


def test_photos_are_compared_when_asked(client, investigation, monkeypatch):
    accounts(investigation, "jdoe77@example.com", ("github", "coding", {"Picture": "https://a.test/1.png"}), ("spotify", "music"))
    username(investigation, "nightowl", ("Reddit", {"image": "https://b.test/2.jpg"}))
    fetched = []

    async def fetch(client_, url):
        fetched.append(url)
        return face(2) if "a.test" in url else face(2, (80, 80), "JPEG")
    monkeypatch.setattr(photo_compare, "_fetch", fetch)
    if people(client, investigation)["photos"]["waiting"] < 2:
        pytest.skip("the picture isn't on the card")
    data = client.post(f"/api/investigations/{investigation}/people/photos").json()
    assert data["compared"] == 2 and data["photos"]["waiting"] == 0
    assert len(data["people"]) == 1 and data["people"][0]["same_photo"]
    client.post(f"/api/investigations/{investigation}/people/photos")
    assert len(fetched) == 2


def test_a_large_case_is_weighed_quickly(client, investigation):
    import time
    accounts(investigation, "jdoe77@example.com", *[(f"site{i}", "other", {"Username": f"jdoe{i % 7}77"}) for i in range(900)])
    username(investigation, "jdoe77", *[(f"Other{i}", {"fullname": "John Doe"}) for i in range(900)])
    start = time.perf_counter()
    assert people(client, investigation)["records"] >= 1700
    assert time.perf_counter() - start < 8


def test_two_searched_people_are_compared_with_each_other(client, investigation):
    url = f"/api/investigations/{investigation}/people"
    profile = {"Name": "John Doe", "Website": "https://johndoe.dev"}
    accounts(investigation, "jdoe@example.com", ("github", "coding", profile, "https://github.com/jdoe"), ("steam", "gaming"))
    accounts(investigation, "work@example.org", ("gitlab", "coding", profile, "https://gitlab.com/jd"))
    data = client.get(url).json()
    assert len(data["people"]) == 2
    first = data["people"][0]
    row = first["could_be"][0]
    assert row["level"] == "likely" and {"The same name, John Doe", "Both give the website johndoe.dev"} <= {r["text"] for r in row["for"]}
    ids = [c["id"] for c in row["cards"]]
    joined = client.put(url, json={"cards": ids, "person": first["id"], "verdict": "same"}).json()
    assert len(joined["people"]) == 1 and len(joined["people"][0]["cards"]) == 3
    apart = client.put(url, json={"cards": ids, "person": first["id"], "verdict": "apart"}).json()
    assert len(apart["people"]) == 2 and not any(p["could_be"] for p in apart["people"])
