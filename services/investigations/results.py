"""Saved results: the index, triage, moving between cases, and what changed since the last run."""
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from services.entities import extract_entities
from utils.files import read_file
from .custody import manual_files
from .retries import MERGERS, better_run
from .constants import CHANGES_MAX_PATHS, CHANGES_MAX_VALUES, INDEX_VERSION, MANUAL_SERVICE, SERVICE_RENAMES, TRIAGE_STATUSES
from .storage import _STORE_LOCK, _new_result_id, _read_gz, _valid_id, _write_gz_atomic, _write_once, logger
from .summaries import _leaf_values, _path_label, find_target, summarize


def _reanalyze_whois(record: dict[str, Any]) -> None:
    result = record.get("result")
    if record.get("method_name") != "lookup_whois_history" or not isinstance(result, dict):
        return
    from services.whois_service import reanalyzed

    record["result"] = reanalyzed(result)


class ResultsMixin:
    def save_investigation_result(
        self,
        investigation_id: UUID,
        service_name: str,
        method_name: str,
        parameters: dict[str, Any],
        result: Any,
        result_id: Optional[str] = None,
        parent_result_id: Optional[str] = None,
        partial: bool = False,
        collection: Optional[dict[str, Any]] = None
    ) -> str:
        """Save a result and return its result id.

        With ``parent_result_id`` the result is attached as a child of that
        result (a follow-up lookup on the same target). Repeating the same
        follow-up (same method + parameters) replaces the earlier child instead
        of piling up duplicates (its original is kept). Returns the id of the top-level
        result. ``collection``: how it was collected, kept with the original (custody.py).
        """
        if not self.get_investigation_info(investigation_id):
            raise ValueError(f"Investigation with ID {investigation_id} does not exist. Create it first.")

        service_name = SERVICE_RENAMES.get(service_name, service_name)
        saved_id, child_id = self._store_result(investigation_id, service_name, method_name, parameters, result,
                                                result_id, parent_result_id, partial, collection)
        # the share links it found are read in the background (services/share_link_auto.py)
        from services import apple_phones_auto, share_link_auto
        share_link_auto.after_save(investigation_id, saved_id, child_id, service_name, partial)
        apple_phones_auto.after_save(investigation_id, saved_id, child_id, service_name, partial, result)
        return saved_id

    def save_retry(self, investigation_id: UUID, retry_of: str, service_name: str, method_name: str,
                   parameters: dict[str, Any], result: Any, partial: bool = False,
                   whole: bool = False, original_id: Optional[str] = None,
                   collection: Optional[dict[str, Any]] = None) -> Optional[str]:
        """Put a retry's answers into the result it retried (see retries.py) and return its id;
        None when that isn't possible (deleted meanwhile, another lookup): save it as its own then.
        ``whole``: the lookup was run again from the start, not only what couldn't tell."""
        service_name = SERVICE_RENAMES.get(service_name, service_name)
        with _STORE_LOCK:
            record = self._stored_result(investigation_id, retry_of) if _valid_id(retry_of) else None
            if not record or (record.get("service_name"), record.get("method_name")) != (service_name, method_name):
                return None
            old = record.get("result")
            if whole:
                if record.get("parameters") != parameters:
                    return None
                if better_run(old, record.get("partial", False), result, partial):
                    record.update(result=result, partial=partial)
            else:
                merge = MERGERS.get(service_name)
                merged = merge(old, result) if merge and isinstance(old, dict) and isinstance(result, dict) else None
                if merged is None:
                    return None
                record["result"] = merged
            # the lookup keeps its place and time; when its answers were last added to
            record["retried_at"] = datetime.now().isoformat()
            original_id = original_id or _new_result_id()
            about = {"service_name": service_name, "method_name": method_name}
            files = self._keep_original(investigation_id, original_id, "retry", {
                "of": retry_of, **about, "parameters": parameters, "result": result, "partial": partial,
                "whole": whole, "timestamp": record["retried_at"]}, collection)
            self._write_result(investigation_id, record)
            self._log(investigation_id, {"action": "retried", "result_id": retry_of, "id": original_id, "module": service_name,
                                         "method": method_name, "partial": partial or None, "files": files})
            self._touch(investigation_id)
        from services import apple_phones_auto, share_link_auto
        share_link_auto.after_save(investigation_id, retry_of, None, service_name, record.get("partial", False))
        apple_phones_auto.after_save(investigation_id, retry_of, None, service_name,
                                     record.get("partial", False), record.get("result"))
        return retry_of

    def _store_result(self, investigation_id, service_name, method_name, parameters, result,
                      result_id, parent_result_id, partial, collection=None) -> tuple[str, Optional[str]]:
        """Write the result: its original, then the working copy, then the line in the log;
        (the top-level result's id, the follow-up's id when it is one)."""
        now = datetime.now()
        result_id = result_id or _new_result_id()
        part = {"service_name": service_name, "method_name": method_name, "parameters": parameters,
                "result": result, "partial": partial, "timestamp": now.isoformat()}
        event = {"id": result_id, "module": service_name, "method": method_name, "partial": partial or None}
        by_hand = manual_files(result, service_name)

        with _STORE_LOCK:
            if parent_result_id and _valid_id(parent_result_id):
                parent = self._stored_result(investigation_id, parent_result_id)
                if parent is not None:
                    child = {
                        "child_id": result_id,
                        "service_name": service_name,
                        "method_name": method_name,
                        "parameters": parameters,
                        "result": result,
                        "summary": summarize(result),
                        "partial": partial,
                        "timestamp": now.isoformat(),
                    }
                    # Several things added by hand under one result are all kept
                    children = [
                        c for c in parent.get("children", [])
                        if service_name == MANUAL_SERVICE
                        or not (c.get("method_name") == method_name and c.get("parameters") == parameters)
                    ]
                    children.append(child)
                    parent["children"] = children
                    files = self._keep_original(investigation_id, result_id, "follow_up",
                                                {"of": parent["result_id"], **part}, collection)
                    self._write_result(investigation_id, parent)
                    self._log(investigation_id, {"action": "added" if service_name == MANUAL_SERVICE else "follow_up",
                                                 "result_id": parent["result_id"], **event, "files": {**files, **by_hand}})
                    return parent["result_id"], child["child_id"]

            record = {
                "result_id": result_id,
                "investigation_id": str(investigation_id),
                "service_name": service_name,
                "method_name": method_name,
                "parameters": parameters,
                "result": result,
                "partial": partial,
                "children": [],
                "timestamp": now.isoformat(),
                "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            }
            files = self._keep_original(investigation_id, result_id, "lookup", part, collection)
            self._write_result(investigation_id, record)
            self._log(investigation_id, {"action": "added" if service_name == MANUAL_SERVICE else "collected",
                                         "result_id": result_id, **event, "files": {**files, **by_hand}})
            self._touch(investigation_id)
            return result_id, None

    @staticmethod
    def _index_entry(record: dict[str, Any], size: int) -> dict[str, Any]:
        return {
            "result_id": record["result_id"],
            "service_name": record["service_name"],
            "method_name": record["method_name"],
            "parameters": record.get("parameters"),
            "target": find_target(record.get("parameters") or {}),
            "summary": summarize(record.get("result")),
            "partial": record.get("partial", False),
            "children": [
                {
                    "child_id": c.get("child_id"),
                    "service_name": c.get("service_name"),
                    "method_name": c.get("method_name"),
                    "target": find_target(c.get("parameters") or {}),
                    "summary": summarize(c.get("result")),
                    "timestamp": c.get("timestamp"),
                }
                for c in record.get("children", [])
            ],
            "timestamp": record["timestamp"],
            "size": size,
            "triage": record.get("triage"),
        }

    def _write_result(self, investigation_id, record: dict[str, Any]) -> None:
        """Write a full record and refresh its index entry, identifiers and cards. Once the
        record is on disk the result is saved: when one of the files made from it can't be
        written, the case is marked, and they are all made again by the next save or start."""
        with _STORE_LOCK:
            size = _write_gz_atomic(self._result_file(investigation_id, record["result_id"]), record)
            marker = self._reindex_marker(investigation_id)
            try:
                if marker.exists():
                    self._reindex(investigation_id)
                    marker.unlink(missing_ok=True)
                else:
                    self._add_to_indexes(investigation_id, record, size)
            except OSError:
                logger.exception("Result %s is saved, but not yet its identifiers and cards", record["result_id"])
                marker.touch()

    def _reindex_marker(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / ".reindex"

    def _add_to_indexes(self, investigation_id, record: dict[str, Any], size: int) -> None:
        with _STORE_LOCK:
            index = self._load_index(investigation_id)
            index[record["result_id"]] = self._index_entry(record, size)
            self._save_index(investigation_id, index)
            entities = self._entities_to_change(investigation_id)
            self._apply_record_entities(entities, record)
            self._save_entities(investigation_id, entities)
            self._keep_entities(investigation_id, entities)
            self._update_cards(investigation_id, [record])

    def _records(self, investigation_id) -> list[dict[str, Any]]:
        """Every result file of a case, read from disk."""
        folder = self._inv_dir(investigation_id) / "results"
        records = []
        for path in sorted(folder.glob("*.json.gz")) if folder.exists() else []:
            record = _read_gz(path)
            if isinstance(record, dict) and record.get("result_id"):
                records.append(record)
        return records

    def _rebuild_index(self, investigation_id) -> dict[str, Any]:
        """index.json again from the result files (it couldn't be read)."""
        with _STORE_LOCK:
            index = {}
            for record in self._records(investigation_id):
                path = self._result_file(investigation_id, record["result_id"])
                index[record["result_id"]] = self._index_entry(record, path.stat().st_size)
            self._save_index(investigation_id, index)
            return index

    def _rebuild_entities(self, investigation_id) -> dict[str, Any]:
        """entities.json again from the result files (it couldn't be read; the marks
        set on identifiers are in the copy kept aside)."""
        with _STORE_LOCK:
            entities: dict[str, Any] = {}
            for record in self._records(investigation_id):
                self._apply_record_entities(entities, record)
            self._save_entities(investigation_id, entities)
            return entities

    def _rebuild_cards(self, investigation_id) -> dict[str, Any]:
        """cards.json again from the result files (it couldn't be read)."""
        with _STORE_LOCK:
            self._save_cards(investigation_id, {})
            self._update_cards(investigation_id, self._records(investigation_id))
            return self._load_cards(investigation_id)

    def _rebuild_indexes_if_needed(self) -> None:
        """Rebuild every index.json from the result files when the summary
        format changes (INDEX_VERSION), so listings never show stale summaries."""
        version_file = self.results_dir / ".index_version"
        if version_file.exists() and version_file.read_text(encoding="utf-8").strip() == str(INDEX_VERSION):
            return
        investigations = self._load_investigations()
        for inv_id in investigations:
            self._reindex(inv_id)
            self._reindex_marker(inv_id).unlink(missing_ok=True)
            self._touch(inv_id, investigations)
        version_file.write_text(str(INDEX_VERSION), encoding="utf-8")

    def _finish_missed_saves(self) -> None:
        """Results whose identifiers and cards were never written: the cases marked by
        _write_result, and once, the ones from before it left a mark (Windows refused
        to replace entities.json while it was being read)."""
        checked = self.results_dir / ".missed_saves_checked"
        look = not checked.exists()
        for inv_id in self._load_investigations():
            marker = self._reindex_marker(inv_id)
            if marker.exists() or (look and self._has_missed_results(inv_id)):
                logger.info("Adding the identifiers and cards missing from investigation %s", inv_id)
                self._reindex(inv_id)
                self._touch(inv_id)
                marker.unlink(missing_ok=True)
        if look:
            checked.touch()

    def _has_missed_results(self, investigation_id) -> bool:
        """A result with identifiers that entities.json doesn't have it under."""
        known = {src.get("result_id") for e in self._load_entities(investigation_id).values()
                 for src in e.get("sources", [])}
        folder = self._inv_dir(investigation_id) / "results"
        for path in folder.glob("*.json.gz") if folder.exists() else []:
            if path.name.removesuffix(".json.gz") in known:
                continue
            record = _read_gz(path)
            if isinstance(record, dict) and record.get("result_id") and record["result_id"] not in known:
                found: dict[str, Any] = {}
                self._apply_record_entities(found, record)
                if found:
                    return True
        return False

    def _reindex(self, inv_id) -> None:
        """index.json, entities.json (the marks on identifiers kept) and cards.json again
        from the result files."""
        with _STORE_LOCK:
            results_dir = self._inv_dir(inv_id) / "results"
            index, records = {}, []
            old_entities = self._load_entities(inv_id)
            entities = {k: {**e, "sources": []} for k, e in old_entities.items() if e.get("status") or e.get("note")}
            for path in results_dir.glob("*.json.gz") if results_dir.exists() else []:
                record = _read_gz(path)
                if isinstance(record, dict) and record.get("result_id"):
                    index[record["result_id"]] = self._index_entry(record, path.stat().st_size)
                    self._apply_record_entities(entities, record)
                    records.append(record)
            for key, entity in entities.items():
                previous = old_entities.get(key)
                if previous:
                    entity.update({k: previous[k] for k in ("status", "note", "updated_at") if previous.get(k)})
            self._save_index(inv_id, index)
            self._save_entities(inv_id, entities)
            self._save_cards(inv_id, {})
            self._update_cards(inv_id, records)

    def get_investigation_results(self, investigation_id: UUID) -> list[dict[str, Any]]:
        """Result summaries for an investigation, newest first (no result payloads)."""
        results = list(self._load_index(investigation_id).values())
        results.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return results

    def _stored_result(self, investigation_id, result_id: str) -> Optional[dict[str, Any]]:
        """The record as it is on disk: for whatever writes it back, copies or exports it
        (get_result analyses some again, which must never be saved over what was found)."""
        try:
            return _read_gz(self._result_file(investigation_id, result_id))
        except (ValueError, TypeError):
            return None

    def get_result(self, investigation_id: UUID, result_id: str) -> Optional[dict[str, Any]]:
        """Full record for one result, including its children, to show it."""
        record = self._stored_result(investigation_id, result_id)
        for part in (record, *record.get("children", [])) if record else ():
            _reanalyze_whois(part)
        return record

    def get_full_results(self, investigation_id: UUID) -> list[dict[str, Any]]:
        """Every full result record as stored (used for export)."""
        records = []
        for summary in self.get_investigation_results(investigation_id):
            record = self._stored_result(investigation_id, summary["result_id"])
            if record is not None:
                records.append(record)
        return records

    def delete_result(self, investigation_id: UUID, result_id: str, **how) -> bool:
        return bool(self.delete_results(investigation_id, [result_id], **how))

    def delete_results(self, investigation_id: UUID, result_ids: list[str], keep: bool = True,
                       why: Optional[str] = None) -> list[str]:
        """Delete several results, with their originals and files: into the trash (trash.py),
        or for good without ``keep``. Returns the ids that were deleted."""
        with _STORE_LOCK:
            index = self._load_index(investigation_id)
            deleted = list(dict.fromkeys(r for r in result_ids if r in index))
            if deleted:
                self._remove_from_store(investigation_id, index, deleted, {
                    "action": "deleted" if keep else "purged", "why": why}, keep=keep)
            return deleted

    def _remove_from_store(self, investigation_id, index: dict[str, Any], result_ids: list[str],
                           event: dict[str, Any], keep: bool = False) -> None:
        """Take results out of an investigation, writing its index, entities and log once.
        ``keep``: copied to the trash before anything is removed."""
        folder = self._inv_dir(investigation_id)
        logged = self._files_by_result(investigation_id)
        entries = {result_id: index[result_id] for result_id in result_ids}
        files = {result_id: self._result_files(investigation_id, index[result_id]) for result_id in result_ids}
        if keep:
            for result_id in result_ids:
                self._result_to_trash(investigation_id, entries[result_id], logged.get(result_id, {}))
        for result_id in result_ids:
            del index[result_id]
        self._save_index(investigation_id, index)
        events = []
        for result_id in result_ids:
            self._result_file(investigation_id, result_id).unlink(missing_ok=True)
            self._delete_files(investigation_id, result_id, files[result_id])
            for path in logged.get(result_id, {}):
                if path.startswith("originals/"):
                    (folder / path).unlink(missing_ok=True)
            # the files a note's snapshot shows stay where they are
            events.append({**event, "result_id": result_id, "module": entries[result_id].get("service_name"),
                           "gone": [path for path in logged.get(result_id, {}) if not (folder / path).exists()]})
        self._log(investigation_id, *events)
        entities = self._load_entities(investigation_id)
        self._drop_entity_sources(entities, set(result_ids))
        self._save_entities(investigation_id, entities)
        self._update_cards(investigation_id, removed=result_ids)
        self._touch(investigation_id)

    def move_results(self, investigation_id: UUID, target_id: UUID, result_ids: list[str]) -> list[str]:
        """Move results (with their follow-ups) to another investigation; returns the
        ids that were moved. The copy is written first, so a crash can't lose a result.
        Snapshots stay with the notes that hold them."""
        moved, records = [], []
        with _STORE_LOCK:
            source_index = self._load_index(investigation_id)
            target_index = self._load_index(target_id)
            target_entities = self._load_entities(target_id)
            logged, arrived = self._files_by_result(investigation_id), []
            for result_id in dict.fromkeys(result_ids):
                record = self._stored_result(investigation_id, result_id)
                if record is None or result_id in target_index:
                    continue
                record["investigation_id"] = str(target_id)
                for name in self._record_files(record):
                    source = self._files_dir(investigation_id) / name
                    if source.is_file():
                        self._files_dir(target_id).mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, self._files_dir(target_id) / name)
                files = {}
                for path, digest in logged.get(result_id, {}).items():
                    source = self._inv_dir(investigation_id) / path
                    if path.startswith("originals/") and source.is_file():
                        path = f"originals/{_write_once(self._originals_dir(target_id) / source.name, read_file(source)).name}"
                    files[path] = digest        # one that is missing is missing there too: the check says so
                arrived.append({"action": "moved_in", "result_id": result_id, "module": record.get("service_name"),
                                "from": str(investigation_id), "collected": record.get("timestamp"), "files": files})
                size = _write_gz_atomic(self._result_file(target_id, result_id), record)
                target_index[result_id] = self._index_entry(record, size)
                self._apply_record_entities(target_entities, record)
                records.append(record)
                moved.append(result_id)
            if moved:
                # The copies are complete before anything is removed from the source
                self._save_index(target_id, target_index)
                self._save_entities(target_id, target_entities)
                self._update_cards(target_id, records)
                self._log(target_id, *arrived)
                self._touch(target_id)
                self._remove_from_store(investigation_id, source_index, [r for r in moved if r in source_index],
                                        {"action": "moved_out", "to": str(target_id)})
        return moved

    @staticmethod
    def _assessed(record: dict[str, Any], before: dict[str, Any]) -> list[dict[str, Any]]:
        now = record.get("triage") or {}
        if (now.get("status"), now.get("note")) == (before.get("status"), before.get("note")):
            return []
        return [{"action": "assessed", "result_id": record["result_id"], "module": record.get("service_name"),
                 "before": before.get("status") or "none", "after": now.get("status") or "none",
                 "note_changed": now.get("note") != before.get("note") or None}]

    def set_result_triage(self, investigation_id: UUID, result_id: str,
                          status: Optional[str], note: Optional[str]) -> Optional[dict[str, Any]]:
        """Mark a result confirmed / important / false positive, with a note."""
        if status not in TRIAGE_STATUSES:
            raise ValueError(f"status must be one of {sorted(s for s in TRIAGE_STATUSES if s)}")
        with _STORE_LOCK:
            record = self._stored_result(investigation_id, result_id)
            if record is None:
                return None
            triage = {"status": status, "note": (note or "").strip() or None,
                      "updated_at": datetime.now().isoformat()}
            before = record.get("triage") or {}
            record["triage"] = triage if (triage["status"] or triage["note"]) else None
            self._write_result(investigation_id, record)
            self._log(investigation_id, *self._assessed(record, before))
            return record["triage"]

    def set_results_triage(self, investigation_id: UUID, result_ids: list[str],
                           status: Optional[str]) -> dict[str, Any]:
        """Set the same assessment on several results, keeping each one's own note.
        Returns {result_id: triage} for the results that exist."""
        if status not in TRIAGE_STATUSES:
            raise ValueError(f"status must be one of {sorted(s for s in TRIAGE_STATUSES if s)}")
        updated, events = {}, []
        with _STORE_LOCK:
            index = self._load_index(investigation_id)
            for result_id in dict.fromkeys(result_ids):
                record = self._stored_result(investigation_id, result_id)
                if record is None:
                    continue
                before = record.get("triage") or {}
                note = before.get("note")
                triage = {"status": status, "note": note, "updated_at": datetime.now().isoformat()}
                record["triage"] = triage if (status or note) else None
                size = _write_gz_atomic(self._result_file(investigation_id, result_id), record)
                index[result_id] = self._index_entry(record, size)
                updated[result_id] = record["triage"]
                events += self._assessed(record, before)
            if updated:
                self._log(investigation_id, *events)
                self._save_index(investigation_id, index)
        return updated

    def previous_run(self, investigation_id: UUID, result_id: str) -> Optional[dict[str, Any]]:
        """The latest earlier result of the same lookup (module, method and query)."""
        index = self._load_index(investigation_id)
        current = index.get(result_id)
        if not current:
            return None
        earlier = [r for r in index.values()
                   if r["result_id"] != result_id and r.get("service_name") == current.get("service_name")
                   and r.get("method_name") == current.get("method_name")
                   and r.get("parameters") == current.get("parameters")
                   and r.get("timestamp", "") < current.get("timestamp", "")]
        return max(earlier, key=lambda r: r.get("timestamp", "")) if earlier else None

    def result_changes(self, investigation_id: UUID, result_id: str) -> Optional[dict[str, Any]]:
        """What a re-run found that the previous run of the same lookup didn't, and what
        is gone: identifiers, fields whose single value changed, and other values.
        None when there is no earlier run."""
        previous = self.previous_run(investigation_id, result_id)
        record = self.get_result(investigation_id, result_id)
        before = self.get_result(investigation_id, previous["result_id"]) if previous else None
        if not record or not before:
            return None
        service = record.get("service_name", "")
        new_values, old_values = _leaf_values(record.get("result")), _leaf_values(before.get("result"))
        added, removed = new_values - old_values, old_values - new_values

        by_path: dict[str, dict[str, list[str]]] = {}
        for path, value in added:
            by_path.setdefault(path, {"added": [], "removed": []})["added"].append(value)
        for path, value in removed:
            by_path.setdefault(path, {"added": [], "removed": []})["removed"].append(value)
        changed, lists = [], []
        for path in sorted(by_path):
            entry = {"path": path, "label": _path_label(path)}
            values = by_path[path]
            if len(values["added"]) == 1 and len(values["removed"]) == 1:
                changed.append({**entry, "before": values["removed"][0], "after": values["added"][0]})
            else:
                lists.append({**entry, "added": sorted(values["added"])[:CHANGES_MAX_VALUES],
                              "removed": sorted(values["removed"])[:CHANGES_MAX_VALUES],
                              "more": max(0, len(values["added"]) + len(values["removed"]) - 2 * CHANGES_MAX_VALUES)})

        def found(rec):
            return {entity.key: {"type": entity.type, "value": entity.value, "display": entity.display or entity.value}
                    for entity, _ in extract_entities(rec.get("result"), service)}
        now, then = found(record), found(before)
        return {
            "previous": {"result_id": before["result_id"], "timestamp": before.get("timestamp")},
            "identifiers_added": [now[k] for k in sorted(now.keys() - then.keys())][:200],
            "identifiers_removed": [then[k] for k in sorted(then.keys() - now.keys())][:200],
            "changed": changed[:CHANGES_MAX_PATHS],
            "lists": lists[:CHANGES_MAX_PATHS],
            "same": not (added or removed),
        }
