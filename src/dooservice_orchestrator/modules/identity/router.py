from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
import logging
import uuid

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from spica.errors.errors import DomainError
from spica.modules.dependencies import AppConfig

from dooservice_orchestrator.constants import API_PREFIX

from .config import AuthConfig
from .dependencies import (
    AccountServiceDep,
    AuthServiceDep,
    AuthThrottleDep,
    CurrentSession,
    CurrentUserId,
    EnrollingUserId,
    MfaRepositoryDep,
    MfaServiceDep,
    OtpServiceDep,
    SessionRepositoryDep,
    SessionServiceDep,
    SignInGuardDep,
    SignInOAuth,
    UnlockedSession,
    UserRepositoryDep,
)
from .domain import GuardedAction, OAuthUserInfo, OtpPurpose, SecondFactorState, Tour
from .errors import (
    EmailNotVerifiedError,
    InvalidOtpError,
    MfaEnrollmentRequiredError,
    OAuthProviderNotConfiguredError,
    SessionNotFoundError,
)
from .schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LanguageRequest,
    LoginRequest,
    MfaCodeRequest,
    MfaEnrollmentResponse,
    MfaStatusResponse,
    MfaUnlockResponse,
    RecoveryCodesResponse,
    RegisterRequest,
    RegistrationPending,
    ResendVerificationRequest,
    ResetPasswordRequest,
    RevokedSessionsResponse,
    SessionResponse,
    SignInResponse,
    StatusReply,
    UpdateProfileRequest,
    UserResponse,
    VerifyEmailRequest,
)

log = logging.getLogger(__name__)


class AuthController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/auth", tags=["auth"])
        self.router.add_api_route(
            "/register", self.register, methods=["POST"], status_code=201, response_model=RegistrationPending
        )
        self.router.add_api_route("/login", self.login, methods=["POST"], response_model=SignInResponse)
        self.router.add_api_route(
            "/otp/verify-email", self.verify_email, methods=["POST"], response_model=SignInResponse
        )
        self.router.add_api_route("/otp/resend", self.resend_verification, methods=["POST"], response_model=StatusReply)
        self.router.add_api_route(
            "/password/forgot", self.forgot_password, methods=["POST"], response_model=StatusReply
        )
        self.router.add_api_route("/password/reset", self.reset_password, methods=["POST"], response_model=StatusReply)
        self.router.add_api_route(
            "/password/change", self.change_password, methods=["POST"], response_model=StatusReply
        )
        self.router.add_api_route("/session", self.restore_session, methods=["GET"], response_model=SignInResponse)
        self.router.add_api_route("/logout", self.logout, methods=["POST"], response_model=StatusReply)

    async def register(
        self,
        data: RegisterRequest,
        config: AppConfig,
        auth: AuthServiceDep,
        otp: OtpServiceDep,
        users: UserRepositoryDep,
        throttle: AuthThrottleDep,
    ) -> RegistrationPending:
        await throttle.attempt(GuardedAction.REGISTER, data.email)
        user = await auth.register(
            data.email, data.password, data.display_name, allow_signups=config.section(AuthConfig).allow_signups
        )
        user = await users.set_language(user.id, data.language)
        await otp.send_verification(user.id, user.email, user.language)
        return RegistrationPending()

    async def login(
        self,
        data: LoginRequest,
        request: Request,
        response: Response,
        auth: AuthServiceDep,
        sessions: SessionServiceDep,
        guard: SignInGuardDep,
    ) -> SignInResponse:
        user = await guard.run(GuardedAction.LOGIN, data.email, partial(auth.login, data.email, data.password))
        if not user.is_verified:
            raise EmailNotVerifiedError()
        return SignInResponse.of(user, await sessions.start(request, response, user.id))

    async def verify_email(
        self,
        data: VerifyEmailRequest,
        request: Request,
        response: Response,
        users: UserRepositoryDep,
        otp: OtpServiceDep,
        sessions: SessionServiceDep,
        guard: SignInGuardDep,
    ) -> SignInResponse:
        user = await users.find_by_email(data.email)
        if user is None:
            raise InvalidOtpError()
        consume = partial(otp.consume, user.id, OtpPurpose.EMAIL_VERIFY, data.code)
        await guard.run(GuardedAction.CODE, data.email, consume)
        await users.set_verified(user.id)
        state = await sessions.start(request, response, user.id)
        return SignInResponse.of(await users.get(user.id), state)

    async def resend_verification(
        self, data: ResendVerificationRequest, users: UserRepositoryDep, otp: OtpServiceDep, throttle: AuthThrottleDep
    ) -> StatusReply:
        await throttle.attempt(GuardedAction.SEND, data.email)
        user = await users.find_by_email(data.email)
        if user is None or user.is_verified:
            return StatusReply()
        user = await users.set_language(user.id, data.language)
        await otp.send_verification(user.id, user.email, user.language)
        return StatusReply()

    async def forgot_password(
        self, data: ForgotPasswordRequest, users: UserRepositoryDep, otp: OtpServiceDep, throttle: AuthThrottleDep
    ) -> StatusReply:
        await throttle.attempt(GuardedAction.SEND, data.email)
        user = await users.find_by_email(data.email)
        if user is not None:
            await otp.send_password_reset(user.id, user.email, data.language or user.language)
        return StatusReply()

    async def reset_password(
        self,
        data: ResetPasswordRequest,
        users: UserRepositoryDep,
        otp: OtpServiceDep,
        auth: AuthServiceDep,
        sessions: SessionRepositoryDep,
        guard: SignInGuardDep,
    ) -> StatusReply:
        """Also close every open session: the reset may be because someone else has the password."""
        user = await users.find_by_email(data.email)
        if user is None:
            raise InvalidOtpError()
        consume = partial(otp.consume, user.id, OtpPurpose.PASSWORD_RESET, data.code)
        await guard.run(GuardedAction.CODE, data.email, consume)
        await users.set_password(user.id, auth.hasher.hash(data.new_password))
        await sessions.delete_for_user(user.id)
        return StatusReply()

    async def change_password(
        self,
        data: ChangePasswordRequest,
        session: CurrentSession,
        auth: AuthServiceDep,
        guard: SignInGuardDep,
    ) -> StatusReply:
        change = partial(auth.change_password, session.user_id, data.current_password, data.new_password, session.id)
        await guard.run(GuardedAction.PASSWORD, str(session.user_id), change)
        return StatusReply()

    async def restore_session(
        self, request: Request, sessions: SessionServiceDep, users: UserRepositoryDep
    ) -> SignInResponse:
        """Answers for a session in any state, so the panel knows whether to ask for a code,
        walk through setting up an authenticator, or go on."""
        session = await sessions.open_session(request)
        return SignInResponse.of(await users.get(session.user_id), await sessions.state_of(session))

    async def logout(self, request: Request, response: Response, sessions: SessionServiceDep) -> StatusReply:
        await sessions.end(request, response)
        return StatusReply()


class MfaController:
    """Two-factor authentication with an authenticator app, mandatory for everybody. After a
    password, an email code or Google or GitHub, the session opens nothing until `/verify`
    accepts a code, or, for somebody without an authenticator yet, until `/confirm` does."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/auth/mfa", tags=["auth"])
        self.router.add_api_route("", self.status, methods=["GET"], response_model=MfaStatusResponse)
        self.router.add_api_route(
            "/enroll", self.enroll, methods=["POST"], status_code=201, response_model=MfaEnrollmentResponse
        )
        self.router.add_api_route("/confirm", self.confirm, methods=["POST"], response_model=RecoveryCodesResponse)
        self.router.add_api_route("/verify", self.verify, methods=["POST"], response_model=SignInResponse)
        self.router.add_api_route("/unlock", self.unlock, methods=["POST"], response_model=MfaUnlockResponse)
        self.router.add_api_route(
            "/recovery-codes", self.recovery_codes, methods=["POST"], response_model=RecoveryCodesResponse
        )

    async def status(self, session: CurrentSession, factors: MfaRepositoryDep) -> MfaStatusResponse:
        return MfaStatusResponse(
            enabled=await factors.is_enabled(session.user_id),
            recovery_codes_left=await factors.recovery_codes_left(session.user_id),
            unlocked_until=session.unlocked_until if session.unlocked(datetime.now(UTC)) else None,
        )

    async def enroll(
        self, request: Request, sessions: SessionServiceDep, users: UserRepositoryDep, mfa: MfaServiceDep
    ) -> MfaEnrollmentResponse:
        """A secret and the `otpauth://` address to draw as a QR code. Setting up the first
        authenticator needs nothing more; replacing one needs an unlocked session."""
        session = await sessions.enrolling_session(request)
        if session.second_factor_done:
            sessions.require_unlocked(session)
        secret, uri = await mfa.enroll(await users.get(session.user_id))
        return MfaEnrollmentResponse(secret=secret, provisioning_uri=uri)

    async def confirm(
        self,
        data: MfaCodeRequest,
        request: Request,
        response: Response,
        sessions: SessionServiceDep,
        mfa: MfaServiceDep,
        guard: SignInGuardDep,
    ) -> RecoveryCodesResponse:
        """Puts the new authenticator in use. The recovery codes are in this answer only, and a
        session that was waiting for this is fully signed in under a new token."""
        session = await sessions.enrolling_session(request)
        if session.second_factor_done:
            sessions.require_unlocked(session)
        codes = await guard.run(
            GuardedAction.SECOND_FACTOR, str(session.user_id), partial(mfa.confirm, session.user_id, data.code)
        )
        if not session.second_factor_done:
            await sessions.complete(request, response, session)
        return RecoveryCodesResponse(recovery_codes=codes)

    async def verify(
        self,
        data: MfaCodeRequest,
        request: Request,
        response: Response,
        users: UserRepositoryDep,
        mfa: MfaServiceDep,
        sessions: SessionServiceDep,
        guard: SignInGuardDep,
    ) -> SignInResponse:
        """Finishes a sign-in with an authenticator code or a recovery code, under a new token."""
        pending = await sessions.open_session(request)
        state = await sessions.state_of(pending)
        if state is SecondFactorState.ENROLLMENT_REQUIRED:
            raise MfaEnrollmentRequiredError()
        if state is SecondFactorState.PENDING:
            check = partial(mfa.check, pending.user_id, data.code)
            await guard.run(GuardedAction.SECOND_FACTOR, str(pending.user_id), check)
            await sessions.complete(request, response, pending)
        return SignInResponse.of(await users.get(pending.user_id), SecondFactorState.DONE)

    async def unlock(
        self,
        data: MfaCodeRequest,
        session: CurrentSession,
        sessions: SessionServiceDep,
        mfa: MfaServiceDep,
        guard: SignInGuardDep,
    ) -> MfaUnlockResponse:
        """A code typed again before a sensitive action keeps this session unlocked for a few minutes."""
        check = partial(mfa.check, session.user_id, data.code)
        await guard.run(GuardedAction.SECOND_FACTOR, str(session.user_id), check)
        return MfaUnlockResponse(unlocked_until=await sessions.unlock(session))

    async def recovery_codes(self, session: UnlockedSession, mfa: MfaServiceDep) -> RecoveryCodesResponse:
        """Ten new codes in place of the old ones, which stop working."""
        return RecoveryCodesResponse(recovery_codes=await mfa.new_recovery_codes(session.user_id))


class SessionsController:
    """The signed-in person's open sessions, so they can close the ones they do not recognise."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/auth/sessions", tags=["auth"])
        self.router.add_api_route("", self.list_sessions, methods=["GET"], response_model=list[SessionResponse])
        self.router.add_api_route(
            "/revoke-others", self.revoke_others, methods=["POST"], response_model=RevokedSessionsResponse
        )
        self.router.add_api_route("/{session_id}", self.revoke, methods=["DELETE"], status_code=204)

    async def list_sessions(self, session: CurrentSession, repository: SessionRepositoryDep) -> list[SessionResponse]:
        return [
            SessionResponse.from_session(listed, listed.id == session.id)
            for listed in await repository.list_for_user(session.user_id)
        ]

    async def revoke_others(self, session: CurrentSession, repository: SessionRepositoryDep) -> RevokedSessionsResponse:
        return RevokedSessionsResponse(revoked=await repository.delete_for_user(session.user_id, keep=session.id))

    async def revoke(
        self,
        session_id: uuid.UUID,
        response: Response,
        session: CurrentSession,
        repository: SessionRepositoryDep,
        sessions: SessionServiceDep,
    ) -> Response:
        """Closing the session in use signs this browser out too."""
        if not await repository.delete_one_of_user(session.user_id, session_id):
            raise SessionNotFoundError(str(session_id))
        closed = Response(status_code=204)
        if session_id == session.id:
            sessions.clear_cookie(closed)
        return closed


class OAuthSignInController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/auth/oauth", tags=["auth"])
        self.router.add_api_route("/google/start", self.google_start, methods=["GET"])
        self.router.add_api_route("/google/callback", self.google_callback, methods=["GET"])
        self.router.add_api_route("/github/start", self.github_start, methods=["GET"])
        self.router.add_api_route("/github/callback", self.github_callback, methods=["GET"])

    def callback_url(self, config, provider: str) -> str:
        return f"{config.server.public_url.rstrip('/')}{API_PREFIX}/auth/oauth/{provider}/callback"

    async def google_start(self, request: Request, config: AppConfig, oauth: SignInOAuth) -> RedirectResponse:
        if config.section(AuthConfig).google is None:
            raise OAuthProviderNotConfiguredError("google")
        return await oauth.google.authorize_redirect(request, self.callback_url(config, "google"))

    async def google_callback(
        self,
        request: Request,
        config: AppConfig,
        oauth: SignInOAuth,
        auth: AuthServiceDep,
        sessions: SessionServiceDep,
    ) -> RedirectResponse:
        try:
            token = await oauth.google.authorize_access_token(request)
            userinfo = token.get("userinfo") or (await oauth.google.userinfo(token=token))
            user = await auth.find_or_create_oauth_user(
                "google",
                OAuthUserInfo(
                    provider_user_id=userinfo["sub"],
                    email=userinfo.get("email", ""),
                    display_name=userinfo.get("name", ""),
                    avatar_url=userinfo.get("picture"),
                    email_verified=bool(userinfo.get("email_verified")),
                ),
                allow_signups=config.section(AuthConfig).allow_signups,
            )
        except DomainError as error:
            log.warning("google sign-in rejected: %s", error)
            return RedirectResponse(url=f"{config.server.frontend_url}?error={error.code}", status_code=302)
        except Exception:
            log.exception("google sign-in failed")
            return RedirectResponse(url=f"{config.server.frontend_url}?error=oauth_failed", status_code=302)
        redirect = RedirectResponse(url=config.server.frontend_url, status_code=302)
        await sessions.start(request, redirect, user.id)
        return redirect

    async def github_start(self, request: Request, config: AppConfig, oauth: SignInOAuth) -> RedirectResponse:
        if config.section(AuthConfig).github is None:
            raise OAuthProviderNotConfiguredError("github")
        return await oauth.github.authorize_redirect(request, self.callback_url(config, "github"))

    async def github_callback(
        self,
        request: Request,
        config: AppConfig,
        oauth: SignInOAuth,
        auth: AuthServiceDep,
        sessions: SessionServiceDep,
    ) -> RedirectResponse:
        try:
            token = await oauth.github.authorize_access_token(request)
            user_data = (await oauth.github.get("user", token=token)).json()
            emails = (await oauth.github.get("user/emails", token=token)).json()
            primary = next(
                (entry for entry in emails if entry.get("primary") and entry.get("verified")),
                None,
            )
            user = await auth.find_or_create_oauth_user(
                "github",
                OAuthUserInfo(
                    provider_user_id=str(user_data["id"]),
                    email=primary["email"] if primary else "",
                    display_name=user_data.get("name") or user_data.get("login", ""),
                    avatar_url=user_data.get("avatar_url"),
                    email_verified=primary is not None,
                ),
                allow_signups=config.section(AuthConfig).allow_signups,
            )
        except DomainError as error:
            log.warning("github sign-in rejected: %s", error)
            return RedirectResponse(url=f"{config.server.frontend_url}?error={error.code}", status_code=302)
        except Exception:
            log.exception("github sign-in failed")
            return RedirectResponse(url=f"{config.server.frontend_url}?error=oauth_failed", status_code=302)
        redirect = RedirectResponse(url=config.server.frontend_url, status_code=302)
        await sessions.start(request, redirect, user.id)
        return redirect


class UsersController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/users", tags=["users"])
        self.router.add_api_route("/me", self.get_me, methods=["GET"], response_model=UserResponse)
        self.router.add_api_route("/me", self.update_me, methods=["PATCH"], response_model=UserResponse)
        self.router.add_api_route("/me/language", self.set_language, methods=["PUT"], response_model=UserResponse)
        self.router.add_api_route("/me", self.delete_me, methods=["DELETE"], response_model=StatusReply)
        self.router.add_api_route(
            "/me/tours/{tour}/finish", self.finish_tour, methods=["POST"], response_model=UserResponse
        )

    async def get_me(self, user_id: EnrollingUserId, users: UserRepositoryDep) -> UserResponse:
        return UserResponse.from_user(await users.get(user_id))

    async def update_me(
        self, data: UpdateProfileRequest, user_id: CurrentUserId, users: UserRepositoryDep
    ) -> UserResponse:
        return UserResponse.from_user(await users.update_profile(user_id, data.display_name, data.avatar_url))

    async def set_language(
        self, data: LanguageRequest, user_id: EnrollingUserId, users: UserRepositoryDep
    ) -> UserResponse:
        return UserResponse.from_user(await users.set_language(user_id, data.language))

    async def finish_tour(self, tour: Tour, user_id: CurrentUserId, users: UserRepositoryDep) -> UserResponse:
        return UserResponse.from_user(await users.finish_tour(user_id, tour))

    async def delete_me(
        self,
        response: Response,
        user_id: CurrentUserId,
        account: AccountServiceDep,
        sessions: SessionServiceDep,
    ) -> StatusReply:
        await account.delete_account(user_id)
        sessions.clear_cookie(response)
        return StatusReply()
