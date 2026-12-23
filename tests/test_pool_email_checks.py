"""The checks added 2026-12-23: what their pages hand out, and what a found account shows."""
import asyncio
import json
from pathlib import Path

import pytest

from services import email_accounts
from services.email_accounts import _detail
from services.mailbox_service import MailboxResult

ANSWERS = json.loads((Path(__file__).parent / "data" / "email_check_answers.json").read_text(encoding="utf-8"))


def _details(check_id, data):
    [check] = email_accounts.find_checks([check_id])
    return {k: v for k, v in ((label, _detail(data, path)) for label, path in check.spec["details"].items())
            if v is not None}


@pytest.mark.parametrize("check_id,page,value", [
    ("nytimes", "&quot;authToken&quot;:&quot;ab/c+1&#x3D;&#x3D;&quot;,&quot;x&quot;", "ab/c+1&#x3D;&#x3D;"),
    ("asana", "{&quot;xsrfToken&quot;:&quot;a1b2:1798&quot;}", "a1b2:1798"),
    ("halfords", '<input type="hidden" class="js-input" name="csrf_token" id="x" value="T0k=" />', "T0k="),
    ("naturabuy", '<input type="hidden" name="guard" value="g1">', "g1"),
])
def test_the_pages_token_is_found(check_id, page, value):
    import re
    [check] = email_accounts.find_checks([check_id])
    [step] = check.spec["tokens"].values()
    assert re.search(step["pattern"], page).group(1) == value


def test_sign_in_methods_are_in_words():
    assert _details("asana", ANSWERS["asana"]["registered"][1]) == {"Signs in with": ["Google"]}
    both = {"supported_flows": [{"type": "password"}, {"type": "oauth_sso", "providerId": "microsoft"}]}
    assert _details("asana", both) == {"Signs in with": ["password", "Microsoft"]}
    assert _details("wayfair", ANSWERS["wayfair"]["registered"][1]) == {
        "Signs in with": ["email", "password", "email link"], "Marketing emails": True}
    assert _details("nytimes", {"data": {"further_action": "show-new-regilite"}}) == {
        "Signs in with": ["email only (no password set)"]}


def test_allen_shows_the_accounts_masked_phone():
    assert _details("allen", ANSWERS["allen"]["registered"][1]) == {"Phone (masked)": "98****0000"}
    assert _details("allen", {"reason": "OK", "data": {"identities": [{"identity_type": "EMAIL"}]}}) == {}


@pytest.mark.parametrize("email,status,expected", [
    ("Jane@yahoo.com", "found", email_accounts.REGISTERED),
    ("jane@aol.com", "not_found", email_accounts.NOT_REGISTERED),
    ("j@yahoo.com", "skipped", email_accounts.SKIPPED),
    ("jane@gmail.com", None, email_accounts.SKIPPED),
])
def test_yahoo_asks_only_about_its_own_addresses(monkeypatch, email, status, expected):
    asked = []

    def finder(domain):
        async def ask(local, http):
            asked.append(f"{local}@{domain}")
            return [MailboxResult("Yahoo", asked[-1], status)]
        return ask
    monkeypatch.setattr(email_accounts, "YAHOO_DOMAINS", {d: finder(d) for d in ("yahoo.com", "aol.com")})
    assert asyncio.run(email_accounts.yahoo(email, None)).status == expected
    assert asked == ([email.lower()] if status else [])
