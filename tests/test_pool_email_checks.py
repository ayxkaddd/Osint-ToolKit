"""The checks added 2026-12-23: what their pages hand out, and what a found account shows."""
import json
from pathlib import Path

import pytest

from services import email_accounts
from services.email_accounts import _detail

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
