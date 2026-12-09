from __future__ import annotations

from typing import ClassVar
import uuid

from tortoise import fields
from tortoise.indexes import Index
from tortoise.models import Model

from .domain import MfaFactor, OAuthAccount, Otp, OtpPurpose, Session, User


class UserModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    email = fields.CharField(max_length=255, unique=True)
    display_name = fields.CharField(max_length=255)
    avatar_url = fields.CharField(max_length=512, null=True)
    password_hash = fields.CharField(max_length=255, null=True)
    is_verified = fields.BooleanField(default=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)
    last_seen_at = fields.DatetimeField(null=True)
    finished_tours = fields.JSONField(default=dict, db_default="{}")
    language = fields.CharField(max_length=8, default="en", db_default="en")

    class Meta(Model.Meta):
        table = "users"

    def to_struct(self) -> User:
        return User(
            id=self.id,
            email=self.email,
            display_name=self.display_name,
            avatar_url=self.avatar_url,
            has_password=self.password_hash is not None,
            is_verified=self.is_verified,
            created_at=self.created_at,
            updated_at=self.updated_at,
            last_seen_at=self.last_seen_at,
            finished_tours=self.finished_tours or {},
            language=self.language,
        )


class OAuthAccountModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user: fields.ForeignKeyRelation[UserModel] = fields.ForeignKeyField(
        "models.UserModel", related_name="oauth_accounts", on_delete=fields.CASCADE
    )
    user_id: uuid.UUID
    provider = fields.CharField(max_length=50)
    provider_user_id = fields.CharField(max_length=255)
    email = fields.CharField(max_length=255)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "oauth_accounts"
        unique_together = (("provider", "provider_user_id"),)

    def to_struct(self) -> OAuthAccount:
        return OAuthAccount(
            id=self.id,
            user_id=self.user_id,
            provider=self.provider,
            provider_user_id=self.provider_user_id,
            email=self.email,
            created_at=self.created_at,
        )


class SessionModel(Model):
    """Only the SHA-256 of the cookie's token is stored, so a copy of the database opens no session."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user_id = fields.UUIDField()
    token_hash = fields.CharField(max_length=64, unique=True)
    expires_at = fields.DatetimeField()
    created_at = fields.DatetimeField(auto_now_add=True)
    last_seen_at = fields.DatetimeField(null=True)
    user_agent = fields.CharField(max_length=300, null=True)
    second_factor_done = fields.BooleanField(default=False, db_default=False)
    unlocked_until = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "sessions"
        indexes = (Index(fields=("user_id",)),)

    def to_struct(self) -> Session:
        return Session(
            id=self.id,
            user_id=self.user_id,
            expires_at=self.expires_at,
            created_at=self.created_at,
            last_seen_at=self.last_seen_at,
            user_agent=self.user_agent,
            second_factor_done=self.second_factor_done,
            unlocked_until=self.unlocked_until,
        )


class OtpModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user_id = fields.UUIDField()
    purpose = fields.CharField(max_length=32)
    code = fields.CharField(max_length=6)
    attempts = fields.IntField(default=0)
    expires_at = fields.DatetimeField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "otps"

    def to_struct(self) -> Otp:
        return Otp(
            id=self.id,
            user_id=self.user_id,
            purpose=OtpPurpose(self.purpose),
            code=self.code,
            attempts=self.attempts,
            expires_at=self.expires_at,
            created_at=self.created_at,
        )


class MfaFactorModel(Model):
    """The authenticator secrets are sealed with the master key, never stored readable."""

    sealed_columns: ClassVar[tuple[str, ...]] = ("sealed_secret", "pending_secret")

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user_id = fields.UUIDField(unique=True)
    sealed_secret = fields.TextField(null=True)
    pending_secret = fields.TextField(null=True)
    confirmed_at = fields.DatetimeField(null=True)
    last_counter = fields.BigIntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "mfa_factors"

    def to_struct(self) -> MfaFactor:
        return MfaFactor(
            user_id=self.user_id,
            sealed_secret=self.sealed_secret,
            pending_secret=self.pending_secret,
            confirmed_at=self.confirmed_at,
            last_counter=self.last_counter,
        )


class MfaRecoveryCodeModel(Model):
    """Only the SHA-256 of each code is kept; the codes themselves are shown once."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    user_id = fields.UUIDField(db_index=True)
    code_hash = fields.CharField(max_length=64)
    used_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "mfa_recovery_codes"


class AuthFailureModel(Model):
    """A wrong password or code, kept so a restart or another replica does not hand a
    guesser a fresh allowance."""

    id = fields.BigIntField(primary_key=True)
    action = fields.CharField(max_length=16)
    subject = fields.CharField(max_length=254, db_index=True)
    address = fields.CharField(max_length=45, db_index=True)
    created_at = fields.DatetimeField(auto_now_add=True, db_index=True)

    class Meta(Model.Meta):
        table = "auth_failures"


class AttemptModel(Model):
    """One attempt at something limited, such as sending a code or an invitation, counted by
    every replica alike. The key is hashed: it names an address or an account."""

    id = fields.BigIntField(primary_key=True)
    key_hash = fields.CharField(max_length=64)
    created_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField(db_index=True)

    class Meta(Model.Meta):
        table = "attempts"
        indexes = (Index(fields=("key_hash", "created_at")),)
