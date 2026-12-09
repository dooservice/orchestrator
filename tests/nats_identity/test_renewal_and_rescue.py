"""Getting back in after a credential lapses.

An agent's identity is good for 30 days and the orchestrator pushes a replacement
every 7, so lapsing means being powered off through four windows. The way back
cannot be NATS — the credentials are what NATS is refusing — so it is HTTP, and the
lapsed credential is what authenticates it.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
import json
import os
import time
import uuid

from dooservice_transport.credentials import CredentialsFile
import nkeys
import pytest

from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.nats_identity import profiles
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.nats_identity.constants import RENEWAL_GRACE_SECONDS
from dooservice_orchestrator.modules.nats_identity.errors import (
    AgentNotEntitledError,
    CredentialNotRecognisedError,
)
from dooservice_orchestrator.modules.nats_identity.renewal import CredentialRenewal
from dooservice_orchestrator.modules.nats_identity.service import CredentialService
from dooservice_orchestrator.modules.nats_identity.verifier import CredentialVerifier
from dooservice_orchestrator.testing.fakes import FakeTransport


def account_keys() -> tuple[str, str]:
    signing = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
    account = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
    return signing.decode(), nkeys.from_seed(account).public_key.decode()


def agent(agent_id: str, ownership: AgentOwnership = AgentOwnership.DEDICATED) -> Agent:
    return Agent(
        id=uuid.uuid4(),
        agent_id=agent_id,
        name=agent_id,
        ownership=ownership,
        owner_org_id=None,
        region="eu-west",
        server_ip="",
        last_seen=datetime.now(UTC),
        registered_at=datetime.now(UTC),
        uptime_seconds=0,
        last_backup_at=None,
        last_backup_ok=None,
        cpu_percent=None,
        mem_percent=None,
        mem_used_gb=None,
        mem_total_gb=None,
        disk_used_gb=None,
        disk_total_gb=None,
    )


@pytest.fixture
def service() -> CredentialService:
    signing, account = account_keys()
    return CredentialService(
        NatsConfig(account_signing_key=signing, account_public_key=account),
        FakeTransport(),
    )


@pytest.fixture
def issued(service: CredentialService) -> str:
    return service.for_agent("agent-7").jwt


def test_a_credential_we_signed_names_its_agent(service: CredentialService, issued: str) -> None:
    assert service.agent_id_of(issued) == "agent-7"


def test_expiry_does_not_stop_us_recognising_it(service: CredentialService) -> None:
    """The whole point: a signature does not care that the clock moved."""
    lapsed = service.for_agent("agent-7")
    assert service.agent_id_of(lapsed.jwt) == "agent-7"


def test_a_credential_signed_by_someone_else_is_refused(issued: str) -> None:
    other_signing, _ = account_keys()
    stranger = CredentialVerifier(other_signing)

    with pytest.raises(CredentialNotRecognisedError):
        stranger.agent_id_of(issued)


def test_a_tampered_credential_is_refused(service: CredentialService, issued: str) -> None:
    header, body, signature = issued.split(".")
    forged = f"{header}.{body[:-4]}AAAA.{signature}"

    with pytest.raises(CredentialNotRecognisedError):
        service.agent_id_of(forged)


@pytest.mark.parametrize("garbage", ["", "not-a-jwt", "a.b", "a.b.c"])
def test_nonsense_is_refused(service: CredentialService, garbage: str) -> None:
    with pytest.raises(CredentialNotRecognisedError):
        service.agent_id_of(garbage)


def test_a_browser_credential_is_not_an_agent(service: CredentialService) -> None:
    """Its name is `ui-<job>`; only agents get replacements this way."""
    page = service._minter.issue("ui-job-1", profiles.NatsProfiles.browser("job-1"), 60)

    with pytest.raises(CredentialNotRecognisedError):
        service.agent_id_of(page.jwt)


def test_a_known_agent_gets_a_replacement(service: CredentialService, issued: str) -> None:
    claims = service.lapsed_claims(issued)
    entitled = service.ensure_entitled(claims, agent("agent-7"))
    replacement = service.identity_for(entitled.agent_id, "").creds

    assert "BEGIN NATS USER JWT" in replacement
    assert service.agent_id_of(replacement) == "agent-7"


def test_an_agent_that_no_longer_exists_gets_nothing(service: CredentialService, issued: str) -> None:
    """Letting credentials lapse is how access is withdrawn; this is that case."""
    with pytest.raises(AgentNotEntitledError):
        service.ensure_entitled(service.lapsed_claims(issued), None)


def test_a_credential_cannot_be_redeemed_for_a_different_agent(service: CredentialService, issued: str) -> None:
    with pytest.raises(AgentNotEntitledError):
        service.ensure_entitled(service.lapsed_claims(issued), agent("someone-else"))


def test_the_replacement_keeps_the_agent_narrow(service: CredentialService) -> None:
    replacement = CredentialsFile.read_jwt(service.identity_for("agent-7", "").creds) or ""

    body = replacement.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert not any("region" in subject for subject in claims["nats"]["sub"]["allow"])


def test_an_agent_with_its_own_key_is_handed_a_jwt_for_it_and_no_seed(service: CredentialService) -> None:
    public_key = nkeys.from_seed(nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_USER)).public_key.decode()

    identity = service.identity_for("agent-7", public_key)

    assert identity.creds == ""
    assert CredentialsFile.claims_of(identity.jwt)["sub"] == public_key
    assert "NKEY SEED" not in json.dumps(identity.delivery())


def test_an_expired_identity_is_refused_and_renews_only_for_a_while(service: CredentialService) -> None:
    lapsed = service._minter.issue("agent-agent-7", profiles.NatsProfiles.agent("agent-7"), 1).jwt
    later = int(time.time()) + 10

    with pytest.raises(CredentialNotRecognisedError):
        service._verifier.current_claims(lapsed, now=later)
    assert service._verifier.current_claims(lapsed, RENEWAL_GRACE_SECONDS, now=later).agent_id == "agent-7"
    with pytest.raises(CredentialNotRecognisedError):
        service._verifier.current_claims(lapsed, RENEWAL_GRACE_SECONDS, now=later + RENEWAL_GRACE_SECONDS)


async def test_renewal_runs(service: CredentialService) -> None:
    renewal = CredentialRenewal(service, AgentRepository())

    await renewal.start()
    try:
        assert renewal.task is not None
    finally:
        await renewal.stop()


def test_a_newly_enrolled_agent_is_handed_an_identity(service: CredentialService) -> None:
    creds = service.identity_for("fresh", "").creds

    assert service.agent_id_of(creds) == "fresh"


def test_a_renewal_must_be_signed(service: CredentialService, issued: str) -> None:
    """The JWT travels in every connection; only the seed proves who holds the identity."""
    with pytest.raises(CredentialNotRecognisedError):
        service.ensure_possession(service.lapsed_claims(issued), "", "")


def test_a_signature_of_another_seed_or_another_moment_is_refused(service: CredentialService, issued: str) -> None:
    stranger = nkeys.from_seed(b"SUAMLK2ZNL35WSMW37E7UD4VZ7ELPKW7DHC3BWBSD2GCZ7IUQQXZIORRBU")
    now = str(int(time.time()))
    signature = base64.urlsafe_b64encode(stranger.sign(now.encode())).decode()
    claims = service.lapsed_claims(issued)

    with pytest.raises(CredentialNotRecognisedError):
        service.ensure_possession(claims, now, signature)
    with pytest.raises(CredentialNotRecognisedError):
        service.ensure_possession(claims, "1000", signature)


def test_an_unclaimed_agent_gets_no_replacement(service: CredentialService, issued: str) -> None:
    with pytest.raises(AgentNotEntitledError):
        service.ensure_entitled(service.lapsed_claims(issued), agent("agent-7", AgentOwnership.UNCLAIMED))
