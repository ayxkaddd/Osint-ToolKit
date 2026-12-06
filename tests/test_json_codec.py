"""utils/json_codec.py: orjson when installed, read into exactly what json gives."""
import json

import pytest

from utils import json_codec

TRICKY = [
    b'{"big": 123456789012345678901234567890, "neg": -98765432109876543210}',   # past 64 bits
    b'{"x": NaN, "y": Infinity, "z": -Infinity}',
    b'{"lone": "\\ud800"}',
    b'{"a": 1, "a": 2, "f": 0.1, "e": "\\u00e9\\ud83d\\ude00", "n": null, "l": [true, false]}',
    '{"text": "кириллица ✓"}'.encode("utf-8"),
    b'{"max": 18446744073709551615, "min": -9223372036854775808}',
    # long digits in strings (IDs), next to quotes and backslashes that are escaped
    b'{"key": "gaia_id:104656014370310672805", "list": "1, 123456789012345678901, 2"}',
    b'{"q": "say \\"hi\\"", "p": "C:\\\\dir\\\\", "ids": "3, 123456789012345678902, 4", "n": [1, 123456789012345678903]}',
    b'{"p": "a\\\\\\"b", "n": -123456789012345678904}',
]


@pytest.fixture(params=["orjson", "json"])
def codec(request, monkeypatch):
    if request.param == "orjson":
        pytest.importorskip("orjson")
    else:
        monkeypatch.setattr(json_codec, "orjson", None)
    return json_codec


@pytest.mark.parametrize("data", TRICKY)
def test_reads_what_json_reads(codec, data):
    got, want = codec.loads(data), json.loads(data.decode("utf-8"))
    assert json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)
    assert [type(v) for v in got.values()] == [type(v) for v in want.values()]


@pytest.mark.parametrize("data", [b'{"cut": ', b"\xef\xbb\xbf{}", b'{"bad": "\xff"}'])
def test_broken_files_fail_as_with_json(codec, data):
    # a cut file, a BOM, bytes that aren't UTF-8: the callers copy such a file aside
    with pytest.raises((json.JSONDecodeError, UnicodeDecodeError)):
        codec.loads(data)


def test_index_files_come_back_the_same(codec):
    data = {"k": {"sources": [{"result_id": "1", "n": 3}], "value": "é", "big": 2 ** 70}, "1": None}
    for compact in (True, False):
        assert codec.loads(codec.dumps_index(data, compact)) == data
    assert codec.loads(codec.dumps_index({1: "int key"})) == {"1": "int key"}


def test_answers_render_like_starlettes(codec):
    from starlette.responses import JSONResponse as Plain
    content = {"a": [1, 2.5, None, "é"], "b": {"c": True}, "big": 2 ** 70}
    assert json.loads(codec.JSONResponse(content).body) == json.loads(Plain(content).body)


@pytest.mark.parametrize("data, long_number", [
    (b'{"id": "gaia_id:104656014370310672805"}', False),
    (b'{"ids": "1, 104656014370310672805, 2"}', False),
    (b'{"q": "\\"", "ids": "1, 104656014370310672805, 2"}', False),
    (b'{"n": 104656014370310672805}', True),
    (b'[1, -104656014370310672805]', True),
    (b'{"p": "C:\\\\", "n": [104656014370310672805]}', True),
    (b'{"p": "a\\\\\\"b", "n": 104656014370310672805}', True),
])
def test_long_numbers_are_told_from_ids_in_strings(data, long_number):
    assert json_codec._long_number(data) is long_number
