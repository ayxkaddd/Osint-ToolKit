"""Which toolkit saved a result, and whether this computer's clock could be trusted then:
kept with each original (services/investigations/custody.py)."""
import ctypes
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional

VERSION = "1.0.0"
REPO = Path(__file__).resolve().parent.parent
TIME_ERROR = 5      # adjtimex(2): the clock is not synchronized


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _commit(repo: Path) -> Optional[str]:
    """The checked-out commit, from git's own files (git may not be installed)."""
    git = repo / ".git"
    if git.is_file():       # a worktree: "gitdir: <folder>"
        git = Path(_read(git).removeprefix("gitdir:").strip())
    shared = git / _read(git / "commondir") if (git / "commondir").is_file() else git
    head = _read(git / "HEAD")
    if not head.startswith("ref:"):
        return head[:12] or None
    ref = head.removeprefix("ref:").strip()
    found = _read(git / ref) or _read(shared / ref)
    if not found:
        lines = _read(shared / "packed-refs").splitlines()
        found = next((line.split(" ")[0] for line in lines if line.endswith(f" {ref}")), "")
    return found[:12] or None


@lru_cache(maxsize=1)
def toolkit_version() -> str:
    commit = _commit(REPO)
    return f"{VERSION} ({commit})" if commit else VERSION


def clock_synchronized() -> Optional[bool]:
    """Whether the system keeps its clock right over the network; None when it can't be told."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        # asked with nothing to set (modes = 0): it only reads. The buffer is larger than struct timex
        state = ctypes.CDLL(None, use_errno=True).adjtimex(ctypes.create_string_buffer(512))
    except (OSError, AttributeError):
        return None
    return None if state < 0 else state != TIME_ERROR
