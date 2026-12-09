from __future__ import annotations

from typing import Annotated

from authlib.integrations.starlette_client import OAuth
from dooservice_kernel.dependencies import AppConfig, AppPasswordHasher
from dooservice_kernel.network import ClientAddress
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.notifications.api import BrandConfig, EmailTemplates, Mailer

from .domain import Session, UserId
from .mfa import MfaService
from .ports import AttemptLimits, MembershipPort
from .repository import (
    AuthFailureRepository,
    MfaRepository,
    OAuthAccountRepository,
    OtpRepository,
    SessionRepository,
    UserRepository,
)
from .service import AccountService, AuthService, OtpService
from .sessions import SessionService
from .throttle import AuthThrottle, SignInGuard


class IdentityDependencies:
    @staticmethod
    def provide_user_repository() -> UserRepository:
        return UserRepository()

    @staticmethod
    def provide_oauth_account_repository() -> OAuthAccountRepository:
        return OAuthAccountRepository()

    @staticmethod
    def provide_session_repository() -> SessionRepository:
        return SessionRepository()

    @staticmethod
    def provide_otp_repository() -> OtpRepository:
        return OtpRepository()

    @staticmethod
    def provide_session_service(request: Request) -> SessionService:
        """The startup instance: its recently-seen cache must outlive the request."""
        return Ports.of(request.app).get(SessionService)

    @staticmethod
    def provide_auth_throttle(request: Request) -> AuthThrottle:
        return AuthThrottle(Ports.of(request.app).get(AttemptLimits), ClientAddress.of(request))

    @staticmethod
    def provide_sign_in_guard(request: Request) -> SignInGuard:
        return SignInGuard(AuthFailureRepository(), ClientAddress.of(request))

    @staticmethod
    def provide_mfa_repository() -> MfaRepository:
        return MfaRepository()

    @staticmethod
    def provide_mfa_service(factors: MfaRepositoryDep, config: AppConfig) -> MfaService:
        return MfaService(factors, TokenCipher.of(config))

    @staticmethod
    def provide_auth_service(
        users: UserRepositoryDep,
        oauth_accounts: OAuthAccountRepositoryDep,
        hasher: AppPasswordHasher,
        sessions: SessionRepositoryDep,
    ) -> AuthService:
        return AuthService(users, oauth_accounts, hasher, sessions)

    @staticmethod
    def provide_otp_service(request: Request, otps: OtpRepositoryDep, config: AppConfig) -> OtpService:
        product = config.section(BrandConfig).product_name
        return OtpService(otps, Ports.of(request.app).get(Mailer), Ports.of(request.app).get(EmailTemplates), product)

    @staticmethod
    def provide_membership_port(request: Request) -> MembershipPort:
        return Ports.of(request.app).get(MembershipPort)

    @staticmethod
    def provide_account_service(
        users: UserRepositoryDep, sessions: SessionRepositoryDep, membership: MembershipPortDep, mfa: MfaRepositoryDep
    ) -> AccountService:
        return AccountService(users, sessions, membership, mfa)

    @staticmethod
    async def current_session(request: Request, session_service: SessionServiceDep) -> Session:
        """The one place a session is checked: it must be past its second factor, so no
        route can forget two-factor authentication."""
        return await session_service.signed_in_session(request)

    @staticmethod
    async def current_user_id(session: CurrentSession) -> UserId:
        return session.user_id

    @staticmethod
    async def enrolling_user_id(request: Request, session_service: SessionServiceDep) -> UserId:
        return (await session_service.enrolling_session(request)).user_id

    @staticmethod
    async def unlocked_session(session: CurrentSession) -> Session:
        """A session a code was typed in a moment ago, for the actions that ask for one."""
        SessionService.require_unlocked(session)
        return session

    @staticmethod
    def provide_signin_oauth(request: Request) -> OAuth:
        return Ports.of(request.app).get(OAuth)


UserRepositoryDep = Annotated[UserRepository, Depends(IdentityDependencies.provide_user_repository)]
OAuthAccountRepositoryDep = Annotated[
    OAuthAccountRepository, Depends(IdentityDependencies.provide_oauth_account_repository)
]
SessionRepositoryDep = Annotated[SessionRepository, Depends(IdentityDependencies.provide_session_repository)]
OtpRepositoryDep = Annotated[OtpRepository, Depends(IdentityDependencies.provide_otp_repository)]


SessionServiceDep = Annotated[SessionService, Depends(IdentityDependencies.provide_session_service)]


AuthThrottleDep = Annotated[AuthThrottle, Depends(IdentityDependencies.provide_auth_throttle)]


AuthServiceDep = Annotated[AuthService, Depends(IdentityDependencies.provide_auth_service)]


OtpServiceDep = Annotated[OtpService, Depends(IdentityDependencies.provide_otp_service)]


MembershipPortDep = Annotated[MembershipPort, Depends(IdentityDependencies.provide_membership_port)]


AccountServiceDep = Annotated[AccountService, Depends(IdentityDependencies.provide_account_service)]


CurrentSession = Annotated[Session, Depends(IdentityDependencies.current_session)]


CurrentUserId = Annotated[UserId, Depends(IdentityDependencies.current_user_id)]


EnrollingUserId = Annotated[UserId, Depends(IdentityDependencies.enrolling_user_id)]


UnlockedSession = Annotated[Session, Depends(IdentityDependencies.unlocked_session)]


SignInGuardDep = Annotated[SignInGuard, Depends(IdentityDependencies.provide_sign_in_guard)]


MfaRepositoryDep = Annotated[MfaRepository, Depends(IdentityDependencies.provide_mfa_repository)]


MfaServiceDep = Annotated[MfaService, Depends(IdentityDependencies.provide_mfa_service)]


SignInOAuth = Annotated[OAuth, Depends(IdentityDependencies.provide_signin_oauth)]
