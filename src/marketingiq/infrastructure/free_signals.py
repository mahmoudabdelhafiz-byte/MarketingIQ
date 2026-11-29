"""Free email signals that need no API key.

Gravatar: if someone registered a Gravatar for an address, that address is (or was) a real
mailbox. Gravatar answers a hashed lookup with 404 when there is no profile, so asking
"does sara.ahmed@company.com have a Gravatar?" reveals nothing beyond yes/no and sends no email.
A hit is evidence only; the address still has to pass a mailbox check before anything is sent.

Not done here, on purpose: SMTP "RCPT TO" probing. It needs outbound port 25 (blocked on shared
hosting) and probing from the server that sends your campaigns can get that server blacklisted.
"""

from __future__ import annotations

import hashlib
import os

import httpx


class GravatarLookup:
    key = "GRAVATAR"

    def __init__(self, client: httpx.Client | None = None, timeout: float = 5) -> None:
        self.client = client
        self.timeout = timeout

    def gravatar_exists(self, email: str) -> bool | None:
        """True / False, or None when Gravatar could not be asked."""
        digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()
        try:
            response = (self.client or httpx.Client(timeout=self.timeout)).get(
                f"https://gravatar.com/avatar/{digest}",
                params={"d": "404", "s": "1"},
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            return None
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        return None


def default_email_signals() -> GravatarLookup | None:
    """Gravatar lookups unless switched off with GRAVATAR_LOOKUP=false."""
    if os.getenv("GRAVATAR_LOOKUP", "true").strip().lower() in {"0", "false", "no", "off"}:
        return None
    return GravatarLookup()
