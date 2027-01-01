from __future__ import annotations

from datetime import datetime
from typing import Annotated
import uuid

from pydantic import Field
from spica.fields.validated import DisplayName, EmailAddress, GivenPassword, OtpCode, Password, Trimmed
from spica.http.responses import Schema

from dooservice_orchestrator.fields.validated import LanguageCode, OptionalLanguageCode

from .domain import SecondFactorState, Session, User

MfaCode = Annotated[str, Trimmed, Field(min_length=6, max_length=32)]


class RegisterRequest(Schema):
    """`language` is the panel's, so the verification email is written in it."""

    email: EmailAddress
    password: Password
    display_name: DisplayName
    language: LanguageCode = "en"


class LoginRequest(Schema):
    email: EmailAddress
    password: GivenPassword


class VerifyEmailRequest(Schema):
    email: EmailAddress
    code: OtpCode


class ResendVerificationRequest(Schema):
    email: EmailAddress
    language: LanguageCode = "en"


class ForgotPasswordRequest(Schema):
    """`language` is the panel's; empty means the account's own."""

    email: EmailAddress
    language: OptionalLanguageCode = ""


class LanguageRequest(Schema):
    language: LanguageCode


class ResetPasswordRequest(Schema):
    email: EmailAddress
    code: OtpCode
    new_password: Password


class UpdateProfileRequest(Schema):
    display_name: DisplayName
    avatar_url: str | None = Field(default=None, max_length=1024)


class UserResponse(Schema):
    id: uuid.UUID
    email: str
    display_name: str
    avatar_url: str | None
    has_password: bool
    is_verified: bool
    finished_tours: list[str]
    language: str

    @classmethod
    def from_user(cls, user: User) -> UserResponse:
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            has_password=user.has_password,
            is_verified=user.is_verified,
            finished_tours=sorted(user.finished_tours),
            language=user.language,
        )


class SignInResponse(UserResponse):
    """`second_factor` says what the session still needs: `pending` a code, sent to
    `POST /auth/mfa/verify`; `enrollment_required` an authenticator, set up through
    `/auth/mfa/enroll` and `/auth/mfa/confirm`; `done` nothing."""

    second_factor: SecondFactorState

    @classmethod
    def of(cls, user: User, state: SecondFactorState) -> SignInResponse:
        return cls(**UserResponse.from_user(user).model_dump(), second_factor=state)


class ChangePasswordRequest(Schema):
    current_password: GivenPassword
    new_password: Password


class MfaCodeRequest(Schema):
    """An authenticator code, or one of the recovery codes."""

    code: MfaCode


class MfaStatusResponse(Schema):
    enabled: bool
    recovery_codes_left: int
    unlocked_until: datetime | None


class MfaUnlockResponse(Schema):
    unlocked_until: datetime


class MfaEnrollmentResponse(Schema):
    secret: str
    provisioning_uri: str


class RecoveryCodesResponse(Schema):
    recovery_codes: list[str]


class SessionResponse(Schema):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime | None
    user_agent: str | None
    current: bool

    @classmethod
    def from_session(cls, session: Session, current: bool) -> SessionResponse:
        return cls(
            id=session.id,
            created_at=session.created_at,
            last_seen_at=session.last_seen_at,
            user_agent=session.user_agent,
            current=current,
        )


class RevokedSessionsResponse(Schema):
    revoked: int


class RegistrationPending(Schema):
    status: str = "verification_required"


class StatusReply(Schema):
    ok: bool = True
