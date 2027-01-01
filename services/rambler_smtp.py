"""Whether a Rambler mailbox exists, asked of Rambler's own mail server.

Rambler's web lookups are gone (accounts are made by phone through Sber ID now), and password
recovery sits behind hCaptcha. Its mail server still says: it takes the recipient of a mailbox
that exists and answers "Inactive" for one that doesn't. The session ends before any message
(``DATA`` is never sent), so nothing reaches the address. It needs outgoing port 25, and goes
direct: the proxies don't carry mail.
"""
import asyncio
import re
import smtplib
from typing import Optional

from services.email_accounts.base import NOT_REGISTERED, REGISTERED, SKIPPED, Answer
from services.mailbox_service import RAMBLER_DOMAINS, CheckError

SERVER = "inmx.rambler.ru"
LOCAL = re.compile(r"[A-Za-z0-9._+-]{1,64}")


def read(code: int, message: str) -> Optional[bool]:
    """True: there is such a mailbox; False: there isn't; None: the server didn't say (a blocked
    address is turned down with the same codes, so only its own words count)."""
    if code in (250, 251):
        return True
    if "recipient address rejected: inactive" in message.lower() or "5.1.1" in message:
        return False
    return None


def _ask(addresses: list[str]) -> list[tuple[int, str]]:
    # a set name: the default is this computer's own
    with smtplib.SMTP(SERVER, 25, local_hostname="localhost", timeout=15) as session:
        session.ehlo_or_helo_if_needed()
        code, message = session.mail("")
        if code != 250:
            raise CheckError(f"Rambler's mail server turned the session down ({code})")
        return [(code, message.decode("utf-8", "replace")) for code, message in map(session.rcpt, addresses)]


async def mailboxes(addresses: list[str]) -> list[Optional[bool]]:
    """``read`` of each address, in one session."""
    try:
        replies = await asyncio.to_thread(_ask, addresses)
    except (OSError, smtplib.SMTPException):
        raise CheckError("Rambler's mail server can't be reached (port 25 may be closed on this network)") from None
    return [read(*reply) for reply in replies]


async def lookup(email: str, _http=None) -> Answer:
    local, _, domain = email.rpartition("@")
    if domain.lower() not in RAMBLER_DOMAINS or not LOCAL.fullmatch(local):
        return Answer(SKIPPED, "Only for Rambler mailboxes")
    [exists] = await mailboxes([email])
    if exists is None:
        raise CheckError("Rambler's mail server didn't say")
    return Answer(REGISTERED if exists else NOT_REGISTERED)
