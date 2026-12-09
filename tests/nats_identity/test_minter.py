"""The shape of a minted JWT.

A NATS server accepts or rejects these on signature and claim structure alone, so
these tests pin both. The end-to-end check that a real server honours them lives
in test_server_enforces_profiles.py.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

import nkeys
import pytest

from dooservice_orchestrator.modules.nats_identity import (
    CredentialMinter,
    NatsIdentityNotConfiguredError,
    profiles,
)


@pytest.fixture
def account() -> tuple[str, str]:
    """A throwaway account signing key and the account it speaks for."""
    signing_seed = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
    account_seed = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
    return signing_seed.decode(), nkeys.from_seed(account_seed).public_key.decode()


@pytest.fixture
def minter(account: tuple[str, str]) -> CredentialMinter:
    signing_key, account_public = account
    return CredentialMinter(signing_key, account_public)


def decode_part(part: str) -> dict[str, Any]:
    padded = part + "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


def split(jwt: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    header, body, signature = jwt.split(".")
    return decode_part(header), decode_part(body), signature


def test_the_header_names_the_algorithm_nats_expects(minter: CredentialMinter) -> None:
    header, _, _ = split(minter.issue("x", profiles.NatsProfiles.browser("j"), 60).jwt)

    assert header == {"typ": "JWT", "alg": "ed25519-nkey"}


def test_the_signature_verifies_against_the_signing_key(minter: CredentialMinter, account: tuple[str, str]) -> None:
    jwt = minter.issue("x", profiles.NatsProfiles.browser("j"), 60).jwt
    header, body, signature = jwt.split(".")
    keypair = nkeys.from_seed(account[0].encode())

    padded = signature + "=" * (-len(signature) % 4)
    keypair.verify(f"{header}.{body}".encode(), base64.urlsafe_b64decode(padded))


def test_the_subject_is_the_user_key_and_the_issuer_is_the_signing_key(
    minter: CredentialMinter, account: tuple[str, str]
) -> None:
    credentials = minter.issue("agent-7", profiles.NatsProfiles.agent("agent-7"), 60)
    _, claims, _ = split(credentials.jwt)

    assert claims["sub"] == credentials.public_key
    assert claims["sub"].startswith("U")
    assert claims["iss"] == nkeys.from_seed(account[0].encode()).public_key.decode()


def test_the_claim_names_the_account_the_signing_key_speaks_for(
    minter: CredentialMinter, account: tuple[str, str]
) -> None:
    """Without `issuer_account` the server cannot place a signing-key-signed user."""
    _, claims, _ = split(minter.issue("x", profiles.NatsProfiles.browser("j"), 60).jwt)

    assert claims["nats"]["issuer_account"] == account[1]
    assert claims["nats"]["type"] == "user"
    assert claims["nats"]["version"] == 2


def test_permissions_land_in_the_claim(minter: CredentialMinter) -> None:
    _, claims, _ = split(minter.issue("ui", profiles.NatsProfiles.browser("job-9"), 60).jwt)

    assert claims["nats"]["sub"]["allow"] == ["results.job-9.>"]
    assert claims["nats"]["pub"]["deny"] == [">"]


def test_credentials_expire(minter: CredentialMinter) -> None:
    credentials = minter.issue("x", profiles.NatsProfiles.browser("j"), ttl_seconds=900)
    _, claims, _ = split(credentials.jwt)

    assert claims["exp"] - claims["iat"] == 900
    assert credentials.expires_at == claims["exp"]
    assert claims["exp"] > int(time.time())


def test_every_identity_is_a_fresh_keypair(minter: CredentialMinter) -> None:
    first = minter.issue("x", profiles.NatsProfiles.browser("j"), 60)
    second = minter.issue("x", profiles.NatsProfiles.browser("j"), 60)

    assert first.public_key != second.public_key
    assert first.seed != second.seed


def test_the_creds_file_carries_both_halves(minter: CredentialMinter) -> None:
    credentials = minter.issue("x", profiles.NatsProfiles.browser("j"), 60)
    rendered = credentials.to_creds_file()

    assert "-----BEGIN NATS USER JWT-----" in rendered
    assert credentials.jwt in rendered
    assert "-----BEGIN USER NKEY SEED-----" in rendered
    assert credentials.seed in rendered


def test_an_unconfigured_minter_refuses_to_exist() -> None:
    """Better than minting JWTs nothing will accept."""
    with pytest.raises(NatsIdentityNotConfiguredError):
        CredentialMinter("", "ACCOUNT")
    with pytest.raises(NatsIdentityNotConfiguredError):
        CredentialMinter("SEED", "")
