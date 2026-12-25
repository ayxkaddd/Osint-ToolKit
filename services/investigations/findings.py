"""What the case's cards say, in the shapes the investigation page and the report show: the
overview, the table of accounts and breaches, and the places on the map."""
import csv
import io
import re
from typing import Any, Optional
from uuid import UUID

from services.geodata import locate
from .cards import CARD_KIND_ONE
from .constants import MANUAL_SERVICE

PLACE_LABEL = re.compile(r"^(location|city|town|hometown|address|address street|country|region|place|locality|"
                         r"coordinates|lat(itude)?[ ,/]+lon(gitude)?|geo|birthplace|birth place|lives in|current city)$", re.I)
# whose place it is: the network an address or a number is on, or what the person said
NETWORK_NOTE = "Where the IP address is registered: often the provider's city, not the person's."
PHONE_NOTE = "The area the number was given out in, not where the phone is."
PLACES_MAX = 300
USERNAME_KEYS = ("username:", "telegram_username:")
COLUMNS = (("kind", "Kind"), ("title", "Site or record"), ("site", "Domain"), ("who", "Username or name"), ("searched", "Found by searching"),
           ("date", "Date"), ("category", "Category"), ("leaked", "Leaked"), ("url", "Link"), ("module", "Module"),
           ("found_at", "Looked up"))


def _said(card: dict[str, Any]) -> list[str]:
    return [k.split(":", 1)[1] for k in card["own"] + card["exposed"] if k.startswith(USERNAME_KEYS)]


def _cell(value: Any) -> str:
    """A CSV cell a spreadsheet can't take for a formula."""
    text = str(value if value is not None else "")
    return f"'{text}" if text[:1] in "=@\t\r" or (text[:1] in "+-" and not re.fullmatch(r"[+-][\d\s().-]+", text)) else text


class FindingsMixin:
    def case_table(self, investigation_id: UUID, names: dict[str, str]) -> list[dict[str, Any]]:
        """Every record the lookups found, a row each (accounts and breaches first)."""
        model = self._graph_model(investigation_id)
        rows = []
        for card_id, card in model["cards"].items():
            run = card["runs"][-1] if card["runs"] else {}
            searched = [model["entities"][k]["entity"] for k in card["subject"]]
            rows.append({
                "id": card_id, "kind": card["kind"], "kind_label": CARD_KIND_ONE.get(card["kind"], card["kind"]),
                "title": card["title"], "site": card.get("site") or "",
                "who": next(iter(_said(card)), None) or card.get("subtitle") or "",
                "searched": [{"type": e.get("type"), "value": e.get("value"), "display": e.get("display") or e.get("value")}
                             for e in searched],
                "date": card.get("date") or "", "category": card.get("category") or "", "flags": card["flags"],
                "url": card.get("url") or "", "picture": card.get("picture") or "",
                "module": ", ".join(dict.fromkeys(names.get(r["service"], str(r["service"] or "").replace("_", " "))
                                                  for r in card["runs"])),
                "facts": card["facts"][:12], "result_id": run.get("result_id"), "found_at": (run.get("timestamp") or "")[:19],
            })
        order = {"account": 0, "breach": 1, "person": 2}
        rows.sort(key=lambda r: (order.get(r["kind"], 3), r["kind"], r["title"].casefold(), r["who"].casefold()))
        return rows

    def case_table_csv(self, rows: list[dict[str, Any]]) -> str:
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow([label for _, label in COLUMNS] + ["Details"])
        for row in rows:
            row = {**row, "kind": row["kind_label"], "leaked": ", ".join(row["flags"]),
                   "searched": ", ".join(str(s["display"]) for s in row["searched"])}
            writer.writerow([_cell(row[key]) for key, _ in COLUMNS]
                            + [_cell("; ".join(f"{label}: {value}" for label, value in row["facts"]))])
        return "\ufeff" + out.getvalue()       # Excel reads UTF-8 only with this mark

    def case_places(self, investigation_id: UUID) -> dict[str, Any]:
        """The places the records name, put on the map without asking anyone (services/geodata).
        {"places": [{lat, lon, name, precision, approximate, note, records}], "unplaced": [text]}"""
        model = self._graph_model(investigation_id)
        spots: dict[tuple, dict[str, Any]] = {}
        unplaced: dict[str, None] = {}
        for card_id, card in model["cards"].items():
            facts = [(label, str(value)) for label, value in card["facts"] if PLACE_LABEL.match(label.strip())]
            if not facts:
                continue
            by = {label.strip().lower(): value for label, value in facts}
            tries = [(value, label.strip().lower() in ("country", "region")) for label, value in facts]
            # a town and its country in two facts say more together
            town = next((by[k] for k in ("city", "town", "locality", "hometown", "current city") if k in by), None)
            if town and "," not in town and by.get("country"):
                tries.insert(0, (f"{town}, {by['country']}", False))
            found, said = None, None
            for text, is_country in tries:
                place = locate(text, country=is_country)
                if place and (found is None or _exactness(place) > _exactness(found)):
                    found, said = place, text
            if found is None:
                for text, _ in tries:
                    if len(re.findall(r"\w", text)) >= 3:
                        unplaced[text] = None
                continue
            network = card["kind"] == "network"
            note = (PHONE_NOTE if card["key"].startswith("network:phone:") else NETWORK_NOTE) if network else None
            spot = spots.setdefault((found["lat"], found["lon"], network), {
                **{k: found[k] for k in ("lat", "lon", "name", "precision", "guess")},
                "approximate": network or found["precision"] in ("region", "country") or found["guess"],
                "network": network, "note": note, "records": []})
            spot["records"].append({"id": card_id, "title": card["title"], "subtitle": card.get("subtitle"), "kind": card["kind"],
                                    "said": said, "date": card.get("date"),
                                    "result_id": card["runs"][-1]["result_id"] if card["runs"] else None})
        places = sorted(spots.values(), key=lambda p: (p["network"], -len(p["records"]), p["name"]))
        return {"places": places[:PLACES_MAX], "unplaced": list(unplaced)[:50]}

    def case_overview(self, investigation_id: UUID, names: dict[str, str]) -> dict[str, Any]:
        """The page a case opens on: what is known (as the graph's "What we know"), and the last lookups."""
        summary = self.graph_summary(investigation_id)
        results = sorted(self.get_investigation_results(investigation_id), key=lambda r: r.get("timestamp") or "", reverse=True)
        recent = [{"result_id": r["result_id"], "module": names.get(r["service_name"], r["service_name"].replace("_", " ")),
                   "target": r.get("target"), "summary": r.get("summary"), "timestamp": r.get("timestamp")} for r in results[:6]]
        return {**summary, "recent": recent, "results": len(results)}

    def case_words(self, investigation_id: UUID, results: list[dict[str, Any]], names: dict[str, str]) -> list[str]:
        """The report's opening: what was looked up and what came of it, in sentences."""
        s = self.graph_summary(investigation_id)
        looked_up = [e for e in self.get_entities(investigation_id) if e.get("searched") and e.get("status") != "false_positive"]
        lines = []
        real = [r for r in results if r.get("service_name") != MANUAL_SERVICE]
        if real:
            days = sorted({(r.get("timestamp") or "")[:10] for r in real} - {""})
            when = f" on {days[0]}" if len(days) == 1 else f" between {days[0]} and {days[-1]}" if days else ""
            modules = len({r["service_name"] for r in real})
            what = _listed([str(e.get("display") or e["value"]) for e in looked_up], 5)
            lines.append(f"{_count(len(real), 'lookup')} with {_count(modules, 'module')} {'was' if len(real) == 1 else 'were'} made{when}"
                         + (f", starting from {what}." if what else "."))
        added = len(results) - len(real)
        if added:
            lines.append(f"{_count(added, 'item')} found outside the toolkit {'was' if added == 1 else 'were'} added by hand.")
        accounts = sum(s["accounts"].values())
        breaches = s["breaches"]
        if accounts:
            top = [f"{n} {category}" for category, n in list(s["accounts"].items())[:3]]
            lines.append(f"{_count(accounts, 'account')} {'was' if accounts == 1 else 'were'} found"
                         + (f" (most of them: {', '.join(top)})." if len(s["accounts"]) > 1 else "."))
        if breaches["count"]:
            lines.append(f"The searched identifiers are in {_count(breaches['count'], 'breach', 'breaches')}"
                         + (f"; {breaches['passwords']} of them exposed a password." if breaches["passwords"] else "."))
        said = [n["display"] for n in s["names"] if n["sources"] > 1 or n["status"] in ("confirmed", "important")]
        if said:
            lines.append(f"The names that come up in more than one record or were confirmed: {_listed(said, 4)}.")
        contacts = [r["display"] for r in s["emails"] + s["phones"] if not r["searched"] and (r["sources"] > 1 or r["status"] in ("confirmed", "important"))]
        if contacts:
            lines.append(f"Contacts found besides the ones searched: {_listed(contacts, 5)}.")
        if s["places"]:
            lines.append(f"Places named in the records: {_listed([p['value'] for p in s['places']], 4)}.")
        confirmed = [e for e in self.get_entities(investigation_id) if e.get("status") in ("confirmed", "important")]
        lines.append(f"{_count(len(confirmed), 'identifier')} {'is' if len(confirmed) == 1 else 'are'} marked confirmed or important."
                     if confirmed else "No identifier has been marked confirmed: what follows is what the sources said, not verified facts.")
        if s["leads"]["open"]:
            lines.append(f"{_count(s['leads']['open'], 'identifier')} found {'has' if s['leads']['open'] == 1 else 'have'} not been looked up yet.")
        return lines


def _exactness(place: dict[str, Any]) -> int:
    return {"country": 0, "region": 1, "city": 2, "point": 3}[place["precision"]] * 2 - bool(place["guess"])


def _count(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _listed(values: list[str], limit: int) -> str:
    values = list(dict.fromkeys(values))
    more = len(values) - limit
    if more > 0:
        return f"{', '.join(values[:limit])} and {more} more"
    return " and ".join([", ".join(values[:-1]), values[-1]]) if len(values) > 1 else "".join(values)
