import pytest

from services.amazon_accounts import read
from services.email_accounts.base import NOT_REGISTERED, REGISTERED
from services.mailbox_service import CheckError


def test_amazon_reads_the_sign_in_step():
    assert read("Sign in a@b.com Password", True).status == REGISTERED
    assert read("Looks like you're new to Amazon", False).status == NOT_REGISTERED
    with pytest.raises(CheckError):
        read("Solve this puzzle", False)
    with pytest.raises(CheckError):
        read("This page isn't working HTTP ERROR 405", False)
