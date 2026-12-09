"""Who an account belongs to: an unverified password cannot outlive the email's owner, and a
login takes as long whether the account exists or not."""

from __future__ import annotations

from dooservice_kernel.security import PasswordHasher
import pytest

from dooservice_orchestrator.modules.identity.domain import OAuthUserInfo
from dooservice_orchestrator.modules.identity.errors import InvalidCredentialsError
from dooservice_orchestrator.modules.identity.repository import (
    OAuthAccountRepository,
    SessionRepository,
    UserRepository,
)
from dooservice_orchestrator.modules.identity.service import AuthService


def service() -> AuthService:
    return AuthService(UserRepository(), OAuthAccountRepository(), PasswordHasher(), SessionRepository())


async def test_signing_in_with_google_takes_the_account_from_whoever_registered_it_unverified(client) -> None:
    """Somebody registers the owner's email with a password of their own and waits; when the
    owner signs in with Google, that password stops working."""
    await service().register("ana@example.com", "planted-password", "Ana", allow_signups=True)
    google = OAuthUserInfo("g-1", "ana@example.com", "Ana", None, email_verified=True)

    owner = await service().find_or_create_oauth_user("google", google, allow_signups=True)

    assert (await UserRepository().get(owner.id)).is_verified
    with pytest.raises(InvalidCredentialsError):
        await service().login("ana@example.com", "planted-password")


async def test_an_unknown_email_is_refused_like_a_wrong_password(client) -> None:
    with pytest.raises(InvalidCredentialsError):
        await service().login("nobody@example.com", "whatever-password")
