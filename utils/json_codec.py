"""JSON with orjson when it is installed: the case files and large answers, several
times faster, read into exactly what the json module would give.

orjson reads a few things differently, so a file with any of them is read by json:
numbers too long for 64 bits (orjson makes them floats, json keeps every digit),
NaN and Infinity, lone surrogates (orjson refuses those files, json reads them).
Without orjson everything goes through json as before."""
import json
import re
from typing import Any

from starlette.responses import JSONResponse as _StarletteJSONResponse

try:
    import orjson
except ImportError:  # optional: the json module is used instead
    orjson = None

# 19 digits in a row may be a number past 64 bits (inside a string too: then json reads
# the file, which is only slower)
_LONG_NUMBER = re.compile(rb"\d{19}")


def loads(data: bytes) -> Any:
    """Parse UTF-8 JSON. Raises json.JSONDecodeError / UnicodeDecodeError as json does."""
    if orjson is not None and not _LONG_NUMBER.search(data):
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
