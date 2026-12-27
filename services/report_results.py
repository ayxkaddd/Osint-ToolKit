"""What each result found, as the case report prints it.

A result's records are its cards (cards.json, services/investigations/cards.py): one row each with
its facts and the identifiers in it, under the follow-up and the section it came from. An answer
without cards (a WHOIS history) is printed field by field. Pictures from other sites are left out:
opening a report must not ask them for anything. What is left out for length is counted.
"""
import re
from typing import Any, Callable, Optional

from services.entities import type_label
from services.investigations.constants import MANUAL_SERVICE

RECORDS_MAX = 200           # of one result; its original has all of them
IDENTIFIERS_MAX = 30        # on one record
MEMBERS_MAX = 300           # listed by a section (subdomains)
FIELDS_MAX = 80
VALUE_MAX = 300
FLAG_NAMES = {"password": "password", "hash": "password hash", "address": "address", "dob": "birth date", "phone": "phone",
              "card": "bank card", "id": "ID number", "tor": "Tor", "admin": "admin"}     # as FLAG_NAMES in graph/style.js
# the toolkit's and the services' own bookkeeping, and lists of sites without an account
NOT_FINDINGS = {"checks", "mailbox_checks", "stats", "raw", "search_id", "lookups", "balance",
                "currentPage", "pageSize", "totalPages", "isLastPage", "tech", "return_code"}


def _identifiers(keys: list[str], display: dict[str, str], said: str, limit: int) -> tuple[list[dict[str, Any]], int]:
    """[{"type", "values"}] of those the text doesn't say already, and how many are left out."""
    by_type: dict[str, list[str]] = {}
    kept, left = 0, 0
    for key in dict.fromkeys(keys):
        kind, _, value = key.partition(":")
        value = display.get(key) or value
        if not value or value.casefold() in said:
            continue
        if kept >= limit:
            left += 1
            continue
        kept += 1
        by_type.setdefault(type_label(kind), []).append(value)
    return [{"type": kind, "values": values} for kind, values in by_type.items()], left


def _row(card: dict[str, Any], display: dict[str, str]) -> dict[str, Any]:
    url = str(card.get("url") or "")
    row = {
        "title": card.get("title") or "", "subtitle": card.get("subtitle") or "", "date": card.get("date") or "",
        "url": url if re.match(r"https?://", url, re.I) else "", "facts": card.get("facts") or [],
        "flags": [FLAG_NAMES.get(f, f) for f in card.get("flags") or []],
    }
    under = card.get("under")
    row["via"] = (display.get(under) or under.partition(":")[2]) if under else ""
    said = " ".join([row["title"], row["subtitle"], url, *(str(value) for _, value in row["facts"])]).casefold()
    row["identifiers"], row["more"] = _identifiers(card.get("exposed") or [], display, said, IDENTIFIERS_MAX)
    return row


def fields_of(result: Any) -> tuple[list[tuple[str, str]], int]:
    """An answer without cards, as (where it is, value), and how many values are left out."""
    fields: list[tuple[str, str]] = []
    left = 0
    if isinstance(result, dict) and result.get("kind") == "plugin_result":     # its records are cards: this one found none
        result = {k: result.get(k) for k in ("note", "error")}

    def visit(value: Any, path: tuple[str, ...]) -> None:
        nonlocal left
        if isinstance(value, dict):
            for key, inner in value.items():
                if path or key not in NOT_FINDINGS:
                    visit(inner, (*path, str(key).replace("_", " ")))
        elif isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
            for index, inner in enumerate(value, 1):
                visit(inner, (*path[:-1], f"{path[-1] if path else 'record'} {index}"))
        else:
            text = ", ".join(str(v) for v in value) if isinstance(value, list) else "" if value is None else str(value).strip()
            if not text:
                return
            if len(fields) >= FIELDS_MAX:
                left += 1
                return
            fields.append((" · ".join(path), text if len(text) <= VALUE_MAX else text[:VALUE_MAX - 1] + "…"))
    visit(result, ())
    return fields, left


def found(summary: dict[str, Any], cards: list[dict[str, Any]], display: dict[str, str],
          stored: Callable[[], Optional[dict[str, Any]]], manual_apart: bool = False) -> dict[str, Any]:
    """``{"groups": [{"title", "rows", "identifiers", "more", "reasons", "fields", "fields_left_out"}], "left_out"}``.
    ``stored`` reads the saved record, only when a lookup in it has no cards. ``manual_apart``: what was
    added by hand has its own section."""
    follow_ups = {c.get("child_id"): c for c in summary.get("children") or []}
    parts: dict[Optional[str], list[dict[str, Any]]] = {None: [], **{child_id: [] for child_id in follow_ups}}
    with_cards = {card.get("child_id") for card in cards}
    record: dict[str, Any] = {}
    if any(child_id not in with_cards for child_id in parts):
        record = stored() or {}
    answers = {None: record, **{c.get("child_id"): c for c in record.get("children") or []}}
    for card in cards:
        if not (manual_apart and card.get("service") == MANUAL_SERVICE and card.get("kind") == "document"):
            parts.setdefault(card.get("child_id"), []).append(card)
    groups, left_out, shown = [], 0, 0
    for child_id, part in parts.items():
        sections = [c for c in part if c.get("kind") == "section"]
        records = [c for c in part if c.get("kind") != "section"]
        child = follow_ups.get(child_id)
        if child_id not in with_cards and (child or summary).get("service_name") == MANUAL_SERVICE and manual_apart:
            continue
        name = " · ".join(filter(None, [str(child.get("method_name") or "").replace("_", " "), child.get("target")])) if child else ""
        section_of = {key: i for i, s in enumerate(sections) for key in s.get("cards") or []}
        for index in (None, *range(len(sections))):
            mine = [c for c in records if section_of.get(c.get("key")) == index]
            section = sections[index] if index is not None else {}
            room = max(0, RECORDS_MAX - shown)
            rows = [_row(c, display) for c in mine[:room]]
            shown += len(rows)
            left_out += len(mine) - len(rows)
            on_records = {key for c in mine for key in (*(c.get("exposed") or []), *(c.get("own") or []))}
            said = " ".join(str(c.get("title")) for c in mine).casefold()
            identifiers, more = _identifiers([k for k in section.get("members") or [] if k not in on_records], display, said, MEMBERS_MAX)
            if rows or identifiers:
                title = " · ".join(filter(None, [f"Follow-up: {name}" if name else "", section.get("label")]))
                groups.append({"title": title, "rows": rows, "identifiers": identifiers, "more": more, "fields": [], "fields_left_out": 0,
                               "reasons": [r for r in section.get("reasons") or [] if isinstance(r, (list, tuple)) and len(r) == 2]})
        if child_id not in with_cards:
            fields, fields_left_out = fields_of((answers.get(child_id) or {}).get("result"))
            asked = str((child or summary).get("target") or "").casefold()
            if any(value.casefold() != asked for _, value in fields):       # else it only repeats what was looked up
                groups.append({"title": f"Follow-up: {name}" if name else "", "rows": [], "identifiers": [], "more": 0, "reasons": [],
                               "fields": fields, "fields_left_out": fields_left_out})
    return {"groups": groups, "left_out": left_out}
