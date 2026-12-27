"""Investigations themselves: create, list, update, delete, the current one, the .zip export."""
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from uuid import UUID, uuid4

from utils.config import owner_only
from utils.files import read_file
from utils.version import toolkit_version
from .constants import SERVICE_ALIASES, STORED_SUFFIXES
from .custody import sha256, utc_now
from .images import process_picture
from .storage import _STORE_LOCK, _read_json, _valid_id, _write_json_atomic, logger
from .trash import restorable_until


class CaseStore:
    def __init__(self, results_dir: str = "investigation_results"):
        self.results_dir = Path(results_dir)
        self.results_dir.mkdir(exist_ok=True)
        owner_only(self.results_dir, 0o700)
        self.investigations_file = self.results_dir / "investigations.json"
        self.current_file = self.results_dir / "current_investigation.json"
        if not self.investigations_file.exists():
            _write_json_atomic(self.investigations_file, {})
        self._migrate_legacy_layout()
        self._empty_old_trash()     # trash.py

    def _inv_dir(self, investigation_id) -> Path:
        return self.results_dir / str(UUID(str(investigation_id)))

    def _index_file(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / "index.json"

    def _result_file(self, investigation_id, result_id: str) -> Path:
        if not _valid_id(result_id):
            raise ValueError("Invalid result id")
        return self._inv_dir(investigation_id) / "results" / f"{result_id}.json.gz"

    def _notes_dir(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / "notes"

    def _picture_file(self, investigation_id) -> Path:
        return self._inv_dir(investigation_id) / "picture.webp"

    def _load_investigations(self) -> dict[str, Any]:
        return _read_json(self.investigations_file, {}, rebuild=self._recover_investigations)

    def _save_investigations(self, investigations: dict[str, Any]) -> None:
        # The version before this one, to recover names and descriptions from
        if self.investigations_file.exists():
            try:
                shutil.copy2(self.investigations_file, self._investigations_backup())
            except OSError:
                logger.warning("Could not keep a copy of %s", self.investigations_file, exc_info=True)
        _write_json_atomic(self.investigations_file, investigations)

    def _investigations_backup(self) -> Path:
        return self.investigations_file.with_name(self.investigations_file.name + ".bak")

    def _recover_investigations(self) -> dict[str, Any]:
        """investigations.json couldn't be read: the list again, from its previous
        version and the case folders, so no case drops out of it."""
        with _STORE_LOCK:
            previous = _read_json(self._investigations_backup(), {})
            investigations = previous if isinstance(previous, dict) else {}
            for folder in sorted(self.results_dir.iterdir()):
                try:
                    inv_id = str(UUID(folder.name))
                except ValueError:
                    continue
                if inv_id in investigations or not folder.is_dir():
                    continue
                made = datetime.fromtimestamp(folder.stat().st_mtime).isoformat()
                investigations[inv_id] = {
                    "investigation_id": inv_id, "name": f"Recovered case {inv_id[:8]}",
                    "description": "Its name was lost when investigations.json could not be read.",
                    "has_picture": (folder / "picture.webp").exists(), "picture_version": made,
                    "created_at": made, "updated_at": made, "results_count": 0, "notes_count": 0,
                    "status": "active",
                }
            for inv_id in [i for i in investigations if not self._inv_dir(i).is_dir()]:
                del investigations[inv_id]   # in the old copy, deleted since
            for inv_id in investigations:
                investigations[inv_id]["results_count"] = len(self._load_index(inv_id))
            _write_json_atomic(self.investigations_file, investigations)
            logger.error("Recovered the list of investigations: %d cases", len(investigations))
            return investigations

    def _load_index(self, investigation_id) -> dict[str, Any]:
        return _read_json(self._index_file(investigation_id), {},
                          rebuild=lambda: self._rebuild_index(investigation_id))

    def _save_index(self, investigation_id, index: dict[str, Any]) -> None:
        _write_json_atomic(self._index_file(investigation_id), index, compact=True, index=True)

    def _public_info(self, info: dict[str, Any]) -> dict[str, Any]:
        info = dict(info)
        info.pop("picture", None)
        if info.get("has_picture"):
            version = info.get("picture_version") or info.get("updated_at", "")
            info["picture_url"] = f"/api/investigations/{info['investigation_id']}/picture?v={version}"
        else:
            info["picture_url"] = None
        return info

    def _touch(self, investigation_id, investigations: Optional[dict[str, Any]] = None) -> None:
        """Refresh counts + updated_at for an investigation."""
        with _STORE_LOCK:
            investigations = investigations if investigations is not None else self._load_investigations()
            info = investigations.get(str(investigation_id))
            if not info:
                return
            info["results_count"] = len(self._load_index(investigation_id))
            notes_dir = self._notes_dir(investigation_id)
            info["notes_count"] = len(list(notes_dir.glob("*.json"))) if notes_dir.exists() else 0
            info["updated_at"] = datetime.now().isoformat()
            self._save_investigations(investigations)

    def create_investigation(
        self,
        name: str,
        description: str,
        picture: Optional[bytes] = None,
        investigation_id: Optional[UUID] = None
    ) -> UUID:
        """Create a new investigation. ``picture`` is raw image bytes (any format)."""
        if investigation_id is None:
            investigation_id = uuid4()
        picture_data = process_picture(picture) if picture else None

        with _STORE_LOCK:
            investigations = self._load_investigations()
            if str(investigation_id) in investigations:
                raise ValueError(f"Investigation with ID {investigation_id} already exists")

            now = datetime.now().isoformat()
            inv_dir = self._inv_dir(investigation_id)
            (inv_dir / "results").mkdir(parents=True, exist_ok=True)
            if picture_data:
                self._picture_file(investigation_id).write_bytes(picture_data)

            investigations[str(investigation_id)] = {
                "investigation_id": str(investigation_id),
                "name": name,
                "description": description,
                "has_picture": bool(picture_data),
                "picture_version": now if picture_data else None,
                "created_at": now,
                "updated_at": now,
                "results_count": 0,
                "notes_count": 0,
                "status": "active"
            }
            self._save_investigations(investigations)
            self._log(investigation_id, {"action": "log_started", "toolkit": toolkit_version()})

        return investigation_id

    def get_investigation_info(self, investigation_id) -> Optional[dict[str, Any]]:
        """Get investigation metadata"""
        try:
            info = self._load_investigations().get(str(UUID(str(investigation_id))))
        except (ValueError, TypeError):
            return None
        return self._public_info(info) if info else None

    def update_investigation(
        self,
        investigation_id: UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        picture: Optional[bytes] = None,
        status: Optional[str] = None,
        remove_picture: bool = False
    ) -> bool:
        """Update investigation metadata"""
        picture_data = process_picture(picture) if picture else None

        with _STORE_LOCK:
            investigations = self._load_investigations()
            investigation = investigations.get(str(investigation_id))
            if not investigation:
                return False

            if name is not None:
                investigation["name"] = name
            if description is not None:
                investigation["description"] = description
            if status is not None:
                investigation["status"] = status

            now = datetime.now().isoformat()
            if picture_data:
                self._picture_file(investigation_id).parent.mkdir(parents=True, exist_ok=True)
                self._picture_file(investigation_id).write_bytes(picture_data)
                investigation["has_picture"] = True
                investigation["picture_version"] = now
            elif remove_picture:
                self._picture_file(investigation_id).unlink(missing_ok=True)
                investigation["has_picture"] = False
                investigation["picture_version"] = None

            investigation["updated_at"] = now
            self._save_investigations(investigations)
            return True

    def get_picture_path(self, investigation_id) -> Optional[Path]:
        try:
            path = self._picture_file(investigation_id)
        except (ValueError, TypeError):
            return None
        return path if path.exists() else None

    def list_all_investigations(self) -> list[dict[str, Any]]:
        """List all created investigations, newest first"""
        investigations = [self._public_info(i) for i in self._load_investigations().values()]
        investigations.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return investigations

    # ---- deleting: into the trash, restorable for TRASH_DAYS ----

    @property
    def _trash_dir(self) -> Path:
        return self.results_dir / ".trash"

    def delete_investigation(self, investigation_id: UUID) -> bool:
        """Move an investigation, with all its results and notes, to the trash."""
        with _STORE_LOCK:
            investigations = self._load_investigations()
            info = investigations.pop(str(investigation_id), None)
            inv_dir = self._inv_dir(investigation_id)
            if info is None and not inv_dir.exists():
                return False
            now = datetime.now()
            target = self._trash_dir / f"{UUID(str(investigation_id))}-{now:%Y%m%d%H%M%S%f}"
            target.parent.mkdir(parents=True, exist_ok=True)
            if inv_dir.exists():
                self._log(investigation_id, {"action": "case_deleted"})
                shutil.move(str(inv_dir), str(target))
            target.mkdir(exist_ok=True)
            _write_json_atomic(target / "trash.json", {
                "investigation": info or {"investigation_id": str(investigation_id),
                                          "name": f"Case {str(investigation_id)[:8]}"},
                "deleted_at": now.isoformat(),
            })
            if info is not None:
                self._save_investigations(investigations)

            if self.get_current_investigation() is None:
                current = _read_json(self.current_file, {})
                if isinstance(current, dict) and current.get("investigation_id") == str(investigation_id):
                    self.clear_investigation()
            return True

    def list_trash(self) -> list[dict[str, Any]]:
        """Deleted investigations that can still be restored, newest first."""
        items = []
        for folder in self._trash_dir.iterdir() if self._trash_dir.is_dir() else []:
            meta = _read_json(folder / "trash.json", None)
            if not isinstance(meta, dict) or not isinstance(meta.get("investigation"), dict):
                continue
            info = meta["investigation"]
            deleted = meta.get("deleted_at") or ""
            items.append({"trash_id": folder.name, "investigation_id": info.get("investigation_id"),
                          "name": info.get("name"), "description": info.get("description") or "",
                          "results_count": info.get("results_count") or 0, "deleted_at": deleted,
                          "restorable_until": restorable_until(deleted)})
        return sorted(items, key=lambda i: i["deleted_at"], reverse=True)

    def restore_investigation(self, trash_id: str) -> Optional[UUID]:
        """Put a deleted investigation back; None if it isn't in the trash. Raises
        ValueError when an investigation with its id exists again."""
        if not _valid_id(trash_id):
            return None
        with _STORE_LOCK:
            folder = self._trash_dir / trash_id
            meta = _read_json(folder / "trash.json", None)
            if not isinstance(meta, dict) or not isinstance(meta.get("investigation"), dict):
                return None
            info = meta["investigation"]
            inv_id = UUID(str(info["investigation_id"]))
            investigations = self._load_investigations()
            if str(inv_id) in investigations or self._inv_dir(inv_id).exists():
                raise ValueError("An investigation with this id exists already")
            (folder / "trash.json").unlink()
            shutil.move(str(folder), str(self._inv_dir(inv_id)))
            investigations[str(inv_id)] = {**info, "updated_at": datetime.now().isoformat()}
            self._save_investigations(investigations)
            self._log(inv_id, {"action": "case_restored"})
            self._catch_up_custody(inv_id)      # deleted before originals were kept
            self._touch(inv_id)
            return inv_id

    def get_investigation_result(self, investigation_id: UUID) -> Optional[dict[str, Any]]:
        """Investigation info + result summaries"""
        investigation_info = self.get_investigation_info(investigation_id)
        if not investigation_info:
            return None
        return {
            "investigation": investigation_info,
            "results": self.get_investigation_results(investigation_id)
        }

    def list_investigations(
        self,
        service_name: Optional[str] = None,
        method_name: Optional[str] = None,
        limit: Optional[int] = None
    ) -> list[dict[str, Any]]:
        """Result summaries of the *current* investigation, optionally filtered by module."""
        investigation_id = self.get_current_investigation()
        if not investigation_id:
            return []
        names = SERVICE_ALIASES.get(service_name, {service_name}) if service_name else None

        results = []
        for summary in self.get_investigation_results(investigation_id):
            if names and summary.get("service_name") not in names:
                continue
            if method_name and summary.get("method_name") != method_name:
                continue
            results.append({**summary, "investigation_id": str(investigation_id)})
        return results[:limit] if limit else results

    def set_current_investigation(self, investigation_id: UUID) -> bool:
        """Set the current active investigation by ID. Returns False if it doesn't exist."""
        if self.get_investigation_info(investigation_id) is None:
            return False
        try:
            with _STORE_LOCK:
                _write_json_atomic(self.current_file, {"investigation_id": str(investigation_id)})
            return True
        except OSError as e:
            logger.error('Failed to set current investigation: %s', e)
            return False

    def get_current_investigation(self) -> Optional[UUID]:
        """Get the current active investigation ID (None if unset or deleted)"""
        data = _read_json(self.current_file, {})
        inv_id = data.get("investigation_id") if isinstance(data, dict) else None
        if not inv_id:
            return None
        try:
            inv_uuid = UUID(inv_id)
        except (ValueError, TypeError):
            return None
        return inv_uuid if str(inv_uuid) in self._load_investigations() else None

    def get_current_investigation_details(self) -> Optional[dict[str, Any]]:
        current_id = self.get_current_investigation()
        return self.get_investigation_info(current_id) if current_id else None

    def clear_investigation(self) -> bool:
        try:
            with _STORE_LOCK:
                _write_json_atomic(self.current_file, {"investigation_id": None})
            return True
        except OSError as e:
            logger.error('Failed to clear investigation: %s', e)
            return False

    def export_archive(self, investigation_id: UUID, export_data: dict[str, Any]) -> Path:
        """A .zip of the whole case: investigation.json, the originals and the log, the files
        added by hand, note images and the picture. manifest.sha256 lists the SHA-256 of each
        (``sha256sum -c manifest.sha256`` checks them, without the toolkit); its own hash is in
        the case's log. Written to a temporary file; the caller removes it."""
        import tempfile
        import zipfile
        inv_dir = self._inv_dir(investigation_id)
        check = self.check_case(investigation_id)
        listed: list[dict[str, Any]] = []
        tmp = tempfile.NamedTemporaryFile(prefix="investigation-", suffix=".zip", delete=False)
        tmp.close()
        with zipfile.ZipFile(tmp.name, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            def put(name: str, data: bytes) -> None:
                # images, PDFs and originals are compressed already
                kind = zipfile.ZIP_STORED if Path(name).suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
                archive.writestr(name, data, compress_type=kind)
                listed.append({"name": name, "size": len(data), "sha256": sha256(data)})

            put("investigation.json", json.dumps(export_data, indent=2, default=str, ensure_ascii=False).encode("utf-8"))
            for folder, arc_folder in ((self._originals_dir(investigation_id), "originals"), (self._files_dir(investigation_id), "files"),
                                       (self._note_images_dir(investigation_id), "notes/images")):
                for path in sorted(folder.glob("*")) if folder.is_dir() else []:
                    if path.is_file() and not path.name.endswith(".tmp"):
                        put(f"{arc_folder}/{path.name}", read_file(path))
            for name in ("log.jsonl", "picture.webp", "graph.webp"):
                if (inv_dir / name).is_file():
                    put(name, read_file(inv_dir / name))
            put("manifest.json", json.dumps({
                "investigation_id": str(investigation_id), "made_at": utc_now(), "toolkit": toolkit_version(), "check": check,
                "how_to_check": "sha256sum -c manifest.sha256", "files": list(listed),
            }, indent=2, ensure_ascii=False).encode("utf-8"))
            sums = "".join(f"{f['sha256']}  {f['name']}\n" for f in listed).encode("utf-8")
            archive.writestr("manifest.sha256", sums)
        self._log(investigation_id, {"action": "exported", "hash_list": sha256(sums)})
        return Path(tmp.name)
