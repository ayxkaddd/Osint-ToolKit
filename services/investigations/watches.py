"""Watched identifiers (watches.json): what is looked up again on a schedule, and what each
time found that no time before had. services/watches.py runs them."""
import re
from datetime import datetime, timedelta
from typing import Any, Optional
from uuid import UUID, uuid4

from services.entities import make_entity, type_label
from .graph import graph_noise
from .storage import _STORE_LOCK, _read_json, _write_json_atomic

EVERY = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
WATCHES_MAX = 50
NEWS_MAX = 100
NEWS_ITEMS = 60
KNOWN_MAX = 20_000
# Facts whose change is news. Not counters (followers, posts): they change every day
CHANGE_LABELS = re.compile(r"^((full |display |real )?name|bio|about|description|headline|location|city|country|website|company|"
                           r"job|work|email|phone|username|registrar|registrant|organi[sz]ation|expires|expiry|name ?servers?|"
                           r"status|isp|carrier|network|verified|private)$", re.I)


def _now() -> datetime:
    return datetime.now()


class WatchesMixin:
    def _watches_file(self, investigation_id):
        return self._inv_dir(investigation_id) / "watches.json"

    def _load_watches(self, investigation_id) -> list[dict[str, Any]]:
        data = _read_json(self._watches_file(investigation_id), {})
        rows = data.get("watches") if isinstance(data, dict) else None
        return [w for w in rows or [] if isinstance(w, dict) and w.get("id")]

    def _save_watches(self, investigation_id, watches: list[dict[str, Any]]) -> None:
        _write_json_atomic(self._watches_file(investigation_id), {"watches": watches})

    @staticmethod
    def _public_watch(watch: dict[str, Any]) -> dict[str, Any]:
        return {**{k: v for k, v in watch.items() if k != "known"}, "label": type_label(watch["type"]),
                "unseen": sum(1 for n in watch.get("news") or [] if not n.get("seen"))}

    def get_watches(self, investigation_id: UUID) -> list[dict[str, Any]]:
        return [self._public_watch(w) for w in self._load_watches(investigation_id)]

    def add_watch(self, investigation_id: UUID, entity_type: str, value: str, modules: list[str], every: str,
                  allow_paid: bool = False) -> dict[str, Any]:
        """``modules``: checked by the route. Watching the same identifier again changes its watch."""
        entity = make_entity(entity_type, value, typed=True)
        if entity is None:
            raise ValueError(f"Not a valid {type_label(entity_type).lower()}")
        if every not in EVERY:
            raise ValueError("Choose daily, weekly or monthly")
        if not modules:
            raise ValueError("Choose at least one module")
        with _STORE_LOCK:
            watches = self._load_watches(investigation_id)
            watch = next((w for w in watches if w["type"] == entity.type and w["value"] == entity.value), None)
            if watch is None:
                if len(watches) >= WATCHES_MAX:
                    raise ValueError(f"A case can watch {WATCHES_MAX} identifiers")
                watch = {"id": uuid4().hex[:12], "type": entity.type, "value": entity.value,
                         "display": entity.display or entity.value, "created_at": _now().isoformat(timespec="seconds"),
                         "runs": {}, "news": [], "known": {}}
                watches.append(watch)
            watch.update(modules=list(dict.fromkeys(modules)), every=every, allow_paid=bool(allow_paid), paused=False)
            # what the case already holds is what is known: the first run is due now and says what is newer
            watch["next_at"] = _now().isoformat(timespec="seconds")
            self._save_watches(investigation_id, watches)
        return self._public_watch(watch)

    def update_watch(self, investigation_id: UUID, watch_id: str, **changes) -> Optional[dict[str, Any]]:
        """``paused``, ``every``, ``seen`` (its news was read), ``due`` (run it now)."""
        with _STORE_LOCK:
            watches = self._load_watches(investigation_id)
            watch = next((w for w in watches if w["id"] == watch_id), None)
            if watch is None:
                return None
            if changes.get("every"):
                if changes["every"] not in EVERY:
                    raise ValueError("Choose daily, weekly or monthly")
                watch["every"] = changes["every"]
                since = datetime.fromisoformat(watch["last_at"]) if watch.get("last_at") else _now() - EVERY[watch["every"]]
                watch["next_at"] = (since + EVERY[watch["every"]]).isoformat(timespec="seconds")
            if changes.get("paused") is not None:
                watch["paused"] = bool(changes["paused"])
            if changes.get("seen"):
                for item in watch["news"]:
                    item["seen"] = True
            if changes.get("due"):
                watch.update(next_at=_now().isoformat(timespec="seconds"), paused=False)
            self._save_watches(investigation_id, watches)
        return self._public_watch(watch)

    def delete_watch(self, investigation_id: UUID, watch_id: str) -> bool:
        with _STORE_LOCK:
            watches = self._load_watches(investigation_id)
            left = [w for w in watches if w["id"] != watch_id]
            if len(left) == len(watches):
                return False
            self._save_watches(investigation_id, left)
        return True

    def due_watches(self) -> list[tuple[str, dict[str, Any]]]:
        """[(investigation id, watch)] to run now, the longest due first; none of an archived case."""
        now = _now().isoformat(timespec="seconds")
        due = []
        for investigation_id, info in self._load_investigations().items():
            if (info or {}).get("status") == "archived" or not self._watches_file(investigation_id).is_file():
                continue
            due += [(investigation_id, w) for w in self._load_watches(investigation_id)
                    if not w.get("paused") and (w.get("next_at") or "") <= now]
        return sorted(due, key=lambda d: d[1].get("next_at") or "")

    def _found_by(self, investigation_id, result_ids: set[str]) -> tuple[dict[str, dict], dict[str, dict]]:
        """What those results found: cards by key (with the facts worth comparing) and identifiers."""
        cards, identifiers = {}, {}
        raw = self._cards_snapshot(investigation_id)["raw"]
        for result_id in result_ids:
            for card in raw.get(result_id) or []:
                if card.get("kind") == "section" or not card.get("key") or result_id in card["key"]:
                    continue        # a key made of the result's id is new each time
                cards[card["key"]] = {
                    "kind": card["kind"], "title": card.get("title"), "subtitle": card.get("subtitle"),
                    "url": card.get("url"), "date": card.get("date"), "flags": card.get("flags") or [],
                    "facts": {label: value for label, value in card.get("facts") or [] if CHANGE_LABELS.match(label.strip())}}
        for key, entity in self._entities_snapshot(investigation_id)["raw"].items():
            if any(s.get("result_id") in result_ids and s.get("role") != "searched" for s in entity.get("sources") or []) \
                    and entity.get("status") != "false_positive" and not graph_noise(entity):
                identifiers[key] = {"type": entity.get("type"), "value": entity.get("value"),
                                    "display": entity.get("display") or entity.get("value")}
        return cards, identifiers

    def watch_ran(self, investigation_id: UUID, watch_id: str, module_id: str, service: str, module_name: str,
                  result_id: Optional[str], error: Optional[str] = None) -> Optional[dict[str, Any]]:
        """Compares a run with everything the watch's module found before. News is kept with the
        watch; a run without any is deleted again, or a daily watch would fill the case with
        the same answer. What one run misses is no news (a site that didn't answer today), nor is
        its coming back. Returns the news."""
        with _STORE_LOCK:
            watches = self._load_watches(investigation_id)
            watch = next((w for w in watches if w["id"] == watch_id), None)
            if watch is None:
                return None
            now = _now().isoformat(timespec="seconds")
            run = watch.setdefault("runs", {}).setdefault(module_id, {"name": module_name})
            run.update(at=now, error=error)
            news = None
            if result_id and not error:
                known = watch.setdefault("known", {}).setdefault(module_id, {"cards": {}, "identifiers": []})
                # what this module's earlier lookups of it found, by whoever ran them
                earlier = {s["result_id"] for s in self.previous_lookups(investigation_id, f"{watch['type']}:{watch['value']}")
                           if s.get("service") == service and s.get("result_id") != result_id}
                before_cards, before_ids = self._found_by(investigation_id, earlier)
                old_cards = {**{k: c["facts"] for k, c in before_cards.items()}, **known["cards"]}
                old_ids = set(known["identifiers"]) | before_ids.keys()
                first = not earlier and not known["cards"] and not known["identifiers"] and not run.get("compared")
                cards, identifiers = self._found_by(investigation_id, {result_id})
                new_cards = [c | {"key": k} for k, c in cards.items() if k not in old_cards]
                new_ids = [e for k, e in identifiers.items() if k not in old_ids]
                changed = [{"title": c["title"], "label": label, "before": old_cards[k][label], "after": value}
                           for k, c in cards.items() if k in old_cards
                           for label, value in c["facts"].items() if label in old_cards[k] and old_cards[k][label] != value]
                known["cards"] = dict(list({**old_cards, **{k: {**old_cards.get(k, {}), **c["facts"]} for k, c in cards.items()}}.items())[-KNOWN_MAX:])
                known["identifiers"] = sorted(old_ids | identifiers.keys())[:KNOWN_MAX]
                run["compared"] = True
                if first:
                    run["result_id"] = result_id
                elif new_cards or new_ids or changed:
                    run["result_id"] = result_id
                    news = {"id": uuid4().hex[:12], "at": now, "module": module_id, "name": module_name, "result_id": result_id,
                            "cards": [{k: c[k] for k in ("kind", "title", "subtitle", "url", "date", "flags")} for c in new_cards[:NEWS_ITEMS]],
                            "identifiers": new_ids[:NEWS_ITEMS], "changed": changed[:NEWS_ITEMS],
                            "more": sum(max(0, len(x) - NEWS_ITEMS) for x in (new_cards, new_ids, changed)), "seen": False}
                    watch["news"] = ([news] + watch.get("news", []))[:NEWS_MAX]
                elif earlier:
                    self.delete_result(investigation_id, result_id, keep=False, why="a watch's run that found nothing new")
            self._save_watches(investigation_id, watches)
        return news

    def watch_finished(self, investigation_id: UUID, watch_id: str) -> None:
        with _STORE_LOCK:
            watches = self._load_watches(investigation_id)
            for watch in watches:
                if watch["id"] == watch_id:
                    now = _now()
                    watch.update(last_at=now.isoformat(timespec="seconds"),
                                 next_at=(now + EVERY.get(watch["every"], EVERY["weekly"])).isoformat(timespec="seconds"))
            self._save_watches(investigation_id, watches)
