import os
import threading
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values, load_dotenv

from utils.files import replace_file

ENV_PATH = Path(".env")

_lock = threading.Lock()
_cache: dict[str, Optional[str]] = {}
_cache_mtime: Optional[float] = None


def _load() -> dict[str, Optional[str]]:
    """Return .env contents, re-reading the file only when it changed on disk."""
    global _cache, _cache_mtime
    try:
        mtime = ENV_PATH.stat().st_mtime
    except FileNotFoundError:
        return {}
    with _lock:
        if mtime != _cache_mtime:
            _cache = dict(dotenv_values(ENV_PATH))
            _cache_mtime = mtime
        return _cache


def all_settings() -> dict[str, Optional[str]]:
    """What .env holds now: the same object until the file changes."""
    return _load()


def owner_only(path, mode: int = 0o600) -> None:
    """Keys, sessions and case data (a folder: 0o700): not for other accounts on this
    computer (no effect on Windows)."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass        # not there, or not ours to change


def load_env() -> None:
    """Export .env from the working directory to os.environ, once at startup.

    Only this file is read: load_dotenv() without a path searches upward from the
    calling module, so a copy of the app run elsewhere picked up this repo's .env.
    Code should read settings with get_setting, which also sees later changes."""
    owner_only(ENV_PATH)
    load_dotenv(ENV_PATH)


# A setting that took over from another: the old one's value counts while the new one is unset
FORMER_NAMES = {"GITHUB_TOKEN": "GITHUB_USER_TOKEN"}     # the GitHub user plugin's own, before


def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Read a setting from .env (fresh) falling back to the process environment."""
    value = _load().get(key)
    if value is None or value == "":
        value = os.getenv(key)
    if not value and key in FORMER_NAMES:
        value = get_setting(FORMER_NAMES[key])
    return value if value is not None else default


def update_env(values: dict[str, Optional[str]]) -> None:
    """Set keys in .env in place, keeping comments, ordering and unrelated keys.

    A value of None removes the key. Updated values are also exported to
    os.environ so services reading os.getenv() pick them up immediately.
    """
    for key, value in values.items():
        # A line break would end the line and start another key in .env
        if any(c in str(key) + str(value or "") for c in "\r\n\x00"):
            raise ValueError(f"{key}: settings can't contain line breaks")
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = dict(values)
    out = []
    for line in lines:
        stripped = line.strip()
        key = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else None
        if key is not None and key in remaining:
            value = remaining.pop(key)
            if value is not None:
                out.append(f"{key}={value}")
            continue
        out.append(line)
    for key, value in remaining.items():
        if value is not None:
            out.append(f"{key}={value}")

    tmp = ENV_PATH.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    owner_only(tmp)
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    replace_file(tmp, ENV_PATH)

    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
