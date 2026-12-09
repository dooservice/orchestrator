from __future__ import annotations

import hashlib
import secrets
import time

from dooservice_orchestrator.credentials.tokens import TokenCipher

from .constants import RECOVERY_CODE_BYTES, RECOVERY_CODE_COUNT, RECOVERY_CODE_GROUP, TOTP_DIGITS
from .domain import MfaFactor, User, UserId
from .errors import InvalidMfaCodeError, MfaEnrollmentNotStartedError, MfaNotEnabledError
from .repository import MfaRepository
from .totp import Totp


class MfaService:
    """A second factor from an authenticator app, with single-use recovery codes for the day
    the phone is lost. Secrets are sealed with the orchestrator's token cipher, so they sit
    under the master key and not under the session secret."""

    def __init__(self, factors: MfaRepository, cipher: TokenCipher) -> None:
        self.factors = factors
        self.cipher = cipher

    async def enroll(self, user: User) -> tuple[str, str]:
        """A new secret and the address an authenticator app scans. The authenticator in use,
        if there is one, keeps working until a code from the new one is confirmed."""
        secret = Totp.new_secret()
        await self.factors.save_pending(user.id, self.cipher.encrypt(secret))
        return secret, Totp.provisioning_uri(secret, user.email)

    async def confirm(self, user_id: UserId, code: str) -> list[str]:
        """The new authenticator replaces the old one, with a new set of recovery codes."""
        factor = await self.factors.find(user_id)
        if factor is None or factor.pending_secret is None:
            raise MfaEnrollmentNotStartedError()
        counter = Totp(self.cipher.decrypt(factor.pending_secret)).matching_counter(code, time.time())
        if counter is None:
            raise InvalidMfaCodeError()
        if not await self.factors.confirm(user_id, counter):
            raise MfaEnrollmentNotStartedError()
        return await self.new_recovery_codes(user_id)

    async def check(self, user_id: UserId, code: str) -> None:
        """Accept an authenticator code or a recovery code, each only once."""
        factor = await self.factors.find(user_id)
        if factor is None or not factor.enabled:
            raise MfaNotEnabledError()
        if not await self.accepts(factor, code):
            raise InvalidMfaCodeError()

    async def accepts(self, factor: MfaFactor, code: str) -> bool:
        code = code.strip()
        if len(code) == TOTP_DIGITS and code.isdigit() and factor.sealed_secret is not None:
            counter = Totp(self.cipher.decrypt(factor.sealed_secret)).matching_counter(code, time.time())
            return counter is not None and await self.factors.claim_counter(factor.user_id, counter)
        return await self.factors.claim_recovery_code(factor.user_id, self.hash_of(code))

    async def new_recovery_codes(self, user_id: UserId) -> list[str]:
        codes = [self.recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
        await self.factors.replace_recovery_codes(user_id, [self.hash_of(code) for code in codes])
        return codes

    @staticmethod
    def recovery_code() -> str:
        digits = secrets.token_hex(RECOVERY_CODE_BYTES)
        return "-".join(digits[at : at + RECOVERY_CODE_GROUP] for at in range(0, len(digits), RECOVERY_CODE_GROUP))

    @staticmethod
    def hash_of(code: str) -> str:
        """Dashes, spaces and case do not matter, so a code copied by hand still works."""
        normalized = "".join(character for character in code.lower() if character not in "- ")
        return hashlib.sha256(normalized.encode()).hexdigest()
