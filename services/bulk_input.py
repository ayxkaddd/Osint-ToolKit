"""A pasted list or a CSV file as identifiers, each recognised as the search box does."""
import csv
import io
import re
from typing import Any

from services.entities import detect, phone_suggestions, type_label

ROWS_MAX = 5000
ITEMS_MAX = 500
# Header cells: "email,phone,full name" isn't three usernames
HEADERS = re.compile(r"^(e-?mails?|mail|phones?|phone number|mobile|tel|telephone|usernames?|user|login|nick(name)?|names?|full ?name|"
                     r"first ?name|last ?name|domains?|websites?|url|links?|ip|ip address|id|note|notes|comment|date|city|country|address|"
                     r"company|status|type|value|identifier)$", re.I)
# What is one whatever is around it; a lone word is only a username where nothing else is in the row
SURE = {"email", "phone", "domain", "ip", "url", "payment_link", "share_link", "bssid", "crypto_btc", "crypto_eth",
        "telegram_username", "site_id"}


def _cells(line: str, delimiter: str) -> list[str]:
    try:
        return [c.strip() for c in next(csv.reader(io.StringIO(line), delimiter=delimiter), []) if c.strip()]
    except csv.Error:
        return [c.strip() for c in line.split(delimiter) if c.strip()]


def _delimiter(lines: list[str]) -> str:
    """The one the rows agree on; a comma inside "Lyon, France" lines of a list is no column."""
    best = max(";\t,|", key=lambda d: sum(d in line for line in lines))
    return best


def read_list(text: str, regions: list[str] = ()) -> dict[str, Any]:
    """{"items": [{type, label, value, display, also: [other types]}], "unclear": [{"text", "suggestions"}],
    "repeated": n, "left_out": n past the limit}"""
    lines = [line.strip().lstrip("\ufeff") for line in text.splitlines() if line.strip()][:ROWS_MAX]
    delimiter = _delimiter(lines) if lines else ","
    items, seen, unclear = [], set(), []
    repeated = left_out = 0

    def add(cell: str, lone: bool) -> bool:
        nonlocal repeated, left_out
        readings = [e for e in detect(cell) if e.type != "text"]
        options = phone_suggestions(cell, regions) if re.fullmatch(r"[\d\s().+-]{7,20}", cell) else []
        if options and not any(e.type == "phone" for e in readings):
            if lone or len(re.sub(r"\D", "", cell)) >= 9:
                unclear.append({"text": cell, "suggestions": options[:3]})
                return True
            return False
        first = next((e for e in readings if e.type in SURE), None) or (readings[0] if readings and lone else None)
        if first is None:
            return False
        if first.key in seen:
            repeated += 1
        elif len(items) >= ITEMS_MAX:
            left_out += 1
        else:
            seen.add(first.key)
            items.append({"type": first.type, "label": type_label(first.type), "value": first.value,
                          "display": first.display or first.value,
                          "also": [{"type": e.type, "label": type_label(e.type), "value": e.value} for e in readings if e.type != first.type]})
        return True

    for number, line in enumerate(lines):
        cells = _cells(line, delimiter)
        if number == 0 and cells and all(HEADERS.match(c) for c in cells):
            continue
        if len(cells) <= 1:
            if not add(cells[0] if cells else line, True):
                unclear.append({"text": line[:200], "suggestions": []})
            continue
        if not any([add(cell, False) for cell in cells[:50]]):
            if not add(cells[0], True):
                unclear.append({"text": line[:200], "suggestions": []})
    return {"items": items, "unclear": unclear[:200], "repeated": repeated, "left_out": left_out}
