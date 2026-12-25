"""Which plugins the user has checked: plugins/.trust.json and the hash of a plugin's files."""
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


from .constants import BUNDLED, TRUST_FILE, _lock


def _files(folder: Path) -> list[Path]:
    files = [p for p in folder.rglob("*") if p.is_file()
             and "__pycache__" not in p.parts and not any(part.startswith(".") for part in p.relative_to(folder).parts)
             and p.suffix != ".pyc"]
    return sorted(files)


def _hash(folder: Path, newlines: bool = False) -> str:
    digest = hashlib.sha256()
    for path in _files(folder):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        data = path.read_bytes()
        digest.update((data.replace(b"\r\n", b"\n") if newlines else data) + b"\0")
    return digest.hexdigest()


def shipped_hash(folder: Path) -> str:
    """The same files on every system (git on Windows checks them out with CRLF)."""
    return _hash(folder, newlines=True)


def load_trust() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(TRUST_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_trust(plugin_id: str, mode: Optional[str], sha: str = "") -> None:
    """mode "local" (your own plugin: always runs), "approved" (reviewed: runs while
    its files stay the same) or None (forget)."""
    with _lock:
        trust = load_trust()
        if mode:
            trust[plugin_id] = {"mode": mode, "sha": sha, "at": datetime.now().isoformat(timespec="seconds")}
        else:
            trust.pop(plugin_id, None)
        TRUST_FILE.parent.mkdir(parents=True, exist_ok=True)
        TRUST_FILE.write_text(json.dumps(trust, indent=2) + "\n", encoding="utf-8")


def _source(folder: Path, sha: str, trust: dict[str, dict[str, Any]]) -> str:
    plugin_id = folder.name
    entry = trust.get(plugin_id) or {}
    if entry.get("mode") == "local":
        return "local"
    if entry.get("mode") == "approved":
        return "approved" if entry.get("sha") == sha else "changed"
    return "bundled" if BUNDLED.get(plugin_id) == shipped_hash(folder) else "unreviewed"
