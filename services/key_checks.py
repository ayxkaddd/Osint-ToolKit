"""Whether an API key works, asked of the service itself (Settings, "Check"). Free calls only."""
import logging
from typing import Any

import httpx

from utils.errors import describe

logger = logging.getLogger(__name__)


def validate_hacker_target_api(api_key: str) -> dict[str, Any]:
    """Validate HackerTarget API key with actual request"""
    try:
        response = httpx.get(
            "https://api.hackertarget.com/findshareddns/",
            params={"q": "google.com", "apikey": api_key},
            timeout=10, follow_redirects=True
        )

        if response.status_code == 200 and "error" not in response.text.lower():
            return {
                "valid": True,
                "message": "API key is valid and working",
                "remaining_calls": response.headers.get('X-Ratelimit-Remaining', 'Unknown')
            }
        elif "error" in response.text.lower():
            return {"valid": False, "message": f"API Error: {response.text}"}
        else:
            return {"valid": False, "message": f"HTTP {response.status_code}: Invalid API key"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


def validate_osint_industries_api(api_key: str) -> dict[str, Any]:
    """Validate OSINT Industries API key"""
    try:
        headers = {"api-key": api_key}
        response = httpx.get(
            "https://api.osint.industries/misc/credits",
            headers=headers,
            timeout=10, follow_redirects=True
        )

        if response.status_code == 200:
            data = response.text
            return {
                "valid": True,
                "message": "API key is valid",
                "credits": data
            }
        elif response.status_code == 401:
            return {"valid": False, "message": "Invalid API key"}
        else:
            return {"valid": False, "message": f"HTTP {response.status_code}"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


def validate_whois_history_api(api_key: str) -> dict[str, Any]:
    """Validate WhoisXML API key. ``mode=preview`` only counts the records: free,
    where ``purchase`` would spend a credit on every check."""
    try:
        response = httpx.get(
            "https://whois-history.whoisxmlapi.com/api/v1",
            params={"apiKey": api_key, "domainName": "google.com", "mode": "preview"},
            timeout=10, follow_redirects=True
        )

        if response.status_code == 200:
            data = response.json()
            if "error" not in data and not data.get("messages"):
                return {"valid": True, "message": "API key is valid"}
            return {"valid": False, "message": str(data.get("messages") or (data.get("error") or {}).get("message") or "Unknown error")}
        else:
            return {"valid": False, "message": f"HTTP {response.status_code}"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


def validate_securitytrails_api(api_key: str) -> dict[str, Any]:
    """Validate SecurityTrails API key"""
    try:
        headers = {"APIKEY": api_key}
        response = httpx.get(
            "https://api.securitytrails.com/v1/ping",
            headers=headers,
            timeout=10, follow_redirects=True
        )

        if response.status_code == 200:
            data = response.json()
            return {
                "valid": True,
                "message": "API key is valid",
                "tier": data.get("message", "Unknown")
            }
        elif response.status_code == 401:
            return {"valid": False, "message": "Invalid API key"}
        else:
            return {"valid": False, "message": f"HTTP {response.status_code}"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


def validate_virustotal_api(api_key: str) -> dict[str, Any]:
    """Validate VirusTotal API key"""
    try:
        headers = {"x-apikey": api_key}
        response = httpx.get(
            "https://www.virustotal.com/api/v3/domains/google.com",
            headers=headers,
            timeout=10, follow_redirects=True
        )

        if response.status_code == 200:
            return {"valid": True, "message": "API key is valid"}
        elif response.status_code == 401:
            return {"valid": False, "message": "Invalid API key"}
        elif response.status_code == 403:
            return {"valid": False, "message": "API key lacks required permissions"}
        else:
            return {"valid": False, "message": f"HTTP {response.status_code}"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


def validate_seven_api(api_key: str) -> dict[str, Any]:
    """Validate a seven.io API key (HLR lookups) by reading the balance: free."""
    try:
        response = httpx.get("https://gateway.seven.io/api/balance", timeout=10, follow_redirects=True,
                             headers={"X-Api-Key": api_key, "Accept": "application/json"})
        if response.status_code in (401, 403):
            return {"valid": False, "message": "Invalid API key"}
        if response.status_code != 200:
            return {"valid": False, "message": f"HTTP {response.status_code}"}
        data = response.json()
        if isinstance(data, dict) and data.get("amount") is not None:
            return {"valid": True, "message": "API key is valid",
                    "credits": f"{data['amount']} {data.get('currency') or ''}".strip()}
        return {"valid": False, "message": "Invalid API key" if str(data) == "900" else f"seven.io answered {data}"}
    except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
        return {"valid": False, "message": f"Connection error: {describe(e)}"}


# {setting: how its key is checked}
CHECKS = {
    "HACKER_TARGET_API_KEY": validate_hacker_target_api,
    "OSINT_INDUSTRIES_API_KEY": validate_osint_industries_api,
    "WHOIS_XML_API_KEY": validate_whois_history_api,
    "SECURITYTRAILS_API_KEY": validate_securitytrails_api,
    "VIRUSTOTAL_API_KEY": validate_virustotal_api,
    "SEVEN_API_KEY": validate_seven_api,
}


def check_key(setting: str, value: str) -> dict[str, Any]:
    """{valid, message} and what the service says is left on the key (``credits``)."""
    try:
        return CHECKS[setting](value)
    except Exception as e:
        logger.warning("Checking %s failed", setting, exc_info=True)
        return {"valid": False, "message": f"Could not check the key: {describe(e)}"}
