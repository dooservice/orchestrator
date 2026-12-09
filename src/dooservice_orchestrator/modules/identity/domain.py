from __future__ import annotations

from datetime import datetime
from enum import StrEnum
import uuid

import msgspec

UserId = uuid.UUID
SessionId = uuid.UUID


class OtpPurpose(StrEnum):
    EMAIL_VERIFY = "email_verify"
    PASSWORD_RESET = "password_reset"


class GuardedAction(StrEnum):
    """What can be guessed or abused, each with its limits per account and per address over
    the throttle window."""

    LOGIN = "login"
    REGISTER = "register"
    CODE = "code"
    SEND = "send"
    SECOND_FACTOR = "second_factor"
    PASSWORD = "password"

    @property
    def per_account(self) -> int:
        match self:
            case GuardedAction.REGISTER:
                return 5
            case GuardedAction.CODE:
                return 6
            case GuardedAction.SEND:
                return 4
            case GuardedAction.LOGIN | GuardedAction.SECOND_FACTOR | GuardedAction.PASSWORD:
                return 10

    @property
    def per_address(self) -> int:
        match self:
            case GuardedAction.REGISTER:
                return 10
            case GuardedAction.CODE:
                return 20
            case GuardedAction.SEND:
                return 15
            case GuardedAction.LOGIN | GuardedAction.SECOND_FACTOR | GuardedAction.PASSWORD:
                return 30


class SecondFactorState(StrEnum):
    """Where a session stands: `pending` waits for a code, `enrollment_required` belongs to
    somebody who has no authenticator yet, `done` is fully signed in."""

    PENDING = "pending"
    ENROLLMENT_REQUIRED = "enrollment_required"
    DONE = "done"


class Tour(StrEnum):
    """One walkthrough per screen, each finished on its own since screens are first met at different times."""

    PLATFORM = "platform"
    SERVERS = "servers"
    SERVER = "server"
    PROJECTS = "projects"
    PROJECT = "project"


class User(msgspec.Struct):
    id: UserId
    email: str
    display_name: str
    avatar_url: str | None
    has_password: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime
    last_seen_at: datetime | None = None
    finished_tours: dict[str, str] = msgspec.field(default_factory=dict)
    language: str = "en"


class OAuthAccount(msgspec.Struct):
    id: uuid.UUID
    user_id: UserId
    provider: str
    provider_user_id: str
    email: str
    created_at: datetime


class Session(msgspec.Struct):
    id: SessionId
    user_id: UserId
    expires_at: datetime
    created_at: datetime
    last_seen_at: datetime | None = None
    user_agent: str | None = None
    second_factor_done: bool = False
    unlocked_until: datetime | None = None

    def unlocked(self, now: datetime) -> bool:
        """A code was checked a moment ago, so a sensitive action may go ahead."""
        return self.unlocked_until is not None and self.unlocked_until > now


class MfaFactor(msgspec.Struct):
    """`sealed_secret` is the authenticator in use; `pending_secret` one being set up, which
    replaces it only once a code from it is accepted."""

    user_id: UserId
    sealed_secret: str | None
    pending_secret: str | None
    confirmed_at: datetime | None
    last_counter: int

    @property
    def enabled(self) -> bool:
        return self.sealed_secret is not None and self.confirmed_at is not None


class Otp(msgspec.Struct):
    id: uuid.UUID
    user_id: UserId
    purpose: OtpPurpose
    code: str
    attempts: int
    expires_at: datetime
    created_at: datetime


class OAuthUserInfo(msgspec.Struct):
    provider_user_id: str
    email: str
    display_name: str
    avatar_url: str | None
    email_verified: bool = False
