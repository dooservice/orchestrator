"""An agent's HTTP request is believed only from the key on file for it, signed now.

The JWT travels in every NATS connection, so a copy of it is not who is asking: an agent
that holds its own key must sign each request with it, the key must be the one recorded
for it, and the JWT must not have expired.
"""

from __future__ import annotations

import os
from pathlib import Path
import time

from dooservice_transport.request_signature import RequestSignature
from dooservice_transport.user_key import UserKey
from fastapi import Request
import nkeys
import pytest

from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.nats_identity import profiles
from dooservice_orchestrator.modules.nats_identity.agent_requests import AgentRequests
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.nats_identity.errors import CredentialNotRecognisedError
from dooservice_orchestrator.modules.nats_identity.service import CredentialService
from dooservice_orchestrator.testing.fakes import FakeTransport

from .test_renewal_and_rescue import account_keys, agent

PATH = "/api/v2/agents/backup-storage/downloads"
BODY = b'{"backup_id":"b1"}'


class OneAgent:
    def __init__(self, known: Agent) -> None:
        self.known = known

    async def find_by_agent_id(self, agent_id: str) -> Agent | None:
        return self.known if agent_id == self.known.agent_id else None


class SignedRequest:
    @staticmethod
    def of(headers: dict[str, str], body: bytes = BODY) -> Request:
        async def receive() -> dict:
            return {"type": "http.request", "body": body, "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "path": PATH,
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
            "query_string": b"",
        }
        return Request(scope, receive)


@pytest.fixture
def service() -> CredentialService:
    signing, account = account_keys()
    return CredentialService(NatsConfig(account_signing_key=signing, account_public_key=account), FakeTransport())


@pytest.fixture
def key(tmp_path: Path) -> UserKey:
    own = UserKey(tmp_path / "nats.seed")
    own.ensure()
    return own


def keyed(public_key: str) -> Agent:
    holder = agent("agent-7")
    holder.nats_public_key = public_key
    return holder


def signed_by(key: UserKey) -> dict[str, str]:
    return RequestSignature.headers(key.seed(), "POST", PATH, BODY, int(time.time()))


async def test_its_own_key_signing_now_is_believed(service: CredentialService, key: UserKey) -> None:
    jwt = service.identity_for("agent-7", key.public_key()).jwt
    requests = AgentRequests(service, OneAgent(keyed(key.public_key())))

    found = await requests.agent_of(SignedRequest.of(signed_by(key)), jwt)

    assert found is not None
    assert found.agent_id == "agent-7"


async def test_a_jwt_for_a_key_it_no_longer_holds_is_refused(service: CredentialService, key: UserKey) -> None:
    """A copy of the identity before a renewal or a reinstall opens nothing any more."""
    old = UserKey(key.seed_path.with_name("old.seed"))
    old.ensure()
    requests = AgentRequests(service, OneAgent(keyed(key.public_key())))

    with pytest.raises(CredentialNotRecognisedError):
        await requests.agent_of(SignedRequest.of(signed_by(old)), service.identity_for("agent-7", old.public_key()).jwt)


async def test_its_jwt_without_its_signature_is_refused(service: CredentialService, key: UserKey) -> None:
    jwt = service.identity_for("agent-7", key.public_key()).jwt
    requests = AgentRequests(service, OneAgent(keyed(key.public_key())))

    with pytest.raises(CredentialNotRecognisedError):
        await requests.agent_of(SignedRequest.of({}), jwt)
    with pytest.raises(CredentialNotRecognisedError):
        await requests.agent_of(SignedRequest.of(signed_by(key), body=b'{"backup_id":"b2"}'), jwt)


async def test_an_expired_jwt_is_refused(
    service: CredentialService, key: UserKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    jwt, expires_at = service._minter.issue_for_key(
        "agent-agent-7", key.public_key(), profiles.NatsProfiles.agent("agent-7"), 1
    )
    requests = AgentRequests(service, OneAgent(keyed(key.public_key())))
    monkeypatch.setattr(time, "time", lambda: expires_at + 10)

    with pytest.raises(CredentialNotRecognisedError):
        await requests.agent_of(SignedRequest.of(signed_by(key)), jwt)


async def test_an_agent_without_its_own_key_is_still_believed_on_its_jwt(service: CredentialService) -> None:
    requests = AgentRequests(service, OneAgent(agent("agent-7")))

    found = await requests.agent_of(SignedRequest.of({}), service.for_agent("agent-7").jwt)

    assert found is not None


async def test_a_removed_agent_is_nobody(service: CredentialService) -> None:
    seed = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_USER)
    requests = AgentRequests(service, OneAgent(agent("someone-else")))
    jwt = service.identity_for("agent-7", nkeys.from_seed(seed).public_key.decode()).jwt

    assert await requests.agent_of(SignedRequest.of({}), jwt) is None
