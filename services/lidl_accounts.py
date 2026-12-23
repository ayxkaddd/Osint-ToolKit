"""Lidl ID's read-only sign-in methods; no OTP/password/recovery submission."""
import json
from urllib.parse import urlencode

import phonenumbers
from bs4 import BeautifulSoup

from services.email_accounts import NOT_REGISTERED, REGISTERED, Answer
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient

HOST = "https://accounts.lidl.com"
CLIENT = "GermanyEcommerceClient"
PAGE = HOST + "/Account/Login?" + urlencode({"country_code": "DE", "client_id": CLIENT,
                                           "language": "en-GB", "step": "login"})
METHODS = HOST + "/api/allowed-methods"


async def lookup(e164: str, http: BrowserClient) -> Answer:
    number = phonenumbers.parse(e164, None)
    region = phonenumbers.region_code_for_number(number)
    if not region or region == "001":
        raise CheckError("Lidl needs a number with a supported country")
    # Keep significant leading zeros (for example Italian fixed-line numbers).
    national = phonenumbers.national_significant_number(number)
    return await _methods(http, email="", phone=national, region=region)


async def email_lookup(email: str, http: BrowserClient) -> Answer:
    """The same anonymous allowed-methods query with an email instead of a number."""
    return await _methods(http, email=email, phone="", region="")


async def _methods(http: BrowserClient, *, email: str, phone: str, region: str) -> Answer:
    page = await http.get(PAGE)
    if page.status_code != 200:
        raise _unexpected(page, "Lidl")
    soup = BeautifulSoup(page.text, "html.parser")
    inputs = soup.select('input[name="__RequestVerificationToken"]')
    token = inputs[0].get("value") if len(inputs) == 1 else None
    if not isinstance(token, str) or not token or any(c in token for c in "\r\n\x00"):
        raise CheckError("Lidl's sign-in page changed or requires a browser challenge")
    url = METHODS + "?" + urlencode({"email": email, "phoneNumber": phone, "phoneCountryCode": region,
        "getDetails": "true", "clientId": CLIENT, "countryCode": "DE"})
    response = await http.get(url, headers={"RequestVerificationToken": token, "Referer": PAGE,
                                           "Accept": "application/json"})
    if response.status_code != 200:
        raise _unexpected(response, "Lidl")
    try:
        data = json.loads(response.text)
        methods, email, phone = data["allowedMethods"], data["obfuscatedEmail"], data["obfuscatedPhone"]
        if (not isinstance(methods, list) or any(m not in ("Password", "Otp") for m in methods)
                or any(hint is not None and not isinstance(hint, str) for hint in (email, phone))
                or data.get("error") or data.get("errors")):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise _unexpected(response, "Lidl") from None
    if not methods:
        if email or phone or data.get("t"):
            raise _unexpected(response, "Lidl")
        return Answer(NOT_REGISTERED)
    details = {"Sign-in methods": ["Password" if m == "Password" else "One-time code"
                                    for m in dict.fromkeys(methods)]}
    if email:
        details["Email hint"] = email
    if phone:
        details["Phone hint"] = phone
    return Answer(REGISTERED, details=details)
