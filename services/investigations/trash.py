"""Deleted results and notes of a case: kept in <case>/.deleted/<id>-<time>/ for TRASH_DAYS,
restorable, then removed for good. item.json says what it is; beside it are the files as they
were in the case (results/, originals/, files/, notes/). Whole cases: cases.py."""
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from utils.files import read_file
from .constants import TRASH_DAYS
from .storage import _STORE_LOCK, _file_version, _read_gz, _read_json, _valid_id, _write_json_atomic, _write_once, logger
from .custody import append_log

UUID_LENGTH = 36


def restorable_until(deleted_at: str) -> Optional[str]:
    try:
        return (datetime.fromisoformat(deleted_at) + timedelta(days=TRASH_DAYS)).isoformat()
    except ValueError:
        return None


class TrashMixin:
    def _deleted_dir(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / ".deleted"

    def _put_in_trash(self, investigation_id, item: dict[str, Any], paths: list[str]) -> None:
        """Copy the files there. item.json is written last: a folder without it is a copy that
        was never finished, and what it copied is still in the case."""
        now = datetime.now()
        folder = self._deleted_dir(investigation_id) / f"{item['id']}-{now:%Y%m%d%H%M%S%f}"
        for path in paths:
            source = self._inv_dir(investigation_id) / path
            if source.is_file():
                (folder / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, folder / path)
        _write_json_atomic(folder / "item.json", {**item, "deleted_at": now.isoformat()})

    def _result_to_trash(self, investigation_id, entry: dict[str, Any], files: dict[str, str]) -> None:
        result_id = entry["result_id"]
        added = [f"files/{name}" for name in self._result_files(investigation_id, entry)]
        self._put_in_trash(investigation_id, {
            "kind": "result", "id": result_id, "module": entry.get("service_name"), "title": entry.get("target"),
            "files": files}, list(dict.fromkeys([f"results/{result_id}.json.gz", *files, *added])))

    def _note_to_trash(self, investigation_id, note: dict[str, Any]) -> None:
        note_id = str(UUID(str(note["note_id"])))
        self._put_in_trash(investigation_id, {"kind": "note", "id": note_id, "title": note.get("title")},
                           [f"notes/{note_id}.json"])

    def list_deleted(self) -> list[dict[str, Any]]:
        """Deleted results and notes of every case, newest first."""
        found = []
        for inv_id, info in self._load_investigations().items():
            folder = self._deleted_dir(inv_id)
            for path in folder.iterdir() if folder.is_dir() else []:
                item = _read_json(path / "item.json", None)
                if isinstance(item, dict) and item.get("kind") in ("result", "note"):
                    deleted = item.get("deleted_at") or ""
                    found.append({"trash_id": f"{inv_id}_{path.name}", "kind": item["kind"], "name": item.get("title") or "",
                                  "module": item.get("module"), "investigation_id": inv_id, "investigation": info.get("name"),
                                  "deleted_at": deleted, "restorable_until": restorable_until(deleted)})
        return sorted(found, key=lambda i: i["deleted_at"], reverse=True)

    def _deleted_item(self, trash_id: str) -> Optional[tuple[str, Path, dict[str, Any]]]:
        """(case, folder, item) of "<case>_<folder>"; None when it isn't there."""
        if not _valid_id(trash_id) or trash_id[UUID_LENGTH:UUID_LENGTH + 1] != "_":
            return None
        try:
            folder = self._deleted_dir(trash_id[:UUID_LENGTH]) / trash_id[UUID_LENGTH + 1:]
        except ValueError:
            return None
        item = _read_json(folder / "item.json", None)
        return (trash_id[:UUID_LENGTH], folder, item) if isinstance(item, dict) and item.get("id") else None

    def restore_deleted(self, trash_id: str) -> Optional[dict[str, Any]]:
        """Put a deleted result or note back; None if it isn't in the trash."""
        with _STORE_LOCK:
            found = self._deleted_item(trash_id)
            if found is None:
                return None
            inv_id, folder, item = found
            working = f"results/{item['id']}.json.gz" if item["kind"] == "result" else f"notes/{item['id']}.json"
            target = self._inv_dir(inv_id)
            if (target / working).exists():
                raise ValueError("It is in the investigation already")
            if not (folder / working).is_file():
                raise ValueError("Its data is no longer in the trash")
            for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.name != "item.json"):
                name = path.relative_to(folder).as_posix()
                if name != working:
                    _write_once(target / name, read_file(path))
            _write_once(target / working, read_file(folder / working))
            if item["kind"] == "result":
                record = _read_gz(target / working)
                self._add_to_indexes(inv_id, record, (target / working).stat().st_size)
                # with the hashes they had: one that changed in the trash is found by the check
                self._log(inv_id, {"action": "restored", "result_id": item["id"], "module": item.get("module"),
                                   "files": item.get("files") or {}})
            else:
                self._log(inv_id, {"action": "note_restored", "note_id": item["id"]})
            shutil.rmtree(folder)
            self._touch(inv_id)
            return {"kind": item["kind"], "id": item["id"], "investigation_id": inv_id, "name": item.get("title") or ""}

    def purge_deleted(self, trash_id: str, why: str = "asked for") -> bool:
        """Remove a deleted result or note for good. The log keeps that it was, not what it was."""
        with _STORE_LOCK:
            found = self._deleted_item(trash_id)
            if found is None:
                return False
            inv_id, folder, item = found
            shutil.rmtree(folder)
            key = "result_id" if item["kind"] == "result" else "note_id"
            self._log(inv_id, {"action": "purged" if item["kind"] == "result" else "note_purged", key: item["id"],
                               "module": item.get("module"), "why": why})
            return True

    def purge_case(self, trash_id: str, why: str = "asked for") -> bool:
        """Remove a deleted case for good: one line in deleted.jsonl says there was one."""
        if not _valid_id(trash_id):
            return False
        with _STORE_LOCK:
            folder = self._trash_dir / trash_id
            meta = _read_json(folder / "trash.json", None)
            if not isinstance(meta, dict) or not isinstance(meta.get("investigation"), dict):
                return False
            info = meta["investigation"]
            log = folder / "log.jsonl"
            append_log(self.results_dir / "deleted.jsonl", [{
                "action": "case_purged", "investigation_id": info.get("investigation_id"), "created_at": info.get("created_at"),
                "deleted_at": meta.get("deleted_at"), "results": info.get("results_count") or 0, "why": why,
                "log_size": _file_version(log)[1] if log.is_file() else None}])
            shutil.rmtree(folder, ignore_errors=True)
            return True

    def _empty_old_trash(self) -> None:
        """Remove what was deleted more than TRASH_DAYS ago."""
        now = datetime.now()
        for item in [*self.list_trash(), *self.list_deleted()]:
            if not item["restorable_until"] or datetime.fromisoformat(item["restorable_until"]) >= now:
                continue
            purge = self.purge_deleted if "kind" in item else self.purge_case
            purge(item["trash_id"], why=f"deleted {TRASH_DAYS} days before")
        for inv_id in self._load_investigations():      # copies never finished: the case still has it
            folder = self._deleted_dir(inv_id)
            for path in folder.iterdir() if folder.is_dir() else []:
                if not (path / "item.json").exists() and path.stat().st_mtime < (now - timedelta(days=TRASH_DAYS)).timestamp():
                    logger.info("Removing %s, an unfinished copy", path)
                    shutil.rmtree(path, ignore_errors=True)
