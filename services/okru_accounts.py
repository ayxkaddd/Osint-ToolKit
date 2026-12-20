"""OK.ru account search, stopping at the profile/recovery-options page.

Request discovery: morvein/watson. Recovery-container/profile selectors: soxoj,
MIT; see licenses/account-lookups.txt. No delivery form is submitted.
"""
import json
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from services.email_accounts import NOT_REGISTERED, REGISTERED, Answer
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient

HOME = "https://ok.ru/"
SEARCH = "https://ok.ru/web-api/v2/login/getRecoveryUrl"


def _destination(payload: dict) -> tuple[str, str]:
    try:
        if payload.get("success") is not True or not isinstance(payload.get("result"), str):
            raise ValueError
        target = payload["result"]
        if any(c in target for c in "\r\n\x00\\"):
            raise ValueError
        target = urljoin(HOME, target)
        parts = urlsplit(target)
        query = parse_qs(parts.query, keep_blank_values=True)
        commands = query.get("st.cmd", [])
        if (parts.scheme != "https" or parts.netloc not in ("ok.ru", "www.ok.ru")
                or parts.path != "/dk" or parts.fragment or len(commands) != 1
                or commands[0] not in ("anonymRecoveryStart", "anonymRecoveryAfterFailedLogin")
                or set(query) - {"st.cmd", "st._aid", "st.lit"}):
            raise ValueError
        return target, commands[0]
    except (ValueError, AttributeError, TypeError):
        raise CheckError("OK.ru returned an unexpected account-search destination") from None


async def lookup(identifier: str, http: BrowserClient) -> Answer:
    headers = {"Accept-Language": "en-US,en;q=0.9"}
    page = await http.get(HOME, headers=headers)
    if page.status_code != 200:
        raise _unexpected(page, "OK.ru")
    response = await http.request("POST", SEARCH, content=json.dumps({"id": 1, "parameters": {
        "login": identifier, "loginIntentToken": None, "location": "home.login_form"}}), headers={
        **headers, "Content-Type": "text/plain;charset=UTF-8", "Origin": HOME.rstrip("/"),
        "Referer": HOME, "Ok-Screen": "anonymMain"})
    if response.status_code != 200:
        raise _unexpected(response, "OK.ru")
    try:
        target, command = _destination(json.loads(response.text))
    except ValueError:
        raise _unexpected(response, "OK.ru") from None
    response = await http.get(target, headers=headers)
    if response.status_code != 200:
        raise _unexpected(response, "OK.ru")
    soup = BeautifulSoup(response.text, "html.parser")
    found = soup.select('[data-l="registrationContainer,offer_contact_rest"]')
    start = soup.select('[data-l="registrationContainer,home_rest"]')
    # The start page is also shown when cookies/context were lost. Its paired
    # search command is necessary before interpreting it as an absent account.
    if len(start) == 1 and not found and command == "anonymRecoveryStart":
        return Answer(NOT_REGISTERED)
    if len(found) != 1 or start or command != "anonymRecoveryAfterFailedLogin":
        raise _unexpected(response, "OK.ru")
    profile = found[0]
    details = {}
    fields = {"Name": ".ext-registration_username_header",
              "Email hint": '[data-l="t,email"] .ext-registration_stub_small_header',
              "Phone hint": '[data-l="t,phone"] .ext-registration_stub_small_header'}
    for key, selector in fields.items():
        tag = profile.select_one(selector)
        if tag and (value := tag.get_text(" ", strip=True)):
            details[key] = value
    for tag in profile.select(".ext-registration_tx.taCenter .lstp-t"):
        value = tag.get_text(" ", strip=True)
        if re.fullmatch(r"\d{1,3} years?", value):
            details["Age"] = int(value.split()[0])
        elif match := re.fullmatch(r"The profile has been created on (.+)", value):
            details["Joined"] = match[1]
    return Answer(REGISTERED, details=details)
