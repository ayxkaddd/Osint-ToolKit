"""A retry's answers put into the result it retried, so a lookup stays one result.

Two kinds: the page's "Retry" asks again only what couldn't tell (``MERGERS``, by service:
the new answers join the earlier ones), and "Retry" on a failed background lookup runs all of
it again (``better_run``: the new run replaces the failed one). An error never replaces an
answer. A merger returns None when the two aren't about the same thing.
"""
from typing import Any, Optional
from collections.abc import Callable


def _same(old: dict[str, Any], new: dict[str, Any], key: str) -> bool:
    return bool(old.get(key)) and str(old.get(key)).casefold() == str(new.get(key)).casefold()


def _answers(result: dict[str, Any], found: str, checks: str, key: Callable[[dict], Any]) -> dict[Any, tuple]:
    """Every answer of a result by what was asked: {key: (status or None when found, entry)}."""
    out = {}
    for entry in result.get(found) or []:
        out[key(entry)] = (None, entry)
    for status, entries in (result.get(checks) or {}).items():
        for entry in entries or []:
            out[key(entry)] = (status, entry)
    return out


def _join(old: dict[str, Any], new: dict[str, Any], found: str, checks: str,
          key: Callable[[dict], Any]) -> dict[str, Any]:
    """``old`` with the answers of ``new``: the found ones in a list, the others by status."""
    answers = _answers(old, found, checks, key)
    for what, (status, entry) in _answers(new, found, checks, key).items():
        before = answers.get(what)
        if status == "waiting" or (status == "error" and before and before[0] not in ("error", "waiting")):
            continue   # no answer, or none this time: the earlier one stands
        answers[what] = (status, entry)
    groups: dict[str, list] = {}
    for status, entry in answers.values():
        if status is not None:
            groups.setdefault(status, []).append(entry)
    return {**old, found: [entry for status, entry in answers.values() if status is None], checks: groups}


def _merge_accounts(subject: str) -> Callable[[dict, dict], Optional[dict]]:
    def merge(old: dict[str, Any], new: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not _same(old, new, subject):
            return None
        out = _join(old, new, "accounts", "checks", lambda entry: entry.get("id"))
        out["accounts"].sort(key=lambda a: str(a.get("name") or "").lower())
        if new.get("breaches"):
            out["breaches"] = new["breaches"]
        out["stats"] = {**(old.get("stats") or {}), "registered": len(out["accounts"])}
        return out
    return merge


def _mailbox_key(entry: dict[str, Any]) -> tuple:
    # found ones have their address, the others only its domain
    return entry.get("provider"), entry.get("domain") or str(entry.get("email") or "").rpartition("@")[2]


def _merge_email_finder(old: dict[str, Any], new: dict[str, Any]) -> Optional[dict[str, Any]]:
    if not _same(old, new, "username"):
        return None
    out = _join(old, new, "mailboxes", "mailbox_checks", _mailbox_key)
    if new.get("yandex"):
        out["yandex"] = new["yandex"]
    out["stats"] = {**(old.get("stats") or {}), "found": len(out["mailboxes"]),
                    "errors": len(out["mailbox_checks"].get("error") or [])}
    return out


def _merge_username(old: dict[str, Any], new: dict[str, Any]) -> Optional[dict[str, Any]]:
    if not _same(old, new, "username"):
        return None
    out = dict(old)
    if new.get("mailboxes") or new.get("mailbox_checks"):
        out = _join(old, new, "mailboxes", "mailbox_checks", _mailbox_key)
    found = {r.get("url") or r.get("site_name"): r for r in [*(old.get("results") or []), *(new.get("results") or [])]}
    out["results"] = sorted(found.values(), key=lambda r: (r.get("category") or "", r.get("site_name") or ""))
    stats, again = dict(old.get("stats") or {}), new.get("stats") or {}
    answered = (again.get("checked") or 0) - (again.get("errors") or 0)   # sites that could tell this time
    if stats.get("errors"):
        stats["errors"] = max(0, stats["errors"] - answered)
    out["stats"] = {**stats, "found": len(found)}
    return out


MERGERS: dict[str, Callable[[dict, dict], Optional[dict]]] = {
    "email_accounts": _merge_accounts("email"),
    "phone_accounts": _merge_accounts("phone"),
    "email_finder": _merge_email_finder,
    "username": _merge_username,
}


def _failed(result: Any, partial: bool) -> bool:
    if partial or not isinstance(result, dict):
        return partial
    return bool(result.get("error")) or result.get("completed") is False \
        or (result.get("stats") or {}).get("completed") is False


def _size(result: Any) -> int:
    values = result.values() if isinstance(result, dict) else [result]
    return sum(len(v) for v in values if isinstance(v, (list, dict)))


def better_run(old: Any, old_partial: bool, new: Any, new_partial: bool) -> bool:
    """Whether a whole new run takes the failed one's place: yes, unless it failed too
    and has less than the earlier one."""
    return not _failed(new, new_partial) or _size(new) >= _size(old)
