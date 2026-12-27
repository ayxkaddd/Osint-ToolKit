"""What was collected, kept as it was, and what happened to it since (after the Berkeley
Protocol on Digital Open Source Investigations, OHCHR HR/PUB/20/2, paras 155-175).

    originals/<id>.json.gz   every answer as it was saved: a first run, a follow-up, a retry.
                             Written once. results/ holds the working copy, which assessing,
                             retrying and follow-ups write again.
    log.jsonl                one line for each thing that happened, only ever added to. Each
                             line has the hash of the one before it, so a changed or missing
                             line shows (check_case). It names results by id, never by what was
                             searched, so nothing of a person stays in it when a result is
                             deleted; only a lookup without an answer keeps its query, which
                             nothing else has.
    check.json               the last check

A line's ``files`` are those it says exist from then on ({path in the case: SHA-256}), its
``gone`` those that no longer do. The log shows accidents and changes made by others; it can't
show that the operator didn't make all of it again (the hash of an export, given to somebody
at the time, can)."""
import gzip
import hashlib
import json
import os
import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from utils.files import read_file
from utils.version import clock_synchronized, toolkit_version
from .constants import MANUAL_SERVICE
from .storage import _STORE_LOCK, _file_version, _fsync_dir, _read_gz, _read_json, _write_json_atomic, _write_once, logger

ORIGINAL_NAME = re.compile(r"[A-Za-z0-9_-]{1,200}\.json\.gz")
CHECK_EVERY = timedelta(days=7)
TAIL = 64 * 1024            # a line is far shorter (QUERY_MAX)
QUERY_MAX = 300
PROBLEMS_MAX = 200
# modules that ask many sites, some of which can't tell
SITE_CHECKS = {"email_accounts", "phone_accounts", "username", "email_finder"}
FIRST = ""                  # what the first line has for the hash of the one before

# log file -> (its version, number of its last line, hash of that line)
_LAST_LINE: dict[str, tuple[Any, int, str]] = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line_hash(entry: dict[str, Any]) -> str:
    said = {k: v for k, v in entry.items() if k != "hash"}
    return sha256(json.dumps(said, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def read_log(raw: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the lines, what is wrong with them)."""
    entries, problems = [], []
    before, number = FIRST, 0
    for at, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line.decode("utf-8"))
            if not isinstance(entry, dict):
                raise ValueError
        except ValueError:      # not UTF-8 or not JSON
            problems.append({"what": "log_unreadable", "line": at})
            before = None
            continue
        if entry.get("hash") != _line_hash(entry):
            problems.append({"what": "log_changed", "line": at})
        elif before is not None and (entry.get("prev") != before or entry.get("n") != number + 1):
            problems.append({"what": "log_missing", "line": at})
        before, number = entry.get("hash"), entry.get("n") if isinstance(entry.get("n"), int) else number + 1
        entries.append(entry)
    return entries, problems


def append_log(path: Path, events: Iterable[dict[str, Any]]) -> None:
    """Add lines (under _STORE_LOCK), all of them written and synced at once."""
    known = _LAST_LINE.get(str(path))
    exists = path.exists()
    if known is None or not exists or known[0] != _file_version(path):
        number, before = _last_line(path) if exists else (0, FIRST)
    else:
        number, before = known[1], known[2]
    lines = []
    for event in events:
        number += 1
        entry = {"n": number, "at": utc_now(), **{k: v for k, v in event.items() if v is not None}, "prev": before}
        entry = json.loads(json.dumps(entry, default=str))      # as it will be read
        before = entry["hash"] = _line_hash(entry)
        lines.append(json.dumps(entry, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n")
    if not lines:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab") as f:
        f.write(b"".join(lines))
        f.flush()
        os.fsync(f.fileno())
    if not exists:
        _fsync_dir(path.parent)
    _LAST_LINE[str(path)] = (_file_version(path), number, before)


def _last_line(path: Path) -> tuple[int, str]:
    """(number, hash) of the last line. One cut short by a power cut is set aside first."""
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - TAIL))
        tail = f.read()
    whole = tail.rfind(b"\n") + 1
    if whole < len(tail):
        cut = path.with_name(f"{path.name}.cut-{path.stat().st_mtime_ns}")
        cut.write_bytes(tail[whole:])
        os.truncate(path, size - (len(tail) - whole))
        logger.error("The last line of %s was cut short; it was kept as %s", path, cut.name)
    for line in reversed(tail[:whole].split(b"\n")):
        try:
            entry = json.loads(line.decode("utf-8"))
            return int(entry["n"]), str(entry["hash"])
        except (ValueError, KeyError, TypeError):
            continue
    return 0, FIRST


def files_now(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The files the log says are there: {path: {"sha256", "entry": the line that says so}}."""
    there: dict[str, dict[str, Any]] = {}
    for entry in entries:
        for path in entry.get("gone") or []:
            there.pop(path, None)
        for path, digest in (entry.get("files") or {}).items():
            there[path] = {"sha256": digest, "entry": entry}
    return there


class CustodyMixin:
    def _originals_dir(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / "originals"

    def _log_file(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / "log.jsonl"

    def _log(self, investigation_id, *events: dict[str, Any]) -> None:
        """Add to the case's log. What is saved is saved: a log that can't be written is
        reported, and an original without its line gets one at the next start."""
        try:
            with _STORE_LOCK:
                append_log(self._log_file(investigation_id), events)
        except OSError:
            logger.exception("The log of investigation %s couldn't be written", investigation_id)

    def read_case_log(self, investigation_id) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        try:
            return read_log(read_file(self._log_file(investigation_id)))
        except FileNotFoundError:
            return [], []

    # ---- keeping what was collected ----

    def _keep_original(self, investigation_id, original_id: str, kind: str, part: dict[str, Any],
                       collection: Optional[dict[str, Any]] = None) -> dict[str, str]:
        """Write an answer to originals/ (before the working copy); {path: SHA-256} for the log."""
        collection = {"finished_at": utc_now(), "toolkit": toolkit_version(),
                      "clock_synchronized": clock_synchronized(), **(collection or {})}
        data = {"id": original_id, "kind": kind, **part, "collection": {k: v for k, v in collection.items() if v is not None}}
        raw = json.dumps(data, separators=(",", ":"), default=str, ensure_ascii=False).encode("utf-8")
        packed = gzip.compress(raw, compresslevel=6, mtime=0)
        path = _write_once(self._originals_dir(investigation_id) / f"{original_id}.json.gz", packed)
        return {f"originals/{path.name}": sha256(packed)}

    def _seal(self, investigation_id, results: Iterable[Path]) -> list[dict[str, Any]]:
        """Results without an original (from before they were kept), copied as they are now:
        the lines for the log, which say so. Synced together: a case can have hundreds."""
        folder = self._originals_dir(investigation_id)
        events = []
        for path in results:
            data = read_file(path)
            record = _read_gz(path)
            if not isinstance(record, dict) or not record.get("result_id"):
                continue
            files = {f"originals/{_write_once(folder / path.name, data, sync=False).name}": sha256(data)}
            for part in [record, *(record.get("children") or [])]:      # with the hash taken when they were added
                files.update(manual_files(part.get("result"), part.get("service_name")))
            events.append({"action": "sealed", "result_id": record["result_id"], "module": record.get("service_name"),
                           "method": record.get("method_name"), "collected": record.get("timestamp"), "files": files})
        if events:
            if hasattr(os, "sync"):
                os.sync()
            _fsync_dir(folder)
        return events

    def _catch_up_custody(self, investigation_id) -> int:
        """Every result has an original and every original its line: results from before
        originals were kept are sealed as they are now, and an original whose line was lost
        (a power cut between the two) gets one. Returns how many lines that took."""
        with _STORE_LOCK:
            started = self._log_file(investigation_id).exists()
            entries, _ = self.read_case_log(investigation_id)
            events = self._unlogged(investigation_id, entries)
            kept = {known["entry"].get("result_id") for path, known in files_now(entries).items() if path.startswith("originals/")}
            kept |= {event["result_id"] for event in events}
            results = self._inv_dir(investigation_id) / "results"
            events += self._seal(investigation_id, [path for path in sorted(results.glob("*.json.gz")) if results.is_dir()
                                                    and path.name.removesuffix(".json.gz") not in kept])
            if not started:
                events.insert(0, {"action": "log_started", "toolkit": toolkit_version(),
                                  "note": "Results sealed here were collected earlier and may have been changed before" if events else None})
            if events:
                self._log(investigation_id, *events)
            return len(events)

    def _keep_originals_of_all(self) -> None:
        """At start."""
        for inv_id in self._load_investigations():
            try:
                added = self._catch_up_custody(inv_id)
                if added:
                    logger.info("Investigation %s: %d lines added to its log at start", inv_id, added)
            except OSError:
                logger.exception("The originals of investigation %s couldn't be kept", inv_id)

    def _unlogged(self, investigation_id, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        known = files_now(entries)
        folder = self._originals_dir(investigation_id)
        events = []
        for path in sorted(folder.glob("*.json.gz")) if folder.is_dir() else []:
            if f"originals/{path.name}" not in known:
                original = _read_gz(path) or {}
                files = {f"originals/{path.name}": sha256(read_file(path))}
                for part in [original, *(original.get("children") or [])]:
                    files.update(manual_files(part.get("result"), part.get("service_name")))
                # a sealed copy is the whole record: it has no "kind"
                events.append({"action": "logged_late" if original.get("kind") else "sealed",
                               "result_id": original.get("of") or original.get("result_id") or original.get("id"),
                               "id": original.get("id"), "module": original.get("service_name"),
                               "method": original.get("method_name"), "collected": original.get("timestamp"),
                               "files": files})
        return events

    def log_no_answer(self, investigation_id, service_name: str, method_name: str, query: Any, why: str) -> None:
        """A lookup that was made and left no result."""
        self._log(investigation_id, {"action": "no_answer", "module": service_name, "method": method_name,
                                     "query": str(query)[:QUERY_MAX] if query else None, "why": why})

    def log_export(self, investigation_id: UUID) -> None:
        self._log(investigation_id, {"action": "exported", "note": "Only the .json, without the originals"})

    def case_method(self, investigation_id: UUID, results: list[dict[str, Any]]) -> dict[str, Any]:
        """How the case was collected and what is missing from it, for the report."""
        entries, _ = self.read_case_log(investigation_id)
        modules: dict[str, dict[str, Any]] = {}
        partial, could_not_tell = 0, 0
        for summary in results:
            partial += bool(summary.get("partial"))
            for part in [summary, *(summary.get("children") or [])]:
                module = modules.setdefault(part.get("service_name") or "", {"lookups": 0, "first": None, "last": None})
                at = part.get("timestamp") or summary.get("timestamp") or ""
                module["lookups"] += 1
                module["first"], module["last"] = min(module["first"] or at, at), max(module["last"] or at, at)
            if summary.get("service_name") in SITE_CHECKS:
                found = (self._stored_result(investigation_id, summary["result_id"]) or {}).get("result")
                found = found if isinstance(found, dict) else {}
                errors = (found.get("checks") or {}).get("error") or (found.get("stats") or {}).get("errors") or 0
                could_not_tell += errors if isinstance(errors, int) else len(errors)
        without: dict[tuple[str, str], int] = {}
        gone, sealed, since = set(), 0, None
        for entry in entries:
            action = entry.get("action")
            if action == "no_answer":
                key = (entry.get("module") or "", entry.get("why") or "")
                without[key] = without.get(key, 0) + 1
            elif action == "deleted":
                gone.add(entry.get("result_id"))
            elif action == "restored":
                gone.discard(entry.get("result_id"))
            elif action == "sealed":
                sealed, since = sealed + 1, since or entry.get("at")
        now = datetime.now().astimezone()
        return {"modules": modules, "timezone": f"{now.tzname()} (UTC{now:%z})", "toolkit": toolkit_version(),
                "check": self.last_check(investigation_id), "partial": partial, "could_not_tell": could_not_tell,
                "no_answer": [{"module": module, "why": why, "count": count} for (module, why), count in sorted(without.items())],
                "deleted": len(gone), "sealed": sealed, "sealed_at": since}

    def _files_by_result(self, investigation_id) -> dict[str, dict[str, str]]:
        """{result id: {path: SHA-256}}: what the log has for each result, its follow-ups and retries."""
        found: dict[str, dict[str, str]] = {}
        for path, known in files_now(self.read_case_log(investigation_id)[0]).items():
            found.setdefault(known["entry"].get("result_id"), {})[path] = known["sha256"]
        return found

    # ---- looking at it ----

    def result_custody(self, investigation_id: UUID, result_id: str) -> dict[str, Any]:
        """What the case page says under a result: its originals and what happened to it."""
        entries, _ = self.read_case_log(investigation_id)
        there = files_now(entries)
        originals, history = [], []
        for entry in entries:
            if entry.get("result_id") != result_id:
                continue
            for path, digest in (entry.get("files") or {}).items():
                if path.startswith("originals/") and there.get(path, {}).get("entry") is entry:
                    originals.append({"name": path.partition("/")[2], "sha256": digest, "at": entry["at"], "action": entry["action"],
                                      "method": entry.get("method"), "collected": entry.get("collected")})
            history.append({k: v for k, v in entry.items() if k not in ("files", "gone", "prev", "hash", "result_id")})
        return {"originals": originals, "history": history}

    def originals_of(self, investigation_id: UUID, result_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
        """{result id: [{"file", "sha256", "at", "action", "method", "collected", "unchanged"}]} for the
        report: each original with its hash in the log, compared with the file as it is now."""
        wanted = set(result_ids)
        found: dict[str, list[dict[str, Any]]] = {}
        with _STORE_LOCK:
            for path, known in files_now(self.read_case_log(investigation_id)[0]).items():
                entry = known["entry"]
                if entry.get("result_id") not in wanted or not path.startswith("originals/"):
                    continue
                try:
                    unchanged = sha256(read_file(self._inv_dir(investigation_id) / path)) == known["sha256"]
                except OSError:
                    unchanged = False
                found.setdefault(entry["result_id"], []).append({
                    "file": path, "sha256": known["sha256"], "at": entry["at"], "action": entry["action"],
                    "method": entry.get("method"), "collected": entry.get("collected"), "unchanged": unchanged})
        return found

    def get_original_path(self, investigation_id: UUID, name: str) -> Optional[Path]:
        if not ORIGINAL_NAME.fullmatch(name or ""):
            return None
        path = self._originals_dir(investigation_id) / name
        return path if path.is_file() else None

    # ---- checking ----

    def check_case(self, investigation_id: UUID, log: bool = True) -> dict[str, Any]:
        """Compare every original and added file with the hash taken when it was kept, and
        follow the log. The answer is kept in check.json."""
        with _STORE_LOCK:       # nothing half saved is looked at
            entries, problems = self.read_case_log(investigation_id)
            there = files_now(entries)
            folder = self._inv_dir(investigation_id)
            counts = {"originals": 0, "files": 0}
            for path, known in there.items():
                counts["originals" if path.startswith("originals/") else "files"] += 1
                said = {"file": path, "result_id": known["entry"].get("result_id"), "module": known["entry"].get("module")}
                try:
                    if sha256(read_file(folder / path)) != known["sha256"]:
                        problems.append({"what": "changed", **said})
                except FileNotFoundError:
                    problems.append({"what": "missing", **said})
                except OSError:
                    problems.append({"what": "unreadable", **said})
            for event in self._unlogged(investigation_id, entries):
                problems.append({"what": "not_logged", "file": next(iter(event["files"])), "result_id": event["result_id"]})
            kept = {known["entry"].get("result_id") for path, known in there.items() if path.startswith("originals/")}
            for result_id, entry in self._load_index(investigation_id).items():
                if result_id not in kept:
                    problems.append({"what": "no_original", "result_id": result_id, "module": entry.get("service_name")})
            found = {"at": utc_now(), **counts, "lines": len(entries), "problems_count": len(problems),
                     "problems": problems[:PROBLEMS_MAX]}
            if log:
                self._log(investigation_id, {"action": "checked", "originals_checked": counts["originals"], "files_checked": counts["files"],
                                           "problems": len(problems)})
            _write_json_atomic(self._inv_dir(investigation_id) / "check.json", found)
        if problems:
            logger.error("Investigation %s: %d problems found by its check", investigation_id, len(problems))
        return found

    def last_check(self, investigation_id) -> Optional[dict[str, Any]]:
        found = _read_json(self._inv_dir(investigation_id) / "check.json", None)
        return found if isinstance(found, dict) and found.get("at") else None

    def cases_to_check(self) -> list[UUID]:
        """Those not checked for CHECK_EVERY."""
        before = (datetime.now(timezone.utc) - CHECK_EVERY).isoformat()
        return [UUID(inv_id) for inv_id in self._load_investigations()
                if ((self.last_check(inv_id) or {}).get("at") or "") < before]


def manual_files(result: Any, service_name: str) -> dict[str, str]:
    """{path: SHA-256} of the files something added by hand came with, for the log."""
    if service_name != MANUAL_SERVICE or not isinstance(result, dict):
        return {}
    return {f"files/{f['stored']}": f["sha256"] for f in result.get("files") or [] if f.get("stored") and f.get("sha256")}
