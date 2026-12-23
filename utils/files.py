"""Replacing a file that something else may have open.

Linux lets a file be replaced while it is being read; Windows answers "Access is denied"
(WinError 5, or 32 when the new file is the one held). Here the toolkit's own reads and
renames take turns, and a rename that another program is in the way of (an antivirus,
the search indexer) is tried again for about two seconds.
"""
import os
import threading
import time

# Held only while a file is read or renamed, never while its data is parsed or made
_FILE_LOCK = threading.Lock()

RETRY_WAITS = (0.02, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8)
HELD_BY_ANOTHER = (5, 32)       # ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION


def replace_file(source, target) -> None:
    """os.replace() that waits for whoever has the file open on Windows."""
    for wait in (*RETRY_WAITS, None):
        try:
            with _FILE_LOCK:
                os.replace(source, target)
            return
        except PermissionError as e:
            if wait is None or getattr(e, "winerror", None) not in HELD_BY_ANOTHER:
                raise
        time.sleep(wait)


def read_file(path) -> bytes:
    """The file's bytes, read while no replace_file() is under way."""
    with _FILE_LOCK, open(path, "rb") as f:
        return f.read()
