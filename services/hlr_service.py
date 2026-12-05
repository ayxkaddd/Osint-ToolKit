"""HLR lookups through seven.io: whether a number is live on a network now, which
network that is, and whether it was ported or is roaming.

API: https://docs.seven.io/en/rest-api/endpoints/lookup#hlr - ``GET /lookup/hlr``
with up to 10 comma-separated numbers, the key in the ``X-Api-Key`` header (never
in the URL: URLs end up in logs and error texts). Each lookup costs seven.io credit.
"""
import asyncio
import re
from typing import Any, Optional

import httpx
from fastapi import HTTPException

from utils.config import get_setting
from utils.errors import describe

API_BASE = "https://gateway.seven.io/api"
KEY_SETTING = "SEVEN_API_KEY"
BATCH_SIZE = 10          # seven.io refuses more numbers in one synchronous request
MAX_NUMBERS = 50
# seven.io answers some errors with a bare code instead of an HTTP status
ERROR_CODES = {
    "500": "the seven.io balance is too low",
    "501": "the seven.io spending limit for today or this month is reached",
    "600": "seven.io could not look the number up",
    "900": "seven.io rejected the API key - check it in Settings",
    "902": "API access is turned off for this seven.io account",
    "903": "seven.io refuses requests from this server's IP address (check the account's IP allow list)",
}


def normalize_phone(raw: str) -> str:
    """'+38 (050) 123-45-67' -> '380501234567' (seven.io wants international digits)."""
    digits = re.sub(r"\D", "", raw or "")
    return digits[2:] if digits.startswith("00") else digits


def api_base() -> str:
    # SEVEN_API_BASE: only for pointing a test setup at a stand-in server
    return (get_setting("SEVEN_API_BASE") or API_BASE).rstrip("/")


def _carrier(data: Any) -> Optional[dict[str, Any]]:
    if not isinstance(data, dict) or not any(data.values()):
        return None
    return {k: data.get(k) for k in ("name", "network_code", "network_type", "country")}


def _row(item: dict[str, Any], asked: str) -> dict[str, Any]:
    """One number's answer, with the raw answer kept for the record."""
    number = str(item.get("international_format_number") or asked)
    current = _carrier(item.get("current_carrier"))
    return {
        "phone": number if number.startswith("+") else f"+{number}",
        "ok": bool(item.get("status")) and item.get("lookup_outcome") is not False,
        "message": item.get("lookup_outcome_message") or item.get("status_message"),
        "reachable": item.get("reachable"),
        "valid": item.get("valid_number"),
        "ported": item.get("ported"),
        "roaming": item.get("roaming"),
        "country": item.get("country_name"),
        "country_code": item.get("country_code"),
        "current_carrier": current,
        "original_carrier": _carrier(item.get("original_carrier")),
        "network_code": (current or {}).get("network_code"),
        "gsm_code": item.get("gsm_code"),
        "gsm_message": item.get("gsm_message"),
        "raw": item,
    }


def _code_error(body: str) -> Optional[str]:
    code = body.strip().strip('"')
    return ERROR_CODES.get(code) or (f"seven.io answered with code {code}" if code.isdigit() else None)


class HLRService:
    @property
    def api_key(self) -> Optional[str]:
        # Read per call so a key saved in Settings applies without a restart
        return get_setting(KEY_SETTING)

    async def _send(self, client: httpx.AsyncClient, path: str, params: Optional[dict]) -> httpx.Response:
        try:
            return await client.get(api_base() + path, params=params,
                                    headers={"X-Api-Key": self.api_key or "", "Accept": "application/json"})
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"seven.io: {describe(e)}") from e

    async def _get(self, client: httpx.AsyncClient, path: str, params: Optional[dict] = None) -> httpx.Response:
        response = await self._send(client, path, params)
        if response.status_code == 429:   # over 10 numbers per second: once more after a pause
            await asyncio.sleep(1)
            response = await self._send(client, path, params)
        if response.status_code in (401, 403):
            raise HTTPException(status_code=502, detail=ERROR_CODES["900"])
        if response.status_code == 501:
            raise HTTPException(status_code=502, detail=ERROR_CODES["501"])
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"seven.io answered HTTP {response.status_code}")
        return response

    async def balance(self, client: httpx.AsyncClient) -> Optional[dict[str, Any]]:
        """{"amount", "currency"}, or None if seven.io didn't say."""
        try:
            response = await self._get(client, "/balance")
            data = response.json()
        except (HTTPException, ValueError):
            return None
        if isinstance(data, dict) and data.get("amount") is not None:
            return {"amount": data["amount"], "currency": data.get("currency") or ""}
        if isinstance(data, (int, float)) and not isinstance(data, bool):   # the plain-text answer
            return {"amount": data, "currency": ""}
        return None

    async def lookup_numbers(self, phones: str) -> dict[str, Any]:
        if not self.api_key:
            raise HTTPException(status_code=400, detail="Add the seven.io API key in Settings to run HLR lookups")
        numbers = list(dict.fromkeys(n for n in (normalize_phone(p) for p in re.split(r"[,;\n]+", phones or ""))
                                     if len(n) >= 7))
        if not numbers:
            raise HTTPException(status_code=400, detail="Enter at least one phone number with its country code")
        if len(numbers) > MAX_NUMBERS:
            raise HTTPException(status_code=400, detail=f"At most {MAX_NUMBERS} numbers at a time")

        results: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10)) as client:
            for start in range(0, len(numbers), BATCH_SIZE):
                if start:
                    await asyncio.sleep(1)   # stays under the 10 numbers per second limit
                batch = numbers[start:start + BATCH_SIZE]
                response = await self._get(client, "/lookup/hlr", {"number": ",".join(batch)})
                try:
                    data = response.json()
                except ValueError:
                    data = response.text
                if not isinstance(data, (dict, list)):
                    raise HTTPException(status_code=502, detail=_code_error(str(data))
                                        or "seven.io gave an answer that could not be read")
                # one number: an object; several: a list in the order asked (an object of
                # answers keyed by number is read too, in case the API answers that way)
                if isinstance(data, dict) and "status" not in data and data \
                        and all(isinstance(v, dict) for v in data.values()):
                    data = list(data.values())
                items = data if isinstance(data, list) else [data]
                for i, item in enumerate(items):
                    if isinstance(item, dict):
                        results.append(_row(item, batch[i] if i < len(batch) else ""))
            balance = await self.balance(client)
        return {
            "provider": "seven.io",
            "results": results,
            "balance": f"{balance['amount']} {balance['currency']}".strip() if balance else None,
        }
