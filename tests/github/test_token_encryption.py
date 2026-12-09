"""A stored GitHub token is not readable in the database.

It cannot be hashed — we replay it to GitHub — so the property to pin is that the
column holds ciphertext while every caller above the repository keeps getting a token
it can use.
"""

from __future__ import annotations

import uuid

import nacl.exceptions
import pytest

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.github.models import GitHubOAuthTokenModel
from dooservice_orchestrator.modules.github.repository import GitHubTokenRepository
from dooservice_orchestrator.testing.factories import Factory

CIPHER = TokenCipher("a-test-secret")

TOKEN = "gho_secret_value"
OLD_TOKEN = "gho_from_before"


async def stored(user_id: uuid.UUID) -> str:
    """The raw column, read without going through the repository."""
    model = await GitHubOAuthTokenModel.filter(user_id=user_id).first()
    assert model is not None
    return model.access_token


async def test_the_column_never_holds_the_token(client, factory: Factory) -> None:
    user = await factory.user("owner@example.com")
    repository = GitHubTokenRepository(CIPHER)

    await repository.save(user.id, TOKEN, "repo", 1, "octocat", "")

    assert TOKEN not in await stored(user.id)
    assert (await stored(user.id)).startswith("v1:")


async def test_callers_still_get_something_they_can_send_to_github(client, factory: Factory) -> None:
    """The point of encrypting rather than hashing. Fifteen call sites replay this
    token; none of them should know it was ever sealed."""
    user = await factory.user("owner@example.com")
    repository = GitHubTokenRepository(CIPHER)
    saved = await repository.save(user.id, TOKEN, "repo", 1, "octocat", "")

    found = await repository.find(user.id)

    assert saved.access_token == TOKEN
    assert found is not None
    assert found.access_token == TOKEN


async def test_a_token_written_before_encryption_still_works(client, factory: Factory) -> None:
    """What makes the rollout safe: the column holds both while the migration works
    through it, and an untagged value is recognisable as one that predates this."""
    user = await factory.user("owner@example.com")
    await GitHubTokenRepository().save(user.id, OLD_TOKEN, "repo", 1, "octocat", "")

    found = await GitHubTokenRepository(CIPHER).find(user.id)

    assert found is not None
    assert found.access_token == OLD_TOKEN


async def test_the_wrong_key_fails_loudly(client, factory: Factory) -> None:
    """Rotating the session secret orphans stored tokens. Better an error than a
    value that is not the token, which reaches GitHub and comes back as a permission
    problem nobody can trace."""
    user = await factory.user("owner@example.com")
    await GitHubTokenRepository(CIPHER).save(user.id, TOKEN, "repo", 1, "octocat", "")

    with pytest.raises(nacl.exceptions.CryptoError):
        await GitHubTokenRepository(TokenCipher("a-different-secret")).find(user.id)
