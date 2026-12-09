"""Stored credentials move from the session secret to the master key without being lost."""

from __future__ import annotations

import os

import pytest

from dooservice_orchestrator.credentials.rewrap import Rewrap
from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.connect.keys import ConnectKeys
from dooservice_orchestrator.modules.github.models import GitHubOAuthTokenModel
from dooservice_orchestrator.modules.github.repository import GitHubTokenRepository
from dooservice_orchestrator.testing.factories import Factory

MASTER = os.urandom(32)


def test_a_value_from_before_the_master_key_is_still_read() -> None:
    old = TokenCipher("a-session-secret").encrypt("token")

    assert TokenCipher("a-session-secret", MASTER).decrypt(old) == "token"


def test_with_a_master_key_the_session_secret_no_longer_matters() -> None:
    sealed = TokenCipher("a-session-secret", MASTER).encrypt("token")

    assert sealed.startswith(TokenCipher.MASTER_PREFIX)
    assert TokenCipher("a-rotated-secret", MASTER).decrypt(sealed) == "token"


def test_a_master_value_without_the_master_key_is_refused() -> None:
    sealed = TokenCipher("a-session-secret", MASTER).encrypt("token")

    with pytest.raises(ValueError, match="no master key configured"):
        TokenCipher("a-session-secret").decrypt(sealed)


def test_connect_keys_follow_the_master_key() -> None:
    assert ConnectKeys(MASTER).public != ConnectKeys("a-session-secret").public


async def test_rewrap_moves_stored_values_and_only_when_applied(client, factory: Factory) -> None:
    user = await factory.user("owner@example.com")
    await GitHubTokenRepository(TokenCipher("a-session-secret")).save(user.id, "gho_x", "repo", 1, "octocat", "")
    cipher = TokenCipher("a-session-secret", MASTER)

    dry = await Rewrap(cipher).run(apply=False)
    row = await GitHubOAuthTokenModel.get(user_id=user.id)
    assert dry.moved["github_oauth_tokens.access_token"] == 1
    assert row.access_token.startswith("v1:")

    await Rewrap(cipher).run(apply=True)
    row = await GitHubOAuthTokenModel.get(user_id=user.id)
    assert row.access_token.startswith(TokenCipher.MASTER_PREFIX)
    assert TokenCipher("a-rotated-secret", MASTER).decrypt(row.access_token) == "gho_x"
    assert (await Rewrap(cipher).run(apply=False)).moved["github_oauth_tokens.access_token"] == 0
