"""Search over every investigation (Ctrl+K): cases, identifiers, results and notes."""
import re
from typing import Any, Optional
from uuid import UUID

from .constants import NOTE_REFERENCE
from .storage import _file_version, _read_json

# What a file holds, ready to be searched, kept until the file changes: {path: (version, rows)}
_ROWS: dict[str, tuple[Any, list]] = {}
# A number as people write it ("+1 (415) 555-26"): its digits are searched for
NUMBER = re.compile(r"\+?[\s().-]*\d[\d\s().-]*")     # for fullmatch: one way to read it
SNIPPET = 90


def _score(text: str, words: list[str]) -> Optional[int]:
    """How well a text fits: 0 is it, 1 starts with it, 2 a word in it does, 3 has it
    somewhere, None when a word is missing."""
    if not all(word in text for word in words):
        return None
    query = " ".join(words)
    if text == query:
        return 0
    if text.startswith(query):
        return 1
    return 2 if all(re.search(rf"(?<!\w){re.escape(word)}", text) for word in words) else 3


def _snippet(text: str, word: str) -> str:
    """The part of a note around the word that was found."""
    text = " ".join(text.split())
    start = max(0, text.casefold().find(word) - SNIPPET // 3)
    cut = text[start:start + SNIPPET]
    return f"{'…' if start else ''}{cut}{'…' if start + SNIPPET < len(text) else ''}"


class SearchMixin:
    def _rows(self, path, read) -> list:
        try:
            version = _file_version(path)
        except FileNotFoundError:
            _ROWS.pop(str(path), None)
            return []
        cached = _ROWS.get(str(path))
        if cached is None or cached[0] != version:
            cached = _ROWS[str(path)] = (version, read())
        return cached[1]

    def _identifier_rows(self, investigation_id) -> list[tuple[str, dict[str, Any]]]:
        # (the dicts are the ones entities.json is kept as in memory: read, never changed)
        return self._rows(self._entities_file(investigation_id), lambda: [
            (f"{e.get('value') or ''}\n{e.get('display') or ''}".casefold(), e)
            for e in self._entities_snapshot(investigation_id)["raw"].values()
            if e.get("status") != "false_positive"])

    def _result_rows(self, investigation_id) -> list[dict[str, Any]]:
        def read():
            return [{"result_id": r["result_id"], "service": r.get("service_name"), "target": r.get("target"),
                     "summary": r.get("summary"), "timestamp": r.get("timestamp") or "",
                     "text": " ".join(str(v) for v in (r.get("target"), r.get("summary"),
                                                       *(c.get("target") for c in r.get("children") or [])) if v).casefold()}
                    for r in self._load_index(investigation_id).values()]
        return self._rows(self._index_file(investigation_id), read)

    def _note_rows(self, investigation_id) -> list[dict[str, Any]]:
        def read(path):
            note = _read_json(path, None)
            if not note or note.get("note_type") == "auto":
                return []
            content = NOTE_REFERENCE.sub(lambda m: m.group(3) or m.group(2), note.get("content") or "")
            return [{"note_id": note["note_id"], "title": note.get("title") or "Untitled note", "content": content,
                     "updated_at": note.get("updated_at") or note.get("created_at") or ""}]
        folder = self._notes_dir(investigation_id)
        return [row for path in (folder.glob("*.json") if folder.exists() else ())
                for row in self._rows(path, lambda path=path: read(path))]

    def last_lookup(self, investigation_id: UUID) -> Optional[dict[str, Any]]:
        """The newest result: {result_id, service, target, summary, timestamp}."""
        rows = self._result_rows(investigation_id)
        if not rows:
            return None
        newest = max(rows, key=lambda r: r["timestamp"])
        return {k: v for k, v in newest.items() if k != "text"}

    def search_everything(self, query: str, names: dict[str, str], limit: int = 6) -> dict[str, list[dict[str, Any]]]:
        """What the query is found in, in all investigations, the best first: ``cases``,
        ``identifiers``, ``results`` and ``notes``. The current investigation comes before the
        others, then the last changed. ``names``: a service's name as people know it."""
        words = query.casefold().split()
        found: dict[str, list] = {"cases": [], "identifiers": [], "results": [], "notes": []}
        if not words:
            return found
        digits = re.sub(r"\D", "", query).lstrip("0") if NUMBER.fullmatch(query.strip()) else ""
        number = digits if len(digits) >= 4 else ""

        current = str(self.get_current_investigation() or "")
        cases = sorted(self._load_investigations().items(), key=lambda i: i[1].get("updated_at") or "", reverse=True)
        cases.sort(key=lambda i: i[0] != current)
        for order, (case_id, info) in enumerate(cases):
            case = {"investigation_id": case_id, "case": info.get("name") or "Untitled"}
            score = _score(case["case"].casefold(), words)
            if score is None and _score(str(info.get("description") or "").casefold(), words) is not None:
                score = 3
            if score is not None:
                found["cases"].append(((score, order), {**case, "status": info.get("status") or "active",
                                                        "results_count": info.get("results_count") or 0}))
            for text, entity in self._identifier_rows(case_id):
                fits = [s for s in (_score(part, words) for part in text.split("\n")) if s is not None]
                if number and number in text:
                    fits.append(1)
                if fits:
                    sources = entity.get("sources") or []
                    searched = any(s.get("role") == "searched" for s in sources)
                    rank = (min(fits), order, not entity.get("status"), not searched, -len(sources), entity["value"])
                    found["identifiers"].append((rank, {**case, "type": entity["type"], "value": entity["value"],
                                                        "display": entity.get("display") or entity["value"]}))
            for row in self._result_rows(case_id):
                name = names.get(row["service"]) or str(row["service"] or "").replace("_", " ").capitalize()
                score = _score(f"{row['text']} {name.casefold()}", words)
                if score is None and number and number in row["text"]:
                    score = 1
                if score is not None:
                    found["results"].append(((score, order), row["timestamp"], {
                        **case, "module": name, **{k: row[k] for k in ("result_id", "target", "summary", "timestamp")}}))
            for row in self._note_rows(case_id):
                title = _score(row["title"].casefold(), words)
                score = title if title is not None else _score(f"{row['title']} {row['content']}".casefold(), words)
                if score is not None:
                    found["notes"].append(((title is None, score, order), row["updated_at"], {
                        **case, "note_id": row["note_id"], "title": row["title"],
                        "snippet": _snippet(row["content"], words[0])}))
        for kind in ("results", "notes"):           # the newest first among equals
            found[kind].sort(key=lambda r: r[1], reverse=True)
        return {kind: [row[-1] for row in sorted(rows, key=lambda r: r[0])[:limit]] for kind, rows in found.items()}
