"""Time-based one-time passwords, RFC 6238 over RFC 4226 (SHA-1, 30 seconds, six digits):
what every authenticator app computes. Small enough to keep here rather than depend on a
library whose last release is older than a year."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

from .constants import (
    MFA_ISSUER,
    TOTP_DIGITS,
    TOTP_DRIFT_STEPS,
    TOTP_OFFSET_MASK,
    TOTP_SECRET_BYTES,
    TOTP_STEP_SECONDS,
    TOTP_TRUNCATED_BYTES,
    TOTP_VALUE_MASK,
)


class Totp:
    def __init__(self, secret: str) -> None:
        self.key = base64.b32decode(secret)

    @staticmethod
    def new_secret() -> str:
        return base64.b32encode(secrets.token_bytes(TOTP_SECRET_BYTES)).decode()

    @staticmethod
    def counter_at(timestamp: float) -> int:
        return int(timestamp // TOTP_STEP_SECONDS)

    @staticmethod
    def provisioning_uri(secret: str, email: str) -> str:
        label = quote(f"{MFA_ISSUER}:{email}", safe=":")
        return f"otpauth://totp/{label}?secret={secret}&issuer={quote(MFA_ISSUER)}"

    def code_at(self, counter: int) -> str:
        digest = hmac.new(self.key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & TOTP_OFFSET_MASK
        number = struct.unpack(">I", digest[offset : offset + TOTP_TRUNCATED_BYTES])[0] & TOTP_VALUE_MASK
        return str(number % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)

    def matching_counter(self, code: str, timestamp: float) -> int | None:
        """The time step this code belongs to, within one step either side of now."""
        now = self.counter_at(timestamp)
        for counter in range(now - TOTP_DRIFT_STEPS, now + TOTP_DRIFT_STEPS + 1):
            if hmac.compare_digest(self.code_at(counter), code):
                return counter
        return None
