"""Encryption for calendar access tokens at rest.

Tokens are encrypted with Fernet (AES-128-CBC with HMAC-SHA256). The key is CALENDAR_TOKEN_KEY
when set (a Fernet key), otherwise derived from AUTH_SECRET. Changing either key makes stored
tokens unreadable; the user then reconnects the calendar.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.fernet import Fernet, InvalidToken


class TokenCipherError(RuntimeError):
    pass


class TokenCipher:
    def __init__(self, auth_secret: str, explicit_key: str | None = None) -> None:
        key = (explicit_key or os.environ.get("CALENDAR_TOKEN_KEY") or "").strip()
        if key:
            self._fernet = Fernet(key.encode("ascii"))
        else:
            if not auth_secret:
                raise TokenCipherError("No key for calendar tokens")
            digest = hmac.new(
                auth_secret.encode("utf-8"), b"marketingiq-calendar-tokens-v1", hashlib.sha256
            ).digest()
            self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            raise TokenCipherError("Stored calendar token cannot be read") from None
