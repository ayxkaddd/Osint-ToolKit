"""Shared by the tests."""
import sys


def patch_accounts(monkeypatch, name, value):
    """Set ``name`` in every part of services/email_accounts that uses it (each part imports
    what it needs from the others by name)."""
    parts = [m for key, m in list(sys.modules.items())
             if (key == "services.email_accounts" or key.startswith("services.email_accounts.")) and hasattr(m, name)]
    assert parts, f"nothing in services.email_accounts is named {name}"
    for part in parts:
        monkeypatch.setattr(part, name, value)
