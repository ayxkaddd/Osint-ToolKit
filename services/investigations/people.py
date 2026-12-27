"""Which of a case's accounts and breach records are likely one person's, and why.

Records that hold the same email, phone or other identifier that belongs to one person, or
show the same profile photo, are taken for one person's. Every other record is weighed
against each person: what they have in common (a username, a name, a masked phone that fits)
and what doesn't fit (another birth date, another name), in words. It is a suggestion: the
analyst says "same person" or "not the same" (people.json) and that decides.
"""
import re
from collections import Counter
from functools import lru_cache
from typing import Any, Optional
from uuid import UUID

from services.geodata import locate
from utils.hints import PhoneHint, hint_fits_email, parse_phone_hint, shared_digits
from .storage import _STORE_LOCK, _read_json, _write_json_atomic

KINDS = ("account", "person", "breach")
STRONG = ("email", "phone", "telegram_id", "gaia_id", "vk")
ROLE_MAILBOX = re.compile(r"^(info|contact|support|admin|office|sales|hello|help|noreply|no-reply|mail|team|press|jobs|billing)@", re.I)
NAME_LABEL = re.compile(r"^(full ?name|name|display ?name|real ?name|person)$", re.I)
DOB_LABEL = re.compile(r"birth ?(day|date)|date of birth|^dob$|^bdate$", re.I)
PLACE_LABEL = re.compile(r"^(location|city|country|hometown|lives in)$", re.I)
PHOTO_SAME = 10         # of 128 bits: the same picture, resized or compressed again
PEOPLE_MAX = 40
LIKELY, POSSIBLE = 4.0, 1.5
WORDS = {"email": "email", "phone": "phone number", "telegram_id": "Telegram ID", "gaia_id": "Google ID", "vk": "VK ID"}


def photo_distance(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# every record is weighed against every person: the same names and numbers, a hundred thousand
# times over in a big case
@lru_cache(maxsize=16384)
def _words(name: str) -> frozenset[str]:
    return frozenset(re.findall(r"[^\W\d_]{2,}", name.casefold()))


_phone_hint = lru_cache(maxsize=16384)(parse_phone_hint)


def _script(words: frozenset[str]) -> str:
    return "cyrillic" if any("а" <= c <= "ӿ" for w in words for c in w) else "latin"


def _day(value: str) -> Optional[str]:
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", value) or None
    if match:
        return match.group()
    match = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b", value)
    # 03/04/1990 is two dates: only one that can be read one way
    if match and int(match[1]) > 12 >= int(match[2]):
        return f"{match[3]}-{int(match[2]):02d}-{int(match[1]):02d}"
    return None


class _Traits:
    """What a record, or several of one person's, say about whose they are."""

    def __init__(self):
        self.cards: list[str] = []
        self.usernames: dict[str, str] = {}
        self.names: Counter = Counter()
        self.births: set[str] = set()
        self.countries: Counter = Counter()
        self.cities: Counter = Counter()
        self.emails: set[str] = set()
        self.phones: set[str] = set()
        self.email_hints: dict[str, str] = {}
        self.phone_hints: list[tuple[PhoneHint, str]] = []
        self.photos: list[tuple[str, str]] = []
        self.shared: dict[tuple[str, str], str] = {}
        self.sites: dict[str, set[str]] = {}
        self.websites: set[str] = set()     # their own, not the sites the accounts are on
        self.keys: set[str] = set()         # identifiers it exposes
        self.under: set[str] = set()        # and the clues that led to it

    def add(self, other: "_Traits") -> None:
        self.cards += other.cards
        for name in ("usernames", "email_hints", "shared"):
            getattr(self, name).update({k: v for k, v in getattr(other, name).items() if k not in getattr(self, name)})
        for name in ("names", "births", "countries", "cities", "emails", "phones", "websites", "keys", "under"):
            getattr(self, name).update(getattr(other, name))
        for site, users in other.sites.items():
            self.sites.setdefault(site, set()).update(users)
        self.phone_hints += other.phone_hints
        self.photos += other.photos


def _read(card: dict[str, Any], photos: dict[str, Optional[str]]) -> _Traits:
    t = _Traits()
    t.cards = [card["id"]]
    title = card["title"]
    for key in dict.fromkeys(card["own"] + card["subject"] + card["exposed"]):
        kind, _, value = key.partition(":")
        if kind in ("username", "telegram_username") and value:
            t.usernames.setdefault(value.lstrip("@").casefold(), value.lstrip("@"))
        elif kind == "email" and not ROLE_MAILBOX.match(value):
            t.emails.add(value.casefold())
        elif kind == "phone":
            t.phones.add(value)
        elif kind == "name" and card["kind"] != "breach":
            t.names[value] += 1
    t.keys = set(card["exposed"] + card["own"])
    if card["kind"] in ("account", "person"):
        t.websites = {k.split(":", 1)[1] for k in card["exposed"] if k.startswith("domain:")}
    if card["under"]:
        t.under.add(card["under"])
    for label, value in card["facts"]:
        value = str(value)
        if NAME_LABEL.match(label.strip()) and _words(value) and "*" not in value:
            t.names[value.strip()[:80]] += 1
        elif DOB_LABEL.search(label) and _day(value):
            t.births.add(_day(value))
        elif PLACE_LABEL.match(label.strip()):
            place = locate(value, country=label.strip().lower() == "country")
            if place and not place["guess"]:
                if place["country"]:
                    t.countries[place["country"]] += 1
                if place["precision"] == "city":
                    t.cities[place["name"]] += 1
        if re.search(r"[*•●…]", value) and len(value) < 300:
            for part in re.split(r"[,;]\s*", value):
                if "@" in part and re.search(r"[*•●]", part) and re.fullmatch(r"\S+@\S+", part.strip()):
                    t.email_hints.setdefault(part.strip().casefold(), title)
                elif re.search(r"phone|sms|mobile", label, re.I) or re.fullmatch(r"\+?[\d*•●xX\s().-]{6,}", part.strip()):
                    hint = parse_phone_hint(part)
                    if hint and len(hint.cells) + len(hint.prefix) >= 2:
                        t.phone_hints.append((hint, title))
    for trait, shown in card["traits"].items():
        if trait[0] in ("address", "password", "hash"):
            t.shared[trait] = shown
    if card.get("picture") and photos.get(card["picture"]):
        t.photos.append((photos[card["picture"]], title))
    if card["kind"] == "account":
        site = card["key"].split(":")[1] if card["key"].count(":") > 1 else (card.get("site") or title).casefold()
        t.sites[site] = set(t.usernames)
    return t


def weigh(a: _Traits, person: _Traits) -> tuple[float, list[dict[str, Any]], list[dict[str, Any]]]:
    """(score, for, against): how likely ``a`` is ``person``, each reason {"text", "weight"}."""
    good, bad = [], []

    def for_(weight: float, text: str):
        good.append({"text": text, "weight": weight})

    def against(weight: float, text: str):
        bad.append({"text": text, "weight": weight})

    for photo, _title in a.photos:
        match = next((t for p, t in person.photos if photo_distance(photo, p) <= PHOTO_SAME), None)
        if match:
            for_(3.5, f"The same profile photo as on {match}")
            break
    linked = (a.under & person.keys) or (person.under & a.keys)
    if linked:
        for_(3, f"One of the profiles links to the other ({next(iter(linked)).split(':', 1)[1]})")
    if a.websites & person.websites:
        for_(2, f"Both give the website {min(a.websites & person.websites)}")
    same = [a.usernames[u] for u in a.usernames if u in person.usernames]
    if same:
        name = max(same, key=len)
        rare = len(name) >= 9 or (len(name) >= 6 and re.search(r"[\d._-]", name))
        for_(2 if rare else 1 if len(name) >= 5 else 0.5,
             f"The same username, {name}" + ("" if rare else " (a common one)" if len(name) >= 5 else " (short: many people have it)"))
    full_a, full_b = [n for n in a.names if len(_words(n)) > 1], [n for n in person.names if len(_words(n)) > 1]
    match = next((n for n in full_a for m in full_b if _words(n) == _words(m)), None)
    if match:
        for_(2, f"The same name, {match}")
    elif full_a and full_b:
        pairs = [(n, m) for n in full_a for m in full_b if _script(_words(n)) == _script(_words(m))]
        if pairs and not any(_words(n) & _words(m) for n, m in pairs):
            against(1.5, f"Another name: {pairs[0][0]}, not {pairs[0][1]}")
    elif {w for n in a.names for w in _words(n)} & {w for n in person.names for w in _words(n)}:
        for_(0.5, "A first or last name in common")
    if a.births and person.births:
        if a.births & person.births:
            for_(3, f"The same birth date, {min(a.births & person.births)}")
        else:
            against(4, f"Another birth date: {min(a.births)}, not {min(person.births)}")
    for x, y in ((a, person), (person, a)):
        fits = next(((h, t, e) for h, t in x.email_hints.items() for e in y.emails if hint_fits_email(h, e)), None)
        if fits:
            seen = len(re.sub(r"[*•●…]", "", fits[0].split("@")[0]))
            for_(2.5 if seen >= 3 else 1.5, f"The masked email {fits[0]} on {fits[1]} fits {fits[2]}")
            break
    known = [(_phone_hint(p), p) for p in person.phones] + [(h, f"{h.raw} on {t}") for h, t in person.phone_hints]
    known_a = [(_phone_hint(p), p) for p in a.phones] + [(h, f"{h.raw} on {t}") for h, t in a.phone_hints]
    if known and known_a and (a.phone_hints or person.phone_hints):
        scored = [(shared_digits(x, y), xs, ys) for x, xs in known_a if x for y, ys in known if y]
        best = max(scored, default=(0, "", ""))
        if best[0] >= 2:
            for_(3 if best[0] >= 4 else 2, f"The phone {best[1]} fits {best[2]} ({best[0]} digits agree)")
        elif scored and all(s < 0 for s, _, _ in scored):
            against(0.5, f"The phone {scored[0][1]} is not {scored[0][2]} (a person can have several)")
    for trait in a.shared.keys() & person.shared.keys():
        what = {"address": "address", "password": "password", "hash": "password hash"}[trait[0]]
        for_(2.5, f"The same {what} in a record of each")
        break
    if a.cities and person.cities and set(a.cities) & set(person.cities):
        for_(0.75, f"The same city, {next(iter(set(a.cities) & set(person.cities)))}")
    elif a.countries and person.countries and not set(a.countries) & set(person.countries):
        against(1, "Another country")
    clash = next((s for s in a.sites.keys() & person.sites.keys() if a.sites[s] and person.sites[s]
                  and not a.sites[s] & person.sites[s]), None)
    if clash:
        against(0.5, f"Another account on {clash} under a different username")
    return round(sum(r["weight"] for r in good) - sum(r["weight"] for r in bad), 2), good, bad


def _level(score: float, good: list, bad: list) -> Optional[str]:
    if score >= LIKELY and len(good) >= 2 and not any(r["weight"] >= 4 for r in bad):
        return "likely"
    return "possible" if score >= POSSIBLE else None


class PeopleMixin:
    def _people_file(self, investigation_id):
        return self._inv_dir(investigation_id) / "people.json"

    def _people_marks(self, investigation_id) -> dict[str, Any]:
        marks = _read_json(self._people_file(investigation_id), {})
        marks = marks if isinstance(marks, dict) else {}
        def pairs(name: str) -> list[list[str]]:
            rows = marks.get(name) if isinstance(marks.get(name), list) else []
            return [p for p in rows if isinstance(p, list) and len(p) == 2 and all(isinstance(c, str) for c in p)]
        photos = marks.get("photos") if isinstance(marks.get("photos"), dict) else {}
        return {"same": pairs("same"), "apart": pairs("apart"), "photos": photos}

    def mark_people(self, investigation_id: UUID, cards: list[str], person: str, verdict: Optional[str]) -> None:
        """The analyst's word on whether ``cards`` are ``person``'s (a card of theirs): "same",
        "apart", or None to take it back."""
        if verdict not in ("same", "apart", None):
            raise ValueError("Unknown verdict")
        known = self._graph_model(investigation_id)["cards"]
        if person not in known or not cards or any(c not in known for c in cards):
            raise ValueError("Those records are no longer in the case")
        with _STORE_LOCK:
            marks = self._people_marks(investigation_id)
            pairs = [sorted((c, person)) for c in cards if c != person]
            for name in ("same", "apart"):
                marks[name] = [p for p in marks[name] if p not in pairs]
            if verdict:
                marks[verdict] += pairs
            _write_json_atomic(self._people_file(investigation_id), marks)

    def save_photo_hashes(self, investigation_id: UUID, found: dict[str, Optional[str]]) -> None:
        with _STORE_LOCK:
            marks = self._people_marks(investigation_id)
            marks["photos"].update(found)
            _write_json_atomic(self._people_file(investigation_id), marks)

    def photos_to_compare(self, investigation_id: UUID) -> list[str]:
        """The profile pictures whose print isn't known yet."""
        known = self._people_marks(investigation_id)["photos"]
        return list(dict.fromkeys(c["picture"] for c in self._graph_model(investigation_id)["cards"].values()
                                  if c["kind"] in ("account", "person") and c.get("picture") and c["picture"] not in known))

    def people(self, investigation_id: UUID) -> dict[str, Any]:
        model = self._graph_model(investigation_id)
        marks = self._people_marks(investigation_id)
        # worked out once for the records as they are and what the analyst said of them: the
        # graph asks each time it opens or grows. (The model is made again when the case changes.)
        kept = model.get("people")
        if kept and kept[0] == marks:
            return kept[1]
        cards = {cid: c for cid, c in model["cards"].items() if c["kind"] in KINDS}
        photos = marks["photos"]
        # the same picture on one site for several people is the site's own stand-in
        on = {}
        for card in cards.values():
            if photos.get(card.get("picture") or ""):
                on.setdefault((photos[card["picture"]], card.get("site")), set()).add(card["key"])
        stand_in = {print_ for (print_, _), owners in on.items() if len(owners) > 1}
        photos = {url: p for url, p in photos.items() if p and p not in stand_in}
        traits = {cid: _read(card, photos) for cid, card in cards.items()}
        sites = {str(c.get("site") or "").removeprefix("www.") for c in model["cards"].values()}
        for t in traits.values():
            t.websites -= sites

        parent = {cid: cid for cid in cards}
        members = {cid: {cid} for cid in cards}
        apart: dict[str, set[str]] = {}
        for a, b in marks["apart"]:
            apart.setdefault(a, set()).add(b)
            apart.setdefault(b, set()).add(a)

        def root(cid: str) -> str:
            while parent[cid] != cid:
                parent[cid] = parent[parent[cid]]
                cid = parent[cid]
            return cid

        def join(a: str, b: str) -> bool:
            a, b = root(a), root(b)
            if a == b:
                return True
            if len(members[a]) < len(members[b]):
                a, b = b, a
            if any(apart.get(m, set()) & members[a] for m in members[b]):
                return False
            parent[b] = a
            members[a] |= members.pop(b)
            return True

        for a, b in marks["same"]:
            if a in cards and b in cards:
                join(a, b)
        reasons: dict[str, dict[str, Any]] = {}
        for key, info in sorted(model["entities"].items()):
            kind, _, value = key.partition(":")
            if kind not in STRONG or (kind == "email" and ROLE_MAILBOX.match(value)):
                continue
            holders = [cid for cid, card in cards.items() if key in card["subject"]] if info["searched_in"] else []
            holders += [cid for cid in info["cards"] if cid in cards and cid not in holders]
            if len(holders) > 1:
                for cid in holders[1:]:
                    join(holders[0], cid)
            if holders:
                reasons[key] = {"type": kind, "value": info["entity"].get("value"), "what": WORDS[kind],
                                "display": info["entity"].get("display") or info["entity"].get("value"), "holders": holders,
                                "searched": bool(info["searched_in"])}
        with_photo = [cid for cid in cards if traits[cid].photos]
        for i, a in enumerate(with_photo[:400]):
            for b in with_photo[i + 1:400]:
                if photo_distance(traits[a].photos[0][0], traits[b].photos[0][0]) <= PHOTO_SAME:
                    join(a, b)

        units: dict[str, _Traits] = {}
        for cid in cards:
            units.setdefault(root(cid), _Traits()).add(traits[cid])
        held = {}
        for key, reason in reasons.items():
            for cid in reason["holders"]:
                held.setdefault(root(cid), {}).setdefault(key, set()).add(cid)
        solid = sorted((r for r in units if len(units[r].cards) > 1 or any(reasons[k]["searched"] for k in held.get(r, ()))),
                       key=lambda r: (-len(units[r].cards), r))[:PEOPLE_MAX]
        rest = [r for r in units if r not in solid]
        # nothing ties the records together: the username most of them have stands for a person
        if not solid and rest:
            names = Counter(u for r in rest for u in units[r].usernames if len(u) > 2)
            for name, n in names.most_common(PEOPLE_MAX):
                group = [r for r in rest if name in units[r].usernames]
                if n < 2 or len(group) < 2:
                    continue
                # the one that says most stands first, the others are weighed against it
                first = max(group, key=lambda r: (len(units[r].names) + len(units[r].photos) + len(units[r].births), r))
                solid.append(first)
                rest = [r for r in rest if r not in group] + [r for r in group if r != first]
                break

        people = []
        could: dict[str, list[dict[str, Any]]] = {r: [] for r in solid}
        alone = []
        for r in rest:
            best = None
            for person in solid:
                if any(apart.get(c, set()) & members[root(person)] for c in units[r].cards):
                    continue
                score, good, bad = weigh(units[r], units[person])
                if good and (best is None or score > best[0]):
                    best = (score, person, good, bad)
            level = _level(best[0], best[2], best[3]) if best else None
            if best and (level or best[0] > 0):
                could[best[1]].append({"cards": [self._short(model, c) for c in units[r].cards], "level": level or "unlikely",
                                       "score": best[0], "for": best[2], "against": best[3]})
            else:
                alone += [self._short(model, c) for c in units[r].cards]
        # two people the case searched can be one as well: the smaller is weighed against the bigger
        for i, person in enumerate(solid):
            for r in solid[i + 1:]:
                if any(apart.get(c, set()) & members[person] for c in units[r].cards):
                    continue
                score, good, bad = weigh(units[r], units[person])
                level = _level(score, good, bad)
                if level:
                    could[person].append({"cards": [self._short(model, c) for c in units[r].cards], "level": level,
                                          "score": score, "for": good, "against": bad})
        for r in solid:
            unit = units[r]
            order = sorted(unit.cards, key=lambda c: (KINDS.index(cards[c]["kind"]), not cards[c].get("picture"), cards[c]["title"].casefold()))
            why = [{k: v for k, v in reasons[key].items() if k != "holders"} | {"key": key, "count": len(cids)}
                   for key, cids in held.get(r, {}).items() if len(cids) > 1 or reasons[key]["searched"]]
            why.sort(key=lambda w: (not w["searched"], -w["count"]))
            doubts = []
            if len(unit.births) > 1:
                doubts.append(f"Different birth dates: {', '.join(sorted(unit.births))}")
            full = [n for n, _ in unit.names.most_common(12) if len(_words(n)) > 1]
            other = next(((n, m) for i, n in enumerate(full) for m in full[i + 1:]
                          if _script(_words(n)) == _script(_words(m)) and not _words(n) & _words(m)), None)
            if other:
                doubts.append(f"Different names: {other[0]} and {other[1]}")
            photo = next((cards[c]["picture"] for c in order if cards[c].get("picture")), None)
            name = next((n for n, _ in unit.names.most_common() if len(_words(n)) > 1), None) \
                or next((w["display"] for w in why if w["searched"]), None) \
                or next(iter(unit.usernames.values()), None) or cards[order[0]]["title"]
            prints = [p for p, _ in unit.photos[:60]]
            same_photo = any(photo_distance(x, y) <= PHOTO_SAME for i, x in enumerate(prints) for y in prints[i + 1:])
            could[r].sort(key=lambda c: (-c["score"], c["cards"][0]["title"].casefold()))
            people.append({"id": order[0], "name": name, "photo": photo, "why": why[:8], "same_photo": same_photo,
                           "said": sorted(set(sum(([a, b] for a, b in marks["same"] if a in unit.cards and b in unit.cards), []))),
                           "usernames": list(unit.usernames.values())[:12], "names": [n for n, _ in unit.names.most_common(6)],
                           "cards": [self._short(model, c) for c in order], "doubts": doubts, "could_be": could[r]})
        people.sort(key=lambda p: -len(p["cards"]))
        kept_apart = [{"card": self._short(model, a), "from": self._short(model, b)} for a, b in marks["apart"] if a in cards and b in cards]
        out = {"people": people, "alone": alone, "apart": kept_apart, "records": len(cards),
               "photos": {"known": sum(1 for p in photos.values() if p), "waiting": len(self.photos_to_compare(investigation_id))}}
        model["people"] = (marks, out)
        return out
