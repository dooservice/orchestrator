from __future__ import annotations

from dooservice_kernel.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
    UnauthorizedError,
    UnavailableError,
)


class AuthenticationRequiredError(UnauthorizedError):
    code = "authentication_required"
    title = "Authentication Required"

    def __init__(self) -> None:
        super().__init__("sign in to access this resource")


class SessionExpiredError(UnauthorizedError):
    code = "session_expired"
    title = "Session Expired"

    def __init__(self) -> None:
        super().__init__("your session has expired, sign in again")


class InvalidCredentialsError(UnauthorizedError):
    code = "invalid_credentials"
    title = "Invalid Credentials"

    def __init__(self) -> None:
        super().__init__("invalid email or password")


class EmailNotVerifiedError(ForbiddenError):
    code = "email_not_verified"
    title = "Email Not Verified"

    def __init__(self) -> None:
        super().__init__("verify your email address before signing in")


class SignupsDisabledError(ForbiddenError):
    code = "signups_disabled"
    title = "Signups Disabled"

    def __init__(self) -> None:
        super().__init__("account creation is currently disabled")


class EmailTakenError(ConflictError):
    code = "email_taken"
    title = "Email Already Registered"

    def __init__(self, email: str) -> None:
        super().__init__(f"the email {email} is already registered")


class UserNotFoundError(NotFoundError):
    code = "user_not_found"
    title = "User Not Found"

    def __init__(self, user_id: str) -> None:
        super().__init__(f"user {user_id} does not exist")


class InvalidOtpError(BadRequestError):
    code = "invalid_otp"
    title = "Invalid Code"

    def __init__(self) -> None:
        super().__init__("invalid or expired verification code")


class OtpCooldownError(RateLimitedError):
    code = "otp_cooldown"
    title = "Too Many Requests"

    def __init__(self) -> None:
        super().__init__("a code was sent recently, wait before requesting another")


class SoleAdminError(ConflictError):
    code = "sole_admin"
    title = "Sole Project Admin"

    def __init__(self, project_ids: list[str]) -> None:
        self.project_ids = project_ids
        super().__init__("the account is the only admin of one or more projects; transfer or delete them first")


class OAuthProviderNotConfiguredError(UnavailableError):
    code = "oauth_provider_not_configured"
    title = "OAuth Provider Not Configured"

    def __init__(self, provider: str) -> None:
        super().__init__(f"the {provider} sign-in provider is not configured on this server")


class OAuthEmailUnavailableError(ForbiddenError):
    code = "oauth_email_unavailable"
    title = "OAuth Email Unavailable"

    def __init__(self, provider: str) -> None:
        super().__init__(f"{provider} did not return an email address for this account")


class OAuthEmailUnverifiedError(ForbiddenError):
    code = "oauth_email_unverified"
    title = "OAuth Email Unverified"

    def __init__(self, provider: str) -> None:
        super().__init__(f"{provider} has not verified this account's email address")


class MfaChallengePendingError(ForbiddenError):
    code = "mfa_challenge_pending"
    title = "Second Factor Required"

    def __init__(self) -> None:
        super().__init__("enter a code from your authenticator app to finish signing in")


class MfaEnrollmentRequiredError(ForbiddenError):
    code = "mfa_enrollment_required"
    title = "Two-Factor Authentication Required"

    def __init__(self) -> None:
        super().__init__("set up two-factor authentication before going on")


class MfaUnlockRequiredError(ForbiddenError):
    code = "mfa_unlock_required"
    title = "Code Required"

    def __init__(self) -> None:
        super().__init__("confirm this action with a code from your authenticator app")


class InvalidMfaCodeError(BadRequestError):
    code = "invalid_mfa_code"
    title = "Invalid Code"

    def __init__(self) -> None:
        super().__init__("invalid authentication code")


class MfaNotEnabledError(ConflictError):
    code = "mfa_not_enabled"
    title = "Two-Factor Authentication Off"

    def __init__(self) -> None:
        super().__init__("two-factor authentication is not set up")


class MfaEnrollmentNotStartedError(ConflictError):
    code = "mfa_enrollment_not_started"
    title = "No Authenticator Being Set Up"

    def __init__(self) -> None:
        super().__init__("start setting up an authenticator first")


class SessionNotFoundError(NotFoundError):
    code = "session_not_found"
    title = "Session Not Found"

    def __init__(self, session_id: str) -> None:
        super().__init__(f"session {session_id} does not exist")


class PasswordNotSetError(ConflictError):
    code = "password_not_set"
    title = "No Password"

    def __init__(self) -> None:
        super().__init__("this account signs in without a password; set one with the password reset")


class WrongCurrentPasswordError(BadRequestError):
    """Not a 401: the session is fine, only the password typed to change it is wrong."""

    code = "wrong_current_password"
    title = "Wrong Password"

    def __init__(self) -> None:
        super().__init__("the current password is not right")
