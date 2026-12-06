"""JSON with orjson when it is installed: the case files and large answers, several
times faster, read into exactly what the json module would give.

orjson reads a few things differently, so a file with any of them is read by json:
numbers too long for 64 bits (orjson makes them floats, json keeps every digit),
NaN and Infinity, lone surrogates (orjson refuses those files, json reads them).
Without orjson everything goes through json as before."""
import json
from typing import Any

from starlette.responses import JSONResponse as _StarletteJSONResponse

try:
    import orjson
except ImportError:  # optional: the json module is used instead
    orjson = None

# Digits as "1", anything else as "0": finding a long run of digits is then a plain
# bytes.find (a regular expression took as long as the parsing it was meant to save)
_DIGIT_MASK = bytes(0x31 if 0x30 <= c <= 0x39 else 0x30 for c in range(256))
_LONG_RUN = b"1" * 19   # 19 digits may already be past 64 bits
_SPACE = b" \t\r\n"


def _long_number(data: bytes) -> bool:
    """Whether the document may hold an integer orjson can't keep (past 64 bits). Long
    digit runs inside strings (IDs like gaia_id:104656014370310672805) don't count; when
    that can't be told for sure, the answer is yes, and json reads the file."""
    mask = data.translate(_DIGIT_MASK)
    size = len(data)
    checks = 8   # runs that look like numbers but may be in a string: then json reads it
    quotes, counted = 0, 0   # the quotes before ``counted``, each part of the file counted once
    start = mask.find(_LONG_RUN)
    while start != -1:
        end = start + len(_LONG_RUN)
        while end < size and mask[end] == 0x31:
            end += 1
        before = start - 1
        if before >= 0 and data[before] == 0x2D:   # "-"
            before -= 1
        while before >= 0 and data[before] in _SPACE:
            before -= 1
        after = end
        while after < size and data[after] in _SPACE:
            after += 1
        # a number token sits between ":", "[" or "," and ",", "]" or "}"
        if (before < 0 or data[before] in b":[,") and (after >= size or data[after] in b",]}"):
            checks -= 1
            if not checks:
                return True
            # Inside a string if an odd number of quotes come before it. Escaped backslashes
            # go first, then each \" left is an escaped quote, not one that opens or closes.
            # A part starts and ends at a digit, so no escape is cut in two.
            part = data[counted:start].replace(b"\\\\", b"")
            quotes += part.count(b'"') - part.count(b'\\"')
            counted = start
            if quotes % 2 == 0:
                return True   # outside any string: a real number
        start = mask.find(_LONG_RUN, end)
    return False


def loads(data: bytes) -> Any:
    """Parse UTF-8 JSON. Raises json.JSONDecodeError / UnicodeDecodeError as json does."""
    if orjson is not None and not _long_number(data):
        try:
            return orjson.loads(data)
        except orjson.JSONDecodeError:
            pass   # NaN, a lone surrogate, or broken: json decides
    return json.loads(data.decode("utf-8"))


def dumps_index(data: Any, compact: bool = True) -> bytes:
    """For files the toolkit makes from the results itself (entities, cards, the index):
    the same data back on reading, though not the same bytes as json.dumps."""
    if orjson is not None:
        option = orjson.OPT_NON_STR_KEYS | orjson.OPT_PASSTHROUGH_DATETIME | orjson.OPT_PASSTHROUGH_DATACLASS
        if not compact:
            option |= orjson.OPT_INDENT_2
        try:
            return orjson.dumps(data, default=str, option=option)
        except TypeError:   # an integer past 64 bits, say
            pass
    if compact:
        return json.dumps(data, separators=(",", ":"), default=str).encode("utf-8")
    return json.dumps(data, indent=2, default=str).encode("utf-8")


class JSONResponse(_StarletteJSONResponse):
    """Starlette's JSONResponse, rendered by orjson when it can. What it can't (numbers
    past 64 bits, types JSON doesn't have) goes to json, which answers as before."""

    def render(self, content: Any) -> bytes:
        if orjson is not None:
            try:
                return orjson.dumps(content, option=orjson.OPT_NON_STR_KEYS | orjson.OPT_PASSTHROUGH_DATETIME
                                    | orjson.OPT_PASSTHROUGH_DATACLASS)
            except TypeError:
                pass
        return super().render(content)
