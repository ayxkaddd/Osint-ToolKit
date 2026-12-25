"""Masked phones and addresses ("+33*****6612", "j***@gmail.com"): whether two can be the same.
The server's copy of static/js/lib/hints.js; keep the two in step (tests/test_people.py runs both)."""
import re
from dataclasses import dataclass, field
from typing import Any, Optional

MIN_LENGTH, MAX_LENGTH = 8, 15      # a whole number with its country code (E.164)
SHARED_MIN = 2                      # digits two hints must have in common to be called the same number


@dataclass
class PhoneHint:
    raw: str
    length: Optional[int] = None    # digits of the whole number, when the hint tells
    prefix: str = ""                # the digits after the + when it doesn't
    cells: dict[int, str] = field(default_factory=dict)     # places from the end -> digit

    def size(self) -> int:
        return max(self.cells, default=-1) + 1

    def from_left(self, i: int) -> Optional[str]:
        if self.length:
            return self.cells.get(self.length - 1 - i)
        return self.prefix[i] if i < len(self.prefix) else None


def parse_phone_hint(text: Any) -> Optional[PhoneHint]:
    raw = str(text if text is not None else "").strip()
    chars = re.sub(r"\s*\(\+?[a-z\d]{1,3}\)$", "", raw, flags=re.I)
    chars = re.sub(r"[a-z]*[a-wyz][a-z]*", " ", chars, flags=re.I)
    chars = re.sub(r"\.{3}|…", "*", chars)
    chars = re.sub(r"[x•●∗]", "*", chars, flags=re.I)
    marks = re.sub(r"[^0-9*]", "", chars)
    if not re.search(r"[0-9]", marks):
        return None
    plus, masked = bool(re.match(r"[\s(]*\+", chars)), "*" in marks
    hint = PhoneHint(raw)
    placed = list(reversed(marks))
    tail = list(reversed(re.search(r"[0-9]*$", marks).group()))

    def keep(digits):
        hint.cells.update({i: c for i, c in enumerate(digits) if c != "*"})
    if plus and MIN_LENGTH <= len(marks) <= MAX_LENGTH:
        hint.length = len(marks)
        keep(placed)
    elif plus:
        hint.prefix = re.match(r"[0-9]*", marks).group()
        if masked:
            keep(tail)
    elif not masked or 7 <= len(marks) <= MAX_LENGTH:
        if len(marks) >= 7:
            while placed and placed[-1] == "0":
                placed.pop()
        keep(placed)
    else:
        keep(tail)
    return hint


def shared_digits(a: PhoneHint, b: PhoneHint) -> int:
    """How many digits two hints share, -1 when they can't be the same number. The first three
    don't count: a country code is shared by millions."""
    if a.length and b.length and a.length != b.length:
        return -1
    length = a.length or b.length
    if length and max(a.size(), b.size()) > length:
        return -1
    shared = 0
    for i in a.cells.keys() & b.cells.keys():
        if a.cells[i] != b.cells[i]:
            return -1
        if not length or i < length - 3:
            shared += 1
    for i in range(max(len(a.prefix), len(b.prefix))):
        left, right = a.from_left(i), b.from_left(i)
        if left is not None and right is not None and left != right:
            return -1
    return shared


def hint_fits_email(hint: Any, email: str) -> bool:
    pattern = ".*".join(re.escape(part) for part in re.split(r"[*•●…]+", str(hint).strip()))
    return re.fullmatch(pattern, str(email).strip(), re.I) is not None
