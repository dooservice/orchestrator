from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import secrets

from dooservice_kernel.throttle import TooManyAttemptsError
from tortoise.exceptions import IntegrityError
from tortoise.expressions import F, Q

from .constants import (
    LAST_SEEN_RESOLUTION_SECONDS,
    OTP_MAX_ATTEMPTS,
    OTP_TTL_SECONDS,
    SESSION_IDLE_TIMEOUT_SECONDS,
    SESSION_TOKEN_BYTES,
    THROTTLE_WINDOW_SECONDS,
)
from .domain import MfaFactor, OAuthAccount, Otp, OtpPurpose, Session, SessionId, Tour, User, UserId
from .errors import EmailTakenError, UserNotFoundError
from .models import (
    AttemptModel,
    AuthFailureModel,
    MfaFactorModel,
    MfaRecoveryCodeModel,
    OAuthAccountModel,
    OtpModel,
    SessionModel,
    UserModel,
)


class UserRepository:
    async def touch(self, user_id: UserId, stale_before: datetime) -> None:
        """Conditional in SQL, so concurrent workers cannot race into two writes.

        `stale_before` bounds how coarse last-seen may be, avoiding a write per request.
        """
        await UserModel.filter(
            Q(id=user_id) & (Q(last_seen_at__isnull=True) | Q(last_seen_at__lt=stale_before))
        ).update(last_seen_at=datetime.now(UTC))

    async def create(
        self,
        email: str,
        display_name: str,
        avatar_url: str | None,
        password_hash: str | None,
        is_verified: bool = True,
    ) -> User:
        try:
            model = await UserModel.create(
                email=email,
                display_name=display_name,
                avatar_url=avatar_url,
                password_hash=password_hash,
                is_verified=is_verified,
            )
        except IntegrityError as error:
            raise EmailTakenError(email) from error
        return model.to_struct()

    async def get(self, user_id: UserId) -> User:
        model = await UserModel.get_or_none(id=user_id)
        if model is None:
            raise UserNotFoundError(str(user_id))
        return model.to_struct()

    async def list_by_ids(self, user_ids: list[UserId]) -> list[User]:
        if not user_ids:
            return []
        return [model.to_struct() for model in await UserModel.filter(id__in=user_ids)]

    async def find_by_email(self, email: str) -> User | None:
        model = await UserModel.get_or_none(email=email)
        return model.to_struct() if model else None

    async def password_hash(self, user_id: UserId) -> str | None:
        model = await UserModel.get_or_none(id=user_id)
        if model is None:
            raise UserNotFoundError(str(user_id))
        return model.password_hash

    async def update_profile(self, user_id: UserId, display_name: str, avatar_url: str | None) -> User:
        updated = await UserModel.filter(id=user_id).update(display_name=display_name, avatar_url=avatar_url)
        if updated == 0:
            raise UserNotFoundError(str(user_id))
        return await self.get(user_id)

    async def set_language(self, user_id: UserId, language: str) -> User:
        await UserModel.filter(id=user_id).update(language=language.lower()[:8] or "en")
        return await self.get(user_id)

    async def finish_tour(self, user_id: UserId, tour: Tour = Tour.PLATFORM) -> User:
        """Store the first finish date per tour and never overwrite it.

        The date tells who saw an old version of a reworked tour. One JSON column holds
        every tour so a new one needs no migration.
        """
        model = await UserModel.get_or_none(id=user_id)
        if model is None:
            raise UserNotFoundError(str(user_id))
        finished = dict(model.finished_tours or {})
        finished.setdefault(str(tour), datetime.now(UTC).isoformat())
        model.finished_tours = finished
        await model.save(update_fields=["finished_tours"])
        return model.to_struct()

    async def set_verified(self, user_id: UserId) -> None:
        await UserModel.filter(id=user_id).update(is_verified=True)

    async def set_password(self, user_id: UserId, password_hash: str) -> None:
        updated = await UserModel.filter(id=user_id).update(password_hash=password_hash)
        if updated == 0:
            raise UserNotFoundError(str(user_id))

    async def forget_password(self, user_id: UserId) -> None:
        await UserModel.filter(id=user_id).update(password_hash=None)

    async def delete(self, user_id: UserId) -> None:
        deleted = await UserModel.filter(id=user_id).delete()
        if deleted == 0:
            raise UserNotFoundError(str(user_id))


class OAuthAccountRepository:
    async def find(self, provider: str, provider_user_id: str) -> OAuthAccount | None:
        model = await OAuthAccountModel.get_or_none(provider=provider, provider_user_id=provider_user_id)
        return model.to_struct() if model else None

    async def create(self, user_id: UserId, provider: str, provider_user_id: str, email: str) -> OAuthAccount:
        model = await OAuthAccountModel.create(
            user_id=user_id, provider=provider, provider_user_id=provider_user_id, email=email
        )
        return model.to_struct()


class SessionTokens:
    @staticmethod
    def new() -> str:
        return secrets.token_urlsafe(SESSION_TOKEN_BYTES)

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class SessionRepository:
    async def prune(self) -> int:
        """Sessions past their end, or not used for longer than the idle timeout."""
        now = datetime.now(UTC)
        idle_before = now - timedelta(seconds=SESSION_IDLE_TIMEOUT_SECONDS)
        expired = await SessionModel.filter(expires_at__lt=now).delete()
        idle = await SessionModel.filter(
            Q(last_seen_at__lt=idle_before) | (Q(last_seen_at__isnull=True) & Q(created_at__lt=idle_before))
        ).delete()
        return expired + idle

    async def create(
        self,
        user_id: UserId,
        ttl_seconds: int,
        user_agent: str | None = None,
        second_factor_done: bool = False,
    ) -> tuple[Session, str]:
        """Return the session and the raw token, which only the cookie ever holds."""
        token = SessionTokens.new()
        expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
        model = await SessionModel.create(
            user_id=user_id,
            token_hash=SessionTokens.digest(token),
            expires_at=expires_at,
            user_agent=user_agent,
            second_factor_done=second_factor_done,
        )
        return model.to_struct(), token

    async def find_valid(self, token: str) -> Session | None:
        """The session, unless it ended or sat unused past the idle timeout. Its last use is
        written at most once per `LAST_SEEN_RESOLUTION_SECONDS`."""
        model = await SessionModel.get_or_none(token_hash=SessionTokens.digest(token))
        if model is None:
            return None
        now = datetime.now(UTC)
        idle = (now - (model.last_seen_at or model.created_at)).total_seconds()
        if model.expires_at < now or idle > SESSION_IDLE_TIMEOUT_SECONDS:
            await model.delete()
            return None
        if model.last_seen_at is None or idle > LAST_SEEN_RESOLUTION_SECONDS:
            model.last_seen_at = now
            await model.save(update_fields=["last_seen_at"])
        return model.to_struct()

    async def list_for_user(self, user_id: UserId) -> list[Session]:
        """Fully signed-in sessions only: one waiting for a code opens nothing yet."""
        models = await SessionModel.filter(
            user_id=user_id, second_factor_done=True, expires_at__gt=datetime.now(UTC)
        ).order_by("-created_at")
        return [model.to_struct() for model in models]

    async def set_unlocked_until(self, session_id: SessionId, until: datetime | None) -> None:
        await SessionModel.filter(id=session_id).update(unlocked_until=until)

    async def delete(self, token: str) -> None:
        await SessionModel.filter(token_hash=SessionTokens.digest(token)).delete()

    async def delete_by_id(self, session_id: SessionId) -> None:
        await SessionModel.filter(id=session_id).delete()

    async def delete_one_of_user(self, user_id: UserId, session_id: SessionId) -> bool:
        return await SessionModel.filter(id=session_id, user_id=user_id).delete() == 1

    async def delete_for_user(self, user_id: UserId, keep: SessionId | None = None) -> int:
        query = SessionModel.filter(user_id=user_id)
        if keep is not None:
            query = query.exclude(id=keep)
        return await query.delete()


class OtpRepository:
    async def create(self, user_id: UserId, purpose: OtpPurpose, code: str) -> Otp:
        expires_at = datetime.now(UTC) + timedelta(seconds=OTP_TTL_SECONDS)
        model = await OtpModel.create(user_id=user_id, purpose=purpose, code=code, expires_at=expires_at)
        return model.to_struct()

    async def find_latest(self, user_id: UserId, purpose: OtpPurpose) -> Otp | None:
        model = await OtpModel.filter(user_id=user_id, purpose=purpose).order_by("-created_at").first()
        return model.to_struct() if model else None

    async def find_valid(self, user_id: UserId, purpose: OtpPurpose) -> Otp | None:
        model = (
            await OtpModel.filter(
                user_id=user_id,
                purpose=purpose,
                expires_at__gt=datetime.now(UTC),
                attempts__lt=OTP_MAX_ATTEMPTS,
            )
            .order_by("-created_at")
            .first()
        )
        return model.to_struct() if model else None

    async def claim_attempt(self, otp_id: object) -> bool:
        """Spend one attempt unless none are left; True when one was spent.

        A single conditional update, so concurrent requests cannot all pass the limit.
        """
        claimed = await OtpModel.filter(id=otp_id, attempts__lt=OTP_MAX_ATTEMPTS).update(attempts=F("attempts") + 1)
        return claimed == 1

    async def delete_for_user(self, user_id: UserId, purpose: OtpPurpose) -> None:
        await OtpModel.filter(user_id=user_id, purpose=purpose).delete()


class AuthFailureRepository:
    async def add(self, action: str, subject: str, address: str) -> None:
        await AuthFailureModel.create(action=action, subject=subject, address=address)

    async def count(self, action: str, since: datetime, subject: str | None = None, address: str | None = None) -> int:
        query = AuthFailureModel.filter(action=action, created_at__gt=since)
        if subject is not None:
            query = query.filter(subject=subject)
        if address is not None:
            query = query.filter(address=address)
        return await query.count()

    async def clear_pair(self, action: str, subject: str, address: str) -> None:
        await AuthFailureModel.filter(action=action, subject=subject, address=address).delete()

    async def prune(self) -> int:
        """Failures older than the lockout window count for nothing any more."""
        return await AuthFailureModel.filter(
            created_at__lt=datetime.now(UTC) - timedelta(seconds=THROTTLE_WINDOW_SECONDS)
        ).delete()


class MfaRepository:
    async def find(self, user_id: UserId) -> MfaFactor | None:
        model = await MfaFactorModel.get_or_none(user_id=user_id)
        return model.to_struct() if model else None

    async def is_enabled(self, user_id: UserId) -> bool:
        return await MfaFactorModel.filter(
            user_id=user_id, sealed_secret__isnull=False, confirmed_at__isnull=False
        ).exists()

    async def save_pending(self, user_id: UserId, sealed_secret: str) -> None:
        """A new authenticator waiting for its first code; the one in use, if any, stays."""
        updated = await MfaFactorModel.filter(user_id=user_id).update(pending_secret=sealed_secret)
        if updated == 0:
            await MfaFactorModel.create(user_id=user_id, pending_secret=sealed_secret)

    async def confirm(self, user_id: UserId, counter: int) -> bool:
        """The pending authenticator becomes the one in use, and its first code is spent."""
        model = await MfaFactorModel.get_or_none(user_id=user_id, pending_secret__isnull=False)
        if model is None:
            return False
        confirmed = await MfaFactorModel.filter(id=model.id, pending_secret=model.pending_secret).update(
            sealed_secret=model.pending_secret,
            pending_secret=None,
            confirmed_at=datetime.now(UTC),
            last_counter=counter,
        )
        return confirmed == 1

    async def claim_counter(self, user_id: UserId, counter: int) -> bool:
        """Spend a time step, once: a code seen again, or older than the last one used, is
        refused. One conditional update, so two requests with the same code cannot both pass."""
        return await MfaFactorModel.filter(user_id=user_id, last_counter__lt=counter).update(last_counter=counter) == 1

    async def replace_recovery_codes(self, user_id: UserId, code_hashes: list[str]) -> None:
        await MfaRecoveryCodeModel.filter(user_id=user_id).delete()
        await MfaRecoveryCodeModel.bulk_create(
            [MfaRecoveryCodeModel(user_id=user_id, code_hash=code_hash) for code_hash in code_hashes]
        )

    async def claim_recovery_code(self, user_id: UserId, code_hash: str) -> bool:
        claimed = await MfaRecoveryCodeModel.filter(user_id=user_id, code_hash=code_hash, used_at__isnull=True).update(
            used_at=datetime.now(UTC)
        )
        return claimed == 1

    async def recovery_codes_left(self, user_id: UserId) -> int:
        return await MfaRecoveryCodeModel.filter(user_id=user_id, used_at__isnull=True).count()

    async def delete_for_user(self, user_id: UserId) -> None:
        await MfaRecoveryCodeModel.filter(user_id=user_id).delete()
        await MfaFactorModel.filter(user_id=user_id).delete()


class AttemptRepository:
    """`AttemptLimits` on the database: one row per admitted attempt, under a hash of its key."""

    @staticmethod
    def hashed(key: str) -> str:
        return hashlib.sha256(key.encode()).hexdigest()

    async def admit(self, key: str, limit: int, window: float) -> None:
        now = datetime.now(UTC)
        hashed = self.hashed(key)
        if await AttemptModel.filter(key_hash=hashed, created_at__gt=now - timedelta(seconds=window)).count() >= limit:
            raise TooManyAttemptsError()
        await AttemptModel.create(key_hash=hashed, expires_at=now + timedelta(seconds=window))

    async def prune(self) -> int:
        return await AttemptModel.filter(expires_at__lt=datetime.now(UTC)).delete()
