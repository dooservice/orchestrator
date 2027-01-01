from __future__ import annotations

from datetime import UTC, datetime
import hmac
import uuid

from spica.database.unit_of_work import UnitOfWork
from spica.security.passwords import PasswordHasher
from spica.security.tokens import OtpGenerator

from dooservice_orchestrator.modules.notifications.api import EmailTemplates, Mailer

from .constants import OTP_RESEND_COOLDOWN_SECONDS, TIMING_HASH
from .domain import OAuthUserInfo, OtpPurpose, SessionId, User, UserId
from .errors import (
    InvalidCredentialsError,
    InvalidOtpError,
    OAuthEmailUnavailableError,
    OAuthEmailUnverifiedError,
    OtpCooldownError,
    PasswordNotSetError,
    SignupsDisabledError,
    SoleAdminError,
    WrongCurrentPasswordError,
)
from .ports import MembershipPort
from .repository import MfaRepository, OAuthAccountRepository, OtpRepository, SessionRepository, UserRepository


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        oauth_accounts: OAuthAccountRepository,
        hasher: PasswordHasher,
        sessions: SessionRepository,
    ) -> None:
        self.users = users
        self.oauth_accounts = oauth_accounts
        self.hasher = hasher
        self.sessions = sessions

    async def register(self, email: str, password: str, display_name: str, allow_signups: bool) -> User:
        if not allow_signups:
            raise SignupsDisabledError()
        return await self.users.create(
            email=email,
            display_name=display_name,
            avatar_url=None,
            password_hash=self.hasher.hash(password),
            is_verified=False,
        )

    async def login(self, email: str, password: str) -> User:
        """Does the same work whether the account exists or not, so timing reveals nothing."""
        user = await self.users.find_by_email(email)
        password_hash = await self.users.password_hash(user.id) if user is not None else None
        matches = self.hasher.verify(password, password_hash or TIMING_HASH)
        if user is None or password_hash is None or not matches:
            raise InvalidCredentialsError()
        return user

    async def change_password(self, user_id: UserId, current_password: str, new_password: str, keep: SessionId) -> None:
        """Another password for somebody signed in, who must give the current one. Their
        other sessions close; this one stays. An account that only signs in with Google or
        GitHub sets its first password through the reset email."""
        password_hash = await self.users.password_hash(user_id)
        if password_hash is None:
            raise PasswordNotSetError()
        if not self.hasher.verify(current_password, password_hash):
            raise WrongCurrentPasswordError()
        await self.users.set_password(user_id, self.hasher.hash(new_password))
        await self.sessions.delete_for_user(user_id, keep=keep)

    async def find_or_create_oauth_user(self, provider: str, user_info: OAuthUserInfo, allow_signups: bool) -> User:
        oauth_account = await self.oauth_accounts.find(provider, user_info.provider_user_id)
        if oauth_account is not None:
            return await self.users.get(oauth_account.user_id)

        if not user_info.email:
            raise OAuthEmailUnavailableError(provider)
        if not user_info.email_verified:
            raise OAuthEmailUnverifiedError(provider)

        existing_user = await self.users.find_by_email(user_info.email)
        if existing_user is not None:
            if not existing_user.is_verified:
                await self.claim_unverified(existing_user.id)
            await self.oauth_accounts.create(existing_user.id, provider, user_info.provider_user_id, user_info.email)
            return existing_user

        if not allow_signups:
            raise SignupsDisabledError()

        async with UnitOfWork.atomic():
            new_user = await self.users.create(
                email=user_info.email,
                display_name=user_info.display_name,
                avatar_url=user_info.avatar_url,
                password_hash=None,
            )
            await self.oauth_accounts.create(new_user.id, provider, user_info.provider_user_id, user_info.email)
        return new_user

    async def claim_unverified(self, user_id: UserId) -> None:
        """The provider proved who owns the email, so a password set on the unverified account is dropped.

        Someone else may have registered the address first, waiting for its owner.
        """
        await self.users.forget_password(user_id)
        await self.users.set_verified(user_id)


class OtpService:
    def __init__(self, otps: OtpRepository, mailer: Mailer, templates: EmailTemplates, product_name: str) -> None:
        self.otps = otps
        self.mailer = mailer
        self.templates = templates
        self.product_name = product_name
        self.generator = OtpGenerator()

    async def send_verification(self, user_id: UserId, to_email: str, language: str) -> None:
        latest = await self.otps.find_latest(user_id, OtpPurpose.EMAIL_VERIFY)
        if latest is not None:
            elapsed = (datetime.now(UTC) - latest.created_at.replace(tzinfo=UTC)).total_seconds()
            if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
                raise OtpCooldownError()
        await self.otps.delete_for_user(user_id, OtpPurpose.EMAIL_VERIFY)
        code = self.generator.generate()
        await self.otps.create(user_id, OtpPurpose.EMAIL_VERIFY, code)
        subject, html = self.templates.verification(code, language)
        await self.mailer.send(to_email, subject, html)

    async def send_password_reset(self, user_id: UserId, to_email: str, language: str) -> None:
        """Send a new code at most once per cooldown, since each code brings its own attempts.

        A request too soon is ignored silently: an error would reveal that the account exists.
        """
        latest = await self.otps.find_latest(user_id, OtpPurpose.PASSWORD_RESET)
        if latest is not None:
            elapsed = (datetime.now(UTC) - latest.created_at.replace(tzinfo=UTC)).total_seconds()
            if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
                return
        await self.otps.delete_for_user(user_id, OtpPurpose.PASSWORD_RESET)
        code = self.generator.generate()
        await self.otps.create(user_id, OtpPurpose.PASSWORD_RESET, code)
        subject, html = self.templates.password_reset(code, language)
        await self.mailer.send(to_email, subject, html)

    async def consume(self, user_id: UserId, purpose: OtpPurpose, code: str) -> None:
        """Spend an attempt before comparing, and compare in constant time."""
        otp = await self.otps.find_valid(user_id, purpose)
        if otp is None or not await self.otps.claim_attempt(otp.id):
            raise InvalidOtpError()
        if not hmac.compare_digest(otp.code, code):
            raise InvalidOtpError()
        await self.otps.delete_for_user(user_id, purpose)


class AccountService:
    def __init__(
        self, users: UserRepository, sessions: SessionRepository, membership: MembershipPort, mfa: MfaRepository
    ) -> None:
        self.users = users
        self.sessions = sessions
        self.membership = membership
        self.mfa = mfa

    async def delete_account(self, user_id: uuid.UUID) -> None:
        orphaned = await self.membership.sole_owner_org_ids(user_id)
        if orphaned:
            raise SoleAdminError(orphaned)
        async with UnitOfWork.atomic():
            removed = await self.membership.remove_user_everywhere(user_id)
            await self.sessions.delete_for_user(user_id)
            await self.mfa.delete_for_user(user_id)
            await self.users.delete(user_id)
        await self.membership.announce_removed(removed)
