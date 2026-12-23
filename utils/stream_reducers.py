"""Parse captured streaming responses and reduce them to compact stored results.

The investigation decorator tees a streaming response: the client receives each
chunk immediately while a copy is collected. When the stream ends, the copy is
parsed into events here and a module-specific reducer turns the event log into
the result that gets saved (e.g. only the sites where a username was found).
"""
import json
from typing import Any, Optional
from collections.abc import Callable


def _maybe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text


def parse_sse(text: str) -> list[Any]:
    """Split a text/event-stream body into event payloads.

    Each event's ``data:`` lines are joined; JSON payloads are decoded. Named
    events (``event: x``) come back as ``{"event": x, "data": payload}``.
    """
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        data_lines, name = [], None
        for line in block.split("\n"):
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
            elif line.startswith("event:"):
                name = line[6:].strip()
        if not data_lines:
            continue
        payload = _maybe_json("\n".join(data_lines))
        events.append({"event": name, "data": payload} if name else payload)
    return events


def parse_ndjson(text: str) -> list[Any]:
    return [_maybe_json(line) for line in text.splitlines() if line.strip()]


def parse_stream(text: str, media_type: Optional[str]) -> Any:
    media_type = (media_type or "").lower()
    if "event-stream" in media_type:
        return parse_sse(text)
    if "ndjson" in media_type or "jsonl" in media_type:
        return parse_ndjson(text)
    stripped = text.strip()
    if stripped.startswith("data:"):
        return parse_sse(text)
    return _maybe_json(stripped)


# ---------------------------------------------------------------------------
# Reducers: (events) -> stored result
# ---------------------------------------------------------------------------

def _clue_outcome(clue: dict[str, Any], actions: dict[str, tuple[str, Optional[str]]]) -> dict[str, Any]:
    """A profile's clue with what the search did with it (followed, suggested, already searched)."""
    action, reason = actions.get(str(clue.get("value", "")).casefold(), (None, None))
    return {**clue, **({"action": action} if action else {}), **({"reason": reason} if reason else {})}


def _keep_mailbox(data: dict[str, Any], mailboxes: list[dict[str, Any]], checks: dict[str, Any]) -> None:
    """Found addresses keep their "email" key (they become investigation entities); the
    rest are kept by domain only, so an address that doesn't exist isn't one."""
    if data.get("status") == "found":
        mailboxes.append(data)
        return
    domain = str(data.get("email", "")).rpartition("@")[2]
    entry = {"provider": data.get("provider"), "domain": domain}
    if data.get("reason"):
        entry["reason"] = data["reason"]
    checks.setdefault(data.get("status") or "error", []).append(entry)


def reduce_email_finder(events: list[Any]) -> dict[str, Any]:
    """Email finder (services/email_finder.py): the found addresses, the other answers by
    provider and domain, and the Yandex profile."""
    out: dict[str, Any] = {"username": None, "mailboxes": [], "mailbox_checks": {}}
    stats: dict[str, Any] = {"completed": False}
    for event in events:
        if not isinstance(event, dict):
            continue
        kind, data = event.get("event_type"), event.get("data") or {}
        if kind == "started":
            out["username"] = data.get("username")
            stats["providers"] = len(data.get("providers") or [])
        elif kind == "mailbox_result":
            _keep_mailbox(data, out["mailboxes"], out["mailbox_checks"])
        elif kind == "yandex_profile":
            out["yandex"] = data
        elif kind == "completed":
            stats.update({k: data.get(k) for k in ("duration",)}, completed=True)
    stats["found"] = len(out["mailboxes"])
    stats["errors"] = len(out["mailbox_checks"].get("error") or [])
    out["stats"] = stats
    return out


def reduce_email_accounts(events: list[Any], subject: str = "email") -> dict[str, Any]:
    """Email accounts (services/email_accounts.py): the sites the address is registered on,
    with what each said; the others by answer (the ones that couldn't tell with why).
    ``subject``: what was asked (phone for Phone accounts)."""
    out: dict[str, Any] = {subject: None, "accounts": [], "checks": {}}
    waiting: dict[Any, dict[str, Any]] = {}
    stats: dict[str, Any] = {"completed": False}
    for event in events:
        if not isinstance(event, dict):
            continue
        kind, data = event.get("event_type"), event.get("data") or {}
        if kind == "started":
            out[subject] = data.get(subject)
            stats["sites"] = len(data.get("checks") or [])
            if data.get("left_out"):
                out["left_out"] = data["left_out"]
        elif kind == "site_slow":
            # for a lookup followed while it runs; each leaves the list with its answer
            waiting[data.get("id")] = {k: data[k] for k in ("id", "name", "site") if data.get(k)}
        elif kind == "site_result":
            waiting.pop(data.get("id"), None)
            if data.get("status") == "registered":
                out["accounts"].append(data)
            else:
                entry = {k: data.get(k) for k in ("id", "name", "site", "reason") if data.get(k)}
                out["checks"].setdefault(data.get("status") or "error", []).append(entry)
        elif kind == "breaches":
            out["breaches"] = data
        elif kind == "completed":
            stats.update(duration=data.get("duration"), completed=True)
    out["accounts"].sort(key=lambda a: str(a.get("name") or "").lower())
    if waiting:
        out["checks"]["waiting"] = list(waiting.values())
    stats["registered"] = len(out["accounts"])
    out["stats"] = stats
    return out


def reduce_phone_accounts(events: list[Any]) -> dict[str, Any]:
    """Phone accounts (services/phone_accounts.py): as Email accounts, for a number."""
    return reduce_email_accounts(events, subject="phone")


def reduce_username_search(events: list[Any]) -> dict[str, Any]:
    """Keep only found profiles (with extracted profile data) and the summary."""
    username = None
    total_sites = None
    completed: dict[str, Any] = {}
    found: dict[str, dict[str, Any]] = {}
    profiles: dict[str, Any] = {}
    web_mentions: list[dict[str, Any]] = []
    mailboxes: list[dict[str, Any]] = []
    mailbox_checks: dict[str, Any] = {}
    checked = errors = 0
    latest_total = None
    clues: dict[str, list[dict[str, Any]]] = {}              # account url -> its clues
    actions: dict[str, tuple[str, Optional[str]]] = {}       # clue (casefolded) -> what was done with it
    followed: dict[str, dict[str, Any]] = {}                 # username (casefolded) -> how it was reached
    per_name: dict[str, dict[str, int]] = {}                 # username (casefolded) -> found, checked

    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event_type")
        data = event.get("data") or {}
        if kind == "search_started":
            username = data.get("username", username)
            total_sites = data.get("total_sites", total_sites)
        elif kind == "site_result":
            checked += 1
            latest_total = (data.get("progress") or {}).get("total", latest_total)
            counts = per_name.setdefault(str(data.get("searched") or username or "").casefold(), {"found": 0, "checked": 0})
            counts["checked"] += 1
            counts["found"] += data.get("status") == "found"
            errors += data.get("status") not in ("found", "not_found")
            if data.get("status") == "found":
                entry = {k: v for k, v in data.items() if k not in ("progress", "error_message")}
                found[entry.get("url") or entry.get("site_name")] = entry
        elif kind == "profile_extracted":
            profiles[data.get("url")] = data.get("profile_data")
            if data.get("clues"):
                clues[data.get("url")] = data["clues"]
        elif kind == "clue_found":
            clue = data.get("clue") or {}
            value = str(clue.get("value") or "")
            actions[value.casefold()] = (data.get("action"), data.get("reason"))
            if data.get("action") == "follow" and value.casefold() not in followed:
                via = {"username": data.get("searched"), "site_name": data.get("site_name"), "url": data.get("url"),
                       "field": clue.get("field"), **({"link": clue["link"]} if clue.get("link") else {})}
                parent = followed.get(str(data.get("searched") or "").casefold())
                followed[value.casefold()] = {"username": value, "depth": (parent["depth"] if parent else 0) + 1,
                                              "via": via}
        elif kind == "duckduckgo_result":
            web_mentions.append(data)
        elif kind == "mailbox_result":
            _keep_mailbox(data, mailboxes, mailbox_checks)
        elif kind == "search_completed":
            completed = data
            username = data.get("username", username)

    for url, profile in profiles.items():
        if url in found and profile:
            found[url]["profile_data"] = profile
    for url, items in clues.items():
        if url in found:
            found[url]["clues"] = [_clue_outcome(clue, actions) for clue in items]
    for key, item in followed.items():
        item.update(per_name.get(key, {"found": 0, "checked": 0}))

    results = sorted(found.values(), key=lambda r: (r.get("category") or "", r.get("site_name") or ""))
    return {
        "username": username,
        "stats": {
            "total": latest_total or (total_sites if total_sites is not None else completed.get("total_checked")),
            "checked": completed.get("total_checked", checked),
            "found": len(results),
            "errors": completed.get("total_errors", errors),
            "duration": completed.get("search_time_seconds"),
            "completed": bool(completed),
        },
        "results": results,
        "web_mentions": web_mentions,
        **({"mailboxes": mailboxes, "mailbox_checks": mailbox_checks} if mailboxes or mailbox_checks else {}),
        **({"followed": list(followed.values())} if followed else {}),
    }


def reduce_vk_history(events: list[Any]) -> dict[str, Any]:
    """VK profile history stream -> the shape of the JSON lookup: {entries, photos, complete, notices,
    empty_periods}. ``stopped`` marks a search the client ended before the bot finished."""
    result: dict[str, Any] = {"entries": [], "photos": [], "complete": False, "notices": [], "empty_periods": []}
    finished = False
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "entry":
            result["entries"].append(event.get("entry"))
        elif kind == "photos":
            result["photos"].extend(event.get("photos") or [])
        elif kind == "notice":
            result["notices"].append(event.get("text"))
        elif kind == "nothing_for":
            result["empty_periods"].append(event.get("period"))
        elif kind == "error":
            result["error"] = event.get("detail")
            finished = True
        elif kind == "done":
            result["complete"] = bool(event.get("complete"))
            finished = True
    if not finished:
        result["stopped"] = True
    return result


def reduce_whois_analysis(events: list[Any]) -> dict[str, Any]:
    """NDJSON events from the NS WHOIS analysis -> {domains: {domain: whois}}."""
    domains: dict[str, Any] = {}
    for event in events:
        if isinstance(event, dict) and event.get("type") == "domain":
            domains[event.get("domain")] = event.get("whois") if event.get("ok") else {"error": event.get("error")}
    return {"domains": domains}


def legacy_username_result(result: Any) -> Any:
    """Convert an old raw-SSE username record into the compact format."""
    if isinstance(result, str) and "data:" in result:
        return reduce_username_search(parse_sse(result))
    if isinstance(result, list) and result and isinstance(result[0], dict) and "event_type" in result[0]:
        return reduce_username_search(result)
    return result


def reduce_fingerprints(events: list[Any]) -> dict[str, Any]:
    """NDJSON events from the NS fingerprint run -> {domains: {domain: fingerprint}, no_response: [...]}."""
    domains: dict[str, Any] = {}
    no_response: list[str] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("type") == "domain":
            domains[event.get("domain")] = event.get("fingerprint")
        elif event.get("type") == "complete":
            no_response = event.get("no_response") or []
        elif event.get("type") == "error":
            return {"error": event.get("error"), "domains": domains}
    return {"domains": domains, "no_response": no_response}


Reducer = Callable[[list[Any]], Any]


def reduce_oi_stream(events: list[Any]) -> dict[str, Any]:
    """OSINT Industries stream -> the same shape as a JSON lookup: {type, query, modules: [cards]}."""
    from services.oi_service import sort_oi_cards

    result: dict[str, Any] = {"modules": [], "modules_checked": 0, "completed": False}
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "started":
            for key in ("type", "query", "premium", "premium_modules_only"):
                result[key] = event.get(key)
        elif kind == "module":
            result["modules"].extend(event.get("cards") or [])
            result["modules_checked"] += 1
        elif kind == "error":
            result["error"] = event.get("detail")
        elif kind == "warning":   # one of several lookups failed
            result.setdefault("warnings", []).append(event.get("detail"))
        elif kind == "done":
            result["completed"] = bool(event.get("completed"))
    result["modules"] = sort_oi_cards(result["modules"])
    return result


def reduce_plugin_stream(events: list[Any]) -> dict[str, Any]:
    """Plugin run (services/plugin_loader.py events) -> {kind: plugin_result, plugin, items, data, ...}."""
    result: dict[str, Any] = {"kind": "plugin_result", "items": [], "completed": False}
    data: list[Any] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "started":
            for key in ("plugin", "name", "value", "type"):
                result[key] = event.get(key)
        elif kind == "item":
            result["items"].append(event.get("item"))
        elif kind == "data":
            data.append(event.get("data"))
        elif kind == "error":
            result["error"] = event.get("detail")
        elif kind == "warning":   # one of several lookups failed
            result.setdefault("warnings", []).append(event.get("detail"))
        elif kind == "done":
            result["completed"] = bool(event.get("completed"))
            for key in ("note", "raw", "lookups"):
                if event.get(key) is not None:
                    result[key] = event[key]
    if data:
        result["data"] = data[0] if len(data) == 1 else data
    return result
