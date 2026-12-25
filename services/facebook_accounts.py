"""Facebook's anonymous account-search query, before any recovery action.

The request format also appears in morvein/watson's Facebook adapter (Kaif, MIT;
see licenses/account-lookups.txt). Only the search is used here; returned recovery
URLs and delivery forms are never followed.
"""
import json
import re
import uuid
from urllib.parse import parse_qs, urlsplit

from services.email_accounts import NOT_REGISTERED, REGISTERED, Answer
from services.mailbox_service import CheckError, _unexpected
from utils.browser_client import BrowserClient

PAGE = "https://www.facebook.com/login/identify/"
SEARCH = "https://www.facebook.com/api/graphql/"
QUERY = "CAAFBAccountSearchViewQuery"
DOCUMENT = "28496659306608697"


def _tokens(page: str) -> tuple[str, str]:
    script = re.search(r'<script\b[^<>]*\bid=["\']__eqmc["\'][^<>]*>(.*?)</script>', page, re.S)
    try:
        data = json.loads(script[1]) if script else {}
        lsd = data.get("l")
        jazoest = parse_qs(urlsplit(data.get("u", "")).query).get("jazoest", [""])[0]
        if not isinstance(lsd, str) or not lsd or any(c in lsd for c in "\r\n\x00") or not jazoest.isdigit():
            raise ValueError
        return lsd, jazoest
    except (ValueError, AttributeError, TypeError):
        raise CheckError("Facebook's account-search page changed or requires a browser challenge") from None


async def lookup(identifier: str, http: BrowserClient, *, phone: bool = True) -> Answer:
    headers = {"Accept-Language": "en-US,en;q=0.9"}
    page = await http.get(PAGE, headers=headers)
    if page.status_code != 200:
        raise _unexpected(page, "Facebook")
    lsd, jazoest = _tokens(page.text)
    variables = {"params": {"cipher_text": None, "context": "recover", "event_request_id": str(uuid.uuid4()),
                            "friend_name": "", "search_query": identifier, "waterfall_id": str(uuid.uuid4())}}
    response = await http.request("POST", SEARCH, data={
        "fb_api_caller_class": "RelayModern", "fb_api_req_friendly_name": QUERY,
        "doc_id": DOCUMENT, "server_timestamps": "true", "lsd": lsd, "jazoest": jazoest,
        "__user": "0", "__a": "1", "variables": json.dumps(variables, separators=(",", ":")),
    }, headers={**headers, "X-FB-Friendly-Name": QUERY, "X-FB-LSD": lsd, "X-ASBD-ID": "359341",
                "Origin": "https://www.facebook.com", "Referer": PAGE})
    if response.status_code != 200:
        raise _unexpected(response, "Facebook")
    try:
        payload = json.loads(response.text.lstrip().removeprefix("for (;;);"))
        if not isinstance(payload, dict) or payload.get("errors"):
            raise ValueError
        result = payload["data"]["caa_ar_fb_account_search"]
        count, accounts = result["num_results_shown"], result["accounts"]
        if (result.get("search_type") != ("PHONE" if phone else "EMAIL") or type(count) is not int or count < 0
                or not isinstance(accounts, list) or count != len(accounts)
                or any(not isinstance(a, dict) or not a for a in accounts)):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise _unexpected(response, "Facebook") from None
    if not count:
        error = result.get("error_content")
        description = error.get("description") if isinstance(error, dict) else None
        if (result.get("error_style") == "INLINE_IDENTIFIER" and isinstance(description, str)
                and description.startswith("No account found.")):
            return Answer(NOT_REGISTERED)
        raise _unexpected(response, "Facebook")
    if result.get("error_style") or result.get("error_content"):
        raise _unexpected(response, "Facebook")
    visible = [a for a in accounts if a.get("allow_display") is True]
    names = list(dict.fromkeys(a["name"].strip() for a in visible
                              if isinstance(a.get("name"), str) and a["name"].strip()))
    details = {"Matches": count}
    if names:
        details["Name"] = names[0]
    if len(names) > 1:
        details["Other names"] = names[1:]
    picture = visible[0].get("profile_pic_url") if visible else None
    if isinstance(picture, str) and picture.startswith("https://"):
        details["Picture"] = picture
    return Answer(REGISTERED, details=details)
