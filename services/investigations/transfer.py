"""Moving a whole case between toolkits: the export (JSON or .zip) and its import.

An import becomes a new investigation (its own id, "(imported)" after the name).
Results, notes and snapshots keep their ids, so links between them ([[result:...]],
![[snapshot:...]]) and the graph's saved view still point at the right things.

An export's manifest.sha256 is checked first; what doesn't match is named, and imported only
when asked to (``force``). Its originals stay as they are, and its log is kept beside the new
one (log-imported.jsonl). An export from before there were hashes is imported and its results
sealed as they came.
"""
import hashlib
import json
import re
import shutil
import tempfile
import zipfile
import zlib
from datetime import datetime
from typing import IO, Any, Optional
from uuid import UUID

from .constants import MANUAL_FILE_MAX_UPLOAD, MANUAL_FILE_NAME, NOTE_IMAGE_MAX_UPLOAD, NOTE_IMAGE_NAME, TRIAGE_STATUSES
from .custody import ORIGINAL_NAME, files_now, read_log
from .images import process_picture
from .storage import _STORE_LOCK, _valid_id, _write_gz_atomic, _write_json_atomic, _write_once, logger

IMPORT_JSON_MAX = 1024 * 1024 * 1024       # investigation.json, unpacked
IMPORT_ORIGINAL_MAX = 256 * 1024 * 1024
IMPORT_LIST_MAX = 64 * 1024 * 1024
IMPORT_UNPACKED_MAX = 4 * 1024 * 1024 * 1024
SNAPSHOT_ID = re.compile(r"[0-9a-f]{32}")


class CaseImportError(ValueError):
    """The file isn't an export of this toolkit (the message says why)."""


class CaseImportMismatch(CaseImportError):
    """Files that aren't what the export's own list says."""

    def __init__(self, problems: list[str]):
        super().__init__(f"{len(problems)} file{'' if len(problems) == 1 else 's'} in this export changed since it was made")
        self.problems = problems


def _mismatches(archive: zipfile.ZipFile, members: dict[str, zipfile.ZipInfo]) -> list[str]:
    """What isn't as manifest.sha256 says, in words."""
    if "manifest.sha256" not in members:
        # taken out, or never there: only an export with originals had one
        return ["manifest.sha256 is missing"] if any(name.startswith("originals/") for name in members) else []
    listed = {}
    raw = _member_data(archive, members["manifest.sha256"], IMPORT_LIST_MAX) or b""
    for line in raw.decode("utf-8", errors="replace").splitlines():
        digest, _, name = line.partition("  ")
        listed[name] = digest
    problems = []
    for name, digest in listed.items():
        if name not in members:
            problems.append(f"{name} is missing")
            continue
        found = hashlib.sha256()
        with archive.open(members[name]) as f:
            while chunk := f.read(1024 * 1024):
                found.update(chunk)
        if found.hexdigest() != digest:
            problems.append(f"{name} was changed")
    problems += [f"{name} was added" for name in members if name not in listed and name != "manifest.sha256" and not name.endswith("/")]
    return problems


def _member_data(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> Optional[bytes]:
    # zipfile reads no more than the size the entry declares (and checks it)
    return archive.read(info) if info.file_size <= limit else None


class TransferMixin:
    def export_data(self, investigation_id: UUID) -> dict[str, Any]:
        """Everything about a case that isn't a file: results, notes, snapshots, the marks
        set on identifiers and the graph's saved view."""
        results = self.get_full_results(investigation_id)
        notes = self.get_investigation_notes(investigation_id)
        marked = [{k: e.get(k) for k in ("key", "type", "value", "status", "note", "updated_at")}
                  for e in self._load_entities(investigation_id).values() if e.get("status") or e.get("note")]
        return {
            "investigation": self.get_investigation_info(investigation_id),
            "exported_at": datetime.now().isoformat(),
            "results_count": len(results),
            "results": results,
            "notes_count": len(notes),
            "notes": notes,
            "note_snapshots": self.get_snapshots(investigation_id),
            "entities": marked,
            "graph_state": self.get_graph_state(investigation_id),
            "people": {k: self._people_marks(investigation_id)[k] for k in ("same", "apart")},
        }

    def import_case(self, upload: IO[bytes], force: bool = False) -> UUID:
        """Make a new investigation from an export (.zip, or the .json alone). Raises
        CaseImportMismatch, without ``force``, when its files aren't what its list says."""
        if hasattr(upload, "seekable"):
            return self._import_case(upload, force)
        # An upload is a SpooledTemporaryFile, which has no seekable() before Python 3.11,
        # and zipfile needs it: read it from a real temporary file instead
        with tempfile.TemporaryFile() as copy:
            shutil.copyfileobj(upload, copy)
            copy.seek(0)
            return self._import_case(copy, force)

    def _import_case(self, upload: IO[bytes], force: bool) -> UUID:
        start = upload.read(4)
        upload.seek(0)
        files: dict[str, bytes] = {}
        problems: list[str] = []
        if start.startswith(b"PK"):
            try:
                archive = zipfile.ZipFile(upload)
            except zipfile.BadZipFile as e:
                raise CaseImportError("The .zip file is damaged") from e
            with archive:
                members = archive.infolist()
                if sum(m.file_size for m in members) > IMPORT_UNPACKED_MAX:
                    raise CaseImportError("The archive unpacks to more than 4 GB")
                by_name = {m.filename: m for m in members}
                if "investigation.json" not in by_name:
                    raise CaseImportError("investigation.json is missing from the .zip: not an export of this toolkit")
                try:
                    problems = _mismatches(archive, by_name)
                except (zipfile.BadZipFile, zlib.error) as e:
                    raise CaseImportError("The .zip file is damaged") from e
                if problems and not force:
                    raise CaseImportMismatch(problems)
                raw = _member_data(archive, by_name["investigation.json"], IMPORT_JSON_MAX)
                if raw is None:
                    raise CaseImportError("investigation.json is too large")
                # only the files an export holds, under names the toolkit makes itself
                for name, info in by_name.items():
                    folder, _, base = name.rpartition("/")
                    if folder == "files" and MANUAL_FILE_NAME.fullmatch(base):
                        limit = MANUAL_FILE_MAX_UPLOAD
                    elif folder == "originals" and ORIGINAL_NAME.fullmatch(base) or name == "log.jsonl":
                        limit = IMPORT_ORIGINAL_MAX
                    elif folder == "notes/images" and NOTE_IMAGE_NAME.fullmatch(base):
                        limit = NOTE_IMAGE_MAX_UPLOAD
                    elif name in ("picture.webp", "graph.webp"):
                        limit = NOTE_IMAGE_MAX_UPLOAD
                    else:
                        continue
                    data = _member_data(archive, info, limit)
                    if data is not None:
                        files[name] = data
        else:
            raw = upload.read(IMPORT_JSON_MAX + 1)
            if len(raw) > IMPORT_JSON_MAX:
                raise CaseImportError("The file is too large")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise CaseImportError("Not an export of this toolkit (the JSON can't be read)") from e
        if not isinstance(data, dict) or not isinstance(data.get("investigation"), dict) \
                or not isinstance(data.get("results", []), list):
            raise CaseImportError("Not an export of this toolkit (no investigation in it)")
        return self._import_data(data, files, problems)

    def _keep_imported_custody(self, inv_id, data: dict[str, Any], files: dict[str, bytes], problems: list[str]) -> None:
        """The export's originals with the hashes its own log has for them, so one that was
        changed on the way is found by every check; then the results that came without."""
        log = files.get("log.jsonl")
        self._log(inv_id, {"action": "imported", "from": data["investigation"].get("investigation_id"),
                           "changed": problems[:50] or None, "note": None if log else "The export came without hashes"})
        if log:
            _write_once(self._inv_dir(inv_id) / "log-imported.jsonl", log)
            by_result: dict[str, dict[str, Any]] = {}
            for path, known in files_now(read_log(log)[0]).items():
                entry = known["entry"]
                folder, _, base = path.rpartition("/")
                if not (folder == "originals" and ORIGINAL_NAME.fullmatch(base) or folder == "files" and MANUAL_FILE_NAME.fullmatch(base)):
                    continue
                event = by_result.setdefault(str(entry.get("result_id")), {
                    "action": "imported", "result_id": entry.get("result_id"), "module": entry.get("module"),
                    "method": entry.get("method"), "collected": entry.get("collected") or entry.get("at"), "files": {}})
                event["files"][path] = str(known["sha256"])
            self._log(inv_id, *by_result.values())
        self._catch_up_custody(inv_id)

    def _import_data(self, data: dict[str, Any], files: dict[str, bytes], problems: list[str]) -> UUID:
        info = data["investigation"]
        picture = files.get("picture.webp")
        try:
            picture = process_picture(picture) if picture else None
        except ValueError:
            picture = None
        name = str(info.get("name") or "Investigation")[:200]
        inv_id = self.create_investigation(f"{name} (imported)", str(info.get("description") or ""), picture)
        if info.get("status") in ("active", "completed", "archived"):
            self.update_investigation(inv_id, status=info["status"])

        with _STORE_LOCK:
            for record in data.get("results") or []:
                if isinstance(record, dict) and _valid_id(str(record.get("result_id") or "")) \
                        and record.get("service_name") and record.get("timestamp"):
                    record["investigation_id"] = str(inv_id)
                    record.setdefault("children", [])
                    _write_gz_atomic(self._result_file(inv_id, record["result_id"]), record)

            for note in data.get("notes") or []:
                try:
                    note_id = UUID(str(note.get("note_id")))
                except (ValueError, TypeError, AttributeError):
                    continue
                _write_json_atomic(self._note_file(inv_id, note_id), {**note, "investigation_id": str(inv_id)})

            snapshots_dir = self._snapshots_dir(inv_id)
            snapshot_index = {}
            for snapshot in data.get("note_snapshots") or []:
                snapshot_id = str(snapshot.get("snapshot_id") or "") if isinstance(snapshot, dict) else ""
                if SNAPSHOT_ID.fullmatch(snapshot_id):
                    _write_gz_atomic(snapshots_dir / f"{snapshot_id}.json.gz", snapshot)
                    snapshot_index[snapshot_id] = snapshot.get("result_id")
            if snapshot_index:
                _write_json_atomic(snapshots_dir / "index.json", snapshot_index)

            for name, content in files.items():
                folder, _, base = name.rpartition("/")
                target = {"files": self._files_dir(inv_id), "originals": self._originals_dir(inv_id), "notes/images": self._note_images_dir(inv_id)}.get(folder)
                if target is not None:
                    target.mkdir(parents=True, exist_ok=True)
                    (target / base).write_bytes(content)
            if files.get("graph.webp"):
                self._graph_image_file(inv_id).write_bytes(files["graph.webp"])

            self._keep_imported_custody(inv_id, data, files, problems)

            # index, identifiers and cards from the results, then the marks set on identifiers
            self._rebuild_index(inv_id)
            entities = self._rebuild_entities(inv_id)
            for mark in data.get("entities") or []:
                entity = entities.get(mark.get("key")) if isinstance(mark, dict) else None
                if entity is not None and mark.get("status") in TRIAGE_STATUSES:
                    entity.update(status=mark.get("status"), note=mark.get("note"), updated_at=mark.get("updated_at"))
            self._save_entities(inv_id, entities)
            self._rebuild_cards(inv_id)
            if isinstance(data.get("graph_state"), dict) and data["graph_state"]:
                _write_json_atomic(self._graph_file(inv_id), data["graph_state"], compact=True)
            if isinstance(data.get("people"), dict):
                _write_json_atomic(self._people_file(inv_id), {k: data["people"].get(k) for k in ("same", "apart")})
            self._touch(inv_id)
        logger.info("Imported investigation %s as %s", info.get("investigation_id"), inv_id)
        return inv_id
