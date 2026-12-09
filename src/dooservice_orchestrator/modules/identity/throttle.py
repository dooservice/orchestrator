from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from dooservice_kernel.throttle import TooManyAttemptsError

from .constants import ACCOUNT_FAILURES_CEILING, THROTTLE_WINDOW_SECONDS
from .domain import GuardedAction
from .errors import InvalidCredentialsError, InvalidMfaCodeError, InvalidOtpError, WrongCurrentPasswordError
from .ports import AttemptLimits
from .repository import AuthFailureRepository


class AuthThrottle:
    """Limits on sending emails and creating accounts, per address and per account at once.
    Every request counts, not only failures, and every replica counts them alike."""

    def __init__(self, limits: AttemptLimits, address: str) -> None:
        self.limits = limits
        self.address = address

    async def attempt(self, action: GuardedAction, email: str) -> None:
        await self.limits.admit(f"{action}:address:{self.address}", action.per_address, THROTTLE_WINDOW_SECONDS)
        await self.limits.admit(
            f"{action}:account:{email.strip().lower()}", action.per_account, THROTTLE_WINDOW_SECONDS
        )


class SignInGuard:
    """The limits on wrong passwords and codes, counted from the failures the database keeps,
    so a restart or another replica does not reset them.

    The lock is on the pair of account and address, so somebody who knows an email cannot
    lock its owner out by failing on purpose from elsewhere. A guesser spreading attempts
    over many addresses meets the account's ceiling, far above what a person mistyping reaches.
    """

    failures_counted = (InvalidCredentialsError, InvalidMfaCodeError, InvalidOtpError, WrongCurrentPasswordError)

    def __init__(self, failures: AuthFailureRepository, address: str) -> None:
        self.failures = failures
        self.address = address

    @staticmethod
    def normalized(subject: str) -> str:
        return subject.strip().lower()

    async def admit(self, action: GuardedAction, subject: str) -> None:
        since = datetime.now(UTC) - timedelta(seconds=THROTTLE_WINDOW_SECONDS)
        subject = self.normalized(subject)
        pair = await self.failures.count(action, since, subject=subject, address=self.address)
        by_address = await self.failures.count(action, since, address=self.address)
        by_account = await self.failures.count(action, since, subject=subject)
        if pair >= action.per_account or by_address >= action.per_address or by_account >= ACCOUNT_FAILURES_CEILING:
            raise TooManyAttemptsError()

    async def run[Result](
        self, action: GuardedAction, subject: str, attempt: Callable[[], Awaitable[Result]]
    ) -> Result:
        """Let the attempt run unless the limits say no; a wrong answer is remembered, a right
        one forgives the pair's earlier failures."""
        await self.admit(action, subject)
        try:
            result = await attempt()
        except self.failures_counted:
            await self.failures.add(action, self.normalized(subject), self.address)
            raise
        await self.failures.clear_pair(action, self.normalized(subject), self.address)
        return result
