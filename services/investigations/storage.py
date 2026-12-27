"""Reading and writing the case files: atomic JSON / gzip writes under one lock."""
import gzip
import json
import logging
import os
import shutil
import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any

from utils.files import read_file, replace_file
from utils.json_codec import dumps_index, loads


logger = logging.getLogger("services.investigation_service")

# Shared across every InvestigationService instance (routes, decorator and
# templates each construct their own) so concurrent lookups writing to the same
# JSON files cannot interleave and lose data.
_STORE_LOCK = threading.RLock()

# entities.json path -> (file version, {"raw": parsed file, "sorted": decorated list or None, "version"})
_ENTITY_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}

# cards.json path -> (file version, {"raw": parsed file, "version"})
_CARD_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}

# Identifiers found in more than one investigation, rebuilt when any entities.json changes
_SHARED_CACHE: dict[str, Any] = {"versions": None, "index": {}}

# (investigation id, noise shown) -> (versions of its files, graph model); least recently used first
_GRAPH_CACHE: OrderedDict = OrderedDict()

_MIGRATED_DIRS: set = set()


def _quarantine(path: Path) -> None:
    """Keep a copy of a file that can't be read (cut short by a power cut, say) before
    anything is written over it. One copy per broken version of the file."""
    try:
        target = path.with_name(f"{path.name}.corrupt-{path.stat().st_mtime_ns}")
        if not target.exists():
            shutil.copy2(path, target)
        logger.error("%s could not be read; it was kept as %s", path, target.name)
    except OSError:
        logger.exception("%s could not be read, nor copied aside", path)


def _read_json(path: Path, default, rebuild=None):
    """The file's data; ``default`` if there is no file. A file that can't be read is
    copied aside first, then ``rebuild()`` makes its data again from what it was made
    of (the result files, the case folders), or ``default`` stands in for it."""
    try:
        return loads(read_file(path))
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, UnicodeDecodeError):
        _quarantine(path)
        return rebuild() if rebuild is not None else default


def _fsync_dir(folder: Path) -> None:
    """Make a rename in ``folder`` survive a power cut (not possible on Windows)."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json_atomic(path: Path, data, compact: bool = False, index: bool = False) -> None:
    """``index``: a file the toolkit makes from the results (entities, cards, the index),
    written by orjson when it is installed (utils/json_codec.py)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    # One string, written at once: json.dump() to a file always takes the pure-Python
    # encoder, about 2.5 times slower on a large entities.json or cards.json
    if index:
        raw = dumps_index(data, compact)
    elif compact:
        raw = json.dumps(data, separators=(",", ":"), default=str).encode("utf-8")
    else:
        raw = json.dumps(data, indent=2, default=str).encode("utf-8")
    with open(tmp, 'wb') as f:
        f.write(raw)
        # On disk before the rename: otherwise a power cut can leave an empty file
        f.flush()
        os.fsync(f.fileno())
    replace_file(tmp, path)
    _fsync_dir(path.parent)


def _write_gz_atomic(path: Path, data) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, separators=(",", ":"), default=str, ensure_ascii=False).encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, 'wb') as out:
        with gzip.GzipFile(fileobj=out, mode='wb', compresslevel=6) as f:
            f.write(raw)
        out.flush()
        os.fsync(out.fileno())
    replace_file(tmp, path)
    _fsync_dir(path.parent)
    return path.stat().st_size


def _write_once(path: Path, data: bytes, sync: bool = True) -> Path:
    """Write a file that is never written again; returns where it is. When there is one by
    this name with something else in it, that one stays and this gets a name of its own."""
    path.parent.mkdir(parents=True, exist_ok=True)
    name, dot, ext = path.name.partition(".")
    target, n = path, 2
    while target.exists():
        if read_file(target) == data:
            return target
        target, n = path.with_name(f"{name}_{n}{dot}{ext}"), n + 1
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        if sync:
            os.fsync(f.fileno())
    replace_file(tmp, target)
    if sync:
        _fsync_dir(path.parent)
    return target


def _file_version(path: Path) -> tuple[int, int, int]:
    """What the caches of parsed files compare: a write (atomic rename) changes all three."""
    stat = path.stat()
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _read_gz(path: Path):
    try:
        return loads(gzip.decompress(read_file(path)))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None


def _new_result_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def _valid_id(value: str) -> bool:
    """Result/note ids become file names - reject anything path-like."""
    return bool(value) and all(c.isalnum() or c in "_-" for c in str(value))
