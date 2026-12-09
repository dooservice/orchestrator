"""The DNS credential must never leave this process.

This is the whole point of moving the domain up to the orchestrator, so it is worth
a test that fails loudly rather than a comment nobody reads. The token used to sit
in a TOML file and a SQLite row on every customer's server, and in the environment
of a container running there.

Every assertion below encodes one way it could quietly get out again: a field added
to the payload agents receive, a field added to the enrollment reply, or an endpoint
that reads the config straight back out.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from fastapi import FastAPI
from httpx import AsyncClient
import msgspec
import pytest

from dooservice_models import CloudflareToken
from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership
from dooservice_orchestrator.modules.domains.config import PlatformDnsConfig, PlatformDomainConfig
from dooservice_orchestrator.modules.domains.delivery import ProxyConfigDelivery
from dooservice_orchestrator.modules.domains.errors import (
    DnsCredentialMissingError,
    DnsProviderNotSupportedError,
)
from dooservice_orchestrator.modules.domains.service import DnsProviderFactory, PlatformDomains
from dooservice_orchestrator.testing.factories import AGENT_NATS_KEY, Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_protocol import EnvironmentMode

SECRET = "cf-token-that-must-not-travel"


def platform_config() -> PlatformDomainConfig:
    return PlatformDomainConfig(
        base_domain="clientes.example.com",
        acme_email="ops@example.com",
        dns=PlatformDnsConfig(provider="cloudflare_token", cloudflare_api_token=SECRET),
    )


def an_agent() -> Agent:
    return Agent(
        id=uuid.uuid4(),
        agent_id="vps-1",
        name="vps-1",
        ownership=AgentOwnership.DEDICATED,
        owner_org_id=uuid.uuid4(),
        region="eu",
        server_ip="203.0.113.10",
        registered_at=datetime.now(UTC),
        last_seen=datetime.now(UTC),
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


def test_the_payload_an_agent_receives_carries_no_credential() -> None:
    """What goes over NATS. Encoded, not inspected field by field: a credential
    smuggled into a nested struct would pass a field check and fail this one."""
    delivery = ProxyConfigDelivery(platform_config(), transport=FakeTransport())
    encoded = msgspec.json.encode(delivery.payload_for(an_agent())).decode()

    assert SECRET not in encoded
    assert "cloudflare" not in encoded.lower()
    assert "clientes.example.com" in encoded


async def test_the_enrollment_reply_carries_no_credential(
    app: FastAPI, client: AsyncClient, factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other channel: the one HTTP call a server with no NATS identity can make.

    It has to carry the domain — a fresh machine has nowhere else to learn it before
    its proxy starts — which is exactly why it is worth checking what else it carries.
    """
    user = await factory.signed_in_user("owner@example.com")
    org = await factory.org(user)
    issued = await client.post(f"/api/v2/orgs/{org.id}/agent-tokens", json={"label": "vps-madrid"})
    token = issued.json()["token"]

    monkeypatch.setitem(app.state.config.sections, PlatformDomainConfig, platform_config())
    response = await client.post(
        "/api/v2/agents/enroll", json={"token": token, "agent_id": "vps-1", "public_key": AGENT_NATS_KEY}
    )

    assert response.status_code == 200
    assert SECRET not in response.text
    assert response.json()["proxy"]["base_domain"] == "clientes.example.com"


async def test_no_endpoint_reads_the_credential_back(client: AsyncClient, factory: Factory) -> None:
    """The domain is readable; the thing that writes into its zone is not."""
    await factory.signed_in_user("owner@example.com")
    response = await client.get("/api/v2/platform-domain")

    assert response.status_code == 200
    assert SECRET not in response.text
    assert "token" not in response.json()


def test_a_provider_is_built_from_the_config() -> None:
    provider = DnsProviderFactory.build(platform_config().dns)
    assert isinstance(provider, CloudflareToken)
    assert provider.api_token == SECRET


def test_no_provider_configured_is_not_an_error() -> None:
    assert DnsProviderFactory.build(PlatformDnsConfig()) is None


def test_a_provider_without_its_credential_is_refused_at_boot() -> None:
    """Rather than at the first certificate, on a machine nobody is watching."""
    with pytest.raises(DnsCredentialMissingError):
        DnsProviderFactory.build(PlatformDnsConfig(provider="cloudflare_token"))


def test_a_provider_that_cannot_write_records_is_refused() -> None:
    """Ten providers were configurable and eight of them raised NotImplementedError at
    the first record. Refusing here is the difference between a boot error someone
    reads and a provision that fails for reasons nobody can see."""
    with pytest.raises(DnsProviderNotSupportedError):
        DnsProviderFactory.build(PlatformDnsConfig(provider="route53"))


def test_the_hostname_matches_the_name_the_agent_gives_the_environment() -> None:
    """Both sides derive it, so both have to agree — the certificate is requested for
    one and the record exists for the other otherwise."""
    domains = PlatformDomains.from_config(platform_config())
    environment_id = uuid.UUID("0123456789abcdef0123456789abcdef")

    assert domains.environment_name("ventas", EnvironmentMode.DEVELOPMENT, environment_id) == "ventas-development-0123"
    assert domains.environment_name("ventas", EnvironmentMode.PRODUCTION, environment_id) == "ventas"
