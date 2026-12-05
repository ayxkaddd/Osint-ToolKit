"""HLR lookups through seven.io (mocked: every real lookup costs credit)."""
import asyncio
import json

import httpx
import pytest
from fastapi import HTTPException

from services import hlr_service
from services.investigations.cards import read_hlr


def _answer(number, carrier="Vodafone", original="Telekom", reachable="reachable"):
    return {
        "status": True, "status_message": "success", "lookup_outcome": True, "lookup_outcome_message": "success",
        "international_format_number": number, "international_formatted": f"+{number}",
        "country_code": "DE", "country_name": "Germany", "country_prefix": "49",
        "current_carrier": {"network_code": "26202", "name": carrier, "country": "DE", "network_type": "mobile"},
        "original_carrier": {"network_code": "26201", "name": original, "country": "DE", "network_type": "mobile"},
        "valid_number": "valid", "reachable": reachable, "ported": "ported", "roaming": "not_roaming",
        "gsm_code": None, "gsm_message": None,
    }


@pytest.fixture
def seven(monkeypatch):
    """A stand-in seven.io; ``state["handler"]`` answers /lookup/hlr."""
    state = {"requests": [], "handler": None}

    def answer(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if request.url.path.endswith("/balance"):
            return httpx.Response(200, json={"amount": 12.35, "currency": "EUR"})
        return state["handler"](request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(hlr_service.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(answer), **kw))
    keys = {"SEVEN_API_KEY": "SEVEN-SECRET"}
    monkeypatch.setattr(hlr_service, "get_setting", lambda key, default=None: keys.get(key, default))
    real_sleep = asyncio.sleep
    monkeypatch.setattr(hlr_service.asyncio, "sleep", lambda seconds: real_sleep(0))
    state["keys"] = keys
    return state


def _run(phones):
    return asyncio.run(hlr_service.HLRService().lookup_numbers(phones))


def test_one_number(seven):
    seven["handler"] = lambda r: httpx.Response(200, json=_answer(r.url.params["number"]))
    result = _run("+49 176 1234-5678")
    assert result["provider"] == "seven.io" and result["balance"] == "12.35 EUR"
    [row] = result["results"]
    assert row["phone"] == "+4917612345678" and row["ok"] and row["reachable"] == "reachable"
    assert row["current_carrier"]["name"] == "Vodafone" and row["network_code"] == "26202"
    lookup = seven["requests"][0]
    assert lookup.headers["x-api-key"] == "SEVEN-SECRET"
    assert all("SEVEN-SECRET" not in str(r.url) for r in seven["requests"])   # never in a URL


def test_many_numbers_go_in_batches_of_ten(seven):
    seven["handler"] = lambda r: httpx.Response(
        200, json=[_answer(n) for n in r.url.params["number"].split(",")])
    phones = ",".join(f"+4917600000{i:03d}" for i in range(23)) + ",+49 176 00000000"   # one repeated
    result = _run(phones)
    lookups = [r for r in seven["requests"] if r.url.path.endswith("/lookup/hlr")]
    assert [len(r.url.params["number"].split(",")) for r in lookups] == [10, 10, 3]
    assert len(result["results"]) == 23


def test_answers_keyed_by_number_are_read_too(seven):
    seven["handler"] = lambda r: httpx.Response(
        200, json={n: _answer(n) for n in r.url.params["number"].split(",")})
    assert len(_run("+4917611111111, +4917622222222")["results"]) == 2


@pytest.mark.parametrize("status,body,says", [
    (401, {}, "rejected the API key"),
    (200, 900, "rejected the API key"),
    (501, {}, "spending limit"),
    (200, "500", "balance is too low"),
])
def test_errors_say_what_went_wrong(seven, status, body, says):
    seven["handler"] = lambda r: httpx.Response(status, content=json.dumps(body))
    with pytest.raises(HTTPException) as raised:
        _run("+4917612345678")
    assert says in raised.value.detail and raised.value.status_code == 502


def test_rate_limit_is_retried_once(seven):
    calls = []

    def handler(r):
        calls.append(r)
        return httpx.Response(429) if len(calls) == 1 else httpx.Response(200, json=_answer("4917612345678"))

    seven["handler"] = handler
    assert _run("+4917612345678")["results"][0]["ok"]
    assert len(calls) == 2


def test_without_a_key_nothing_is_sent(seven):
    seven["keys"].clear()
    with pytest.raises(HTTPException) as raised:
        _run("+4917612345678")
    assert raised.value.status_code == 400 and "seven.io API key" in raised.value.detail
    assert not seven["requests"]


def test_network_card_from_a_seven_lookup():
    row = hlr_service._row(_answer("4917612345678"), "4917612345678")
    [card] = read_hlr({"provider": "seven.io", "results": [row]}, "hlr_lookup", [])
    assert card["title"] == "Vodafone" and card["under"] == ("phone", "+4917612345678")
    facts = {label: value for label, value in card["facts"]}
    assert facts["Reachable"] == "reachable" and facts["Original network"] == "Telekom"


def test_lookups_saved_before_seven_still_make_cards():
    old = {"balance": "10", "results": [{"phone": "380501234567", "status": "OK", "operator": "Kyivstar",
                                          "region": "Ukraine", "mcc": "255", "mnc": "03", "imsi": None}]}
    [card] = read_hlr(old, "hlr_lookup", [])
    assert card["title"] == "Kyivstar" and card["under"] == ("phone", "+380501234567")
