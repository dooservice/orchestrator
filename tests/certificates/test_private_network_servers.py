"""A server behind a VPN, serving HTTPS on names nobody outside can resolve.

What is pinned here: a private server is told its own domain and that its certificate
arrives from outside; naming an environment on it writes no record of ours but is
remembered, because that name is what the certificate has to cover; the order is proved
with a TXT record in our zone and finalised with the signing request the server made,
so no private key is ever part of anything sent; and a server the internet can reach is
left exactly as it was.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import json
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient, MockTransport, Request, Response
import pytest

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.domain import Agent
from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.certificates.background import BackgroundIssuing
from dooservice_orchestrator.modules.certificates.errors import ServerNotPrivateError
from dooservice_orchestrator.modules.certificates.repository import (
    AcmeAccountRepository,
    AgentCertificateRepository,
)
from dooservice_orchestrator.modules.certificates.service import CertificateService
from dooservice_orchestrator.modules.certificates.sweeper import CertificateSweeper
from dooservice_orchestrator.modules.domains.config import PlatformDomainConfig
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.domains.ports import PlatformDomainsPort
from dooservice_orchestrator.modules.domains.repository import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.service import NullPlatformDomains, PlatformDomains
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.resources.capacity import AgentCapacity
from dooservice_orchestrator.testing.factories import AGENT_NATS_KEY, Factory
from dooservice_orchestrator.testing.fakes import FakeTransport, FakeUsage

DOMAIN = "northwind.interno.dooservice.sh"
DIRECTORY = "https://acme.test/directory"


class FakeDns:
    """The platform's zone, as far as a challenge is concerned."""

    def __init__(self) -> None:
        self.records: dict[str, set[str]] = {}
        self.removed: list[tuple[str, str]] = []

    async def add_text_record(self, fqdn: str, value: str) -> None:
        self.records.setdefault(fqdn, set()).add(value)

    async def remove_text_record(self, fqdn: str, value: str) -> None:
        self.records.get(fqdn, set()).discard(value)
        self.removed.append((fqdn, value))

    def __post_init__(self) -> None:
        pass

    async def ensure_record(self, fqdn: str, target: str) -> None:
        self.published: dict[str, str]
        self.published = getattr(self, "published", {})
        self.published[fqdn] = target

    async def remove_record(self, fqdn: str) -> None:
        self.retired = [*getattr(self, "retired", []), fqdn]

    async def close(self) -> None:
        pass


AUTHORITY_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SERVER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def sign(csr_pem: str, days: int = 90) -> str:
    """What a certificate authority does: sign the request, and nothing else."""
    request = x509.load_pem_x509_csr(csr_pem.encode())
    authority = AUTHORITY_KEY
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Authority")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(request.subject)
        .issuer_name(name)
        .public_key(request.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(minutes=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=days))
        .sign(authority, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode()


class FakeAuthority:
    """An ACME server that answers the way Let's Encrypt does, over a mock transport."""

    def __init__(self, days: int = 90, dns: FakeDns | None = None) -> None:
        self.days = days
        self.dns = dns
        self.asked: dict[str, int] = {}
        self.orders: dict[str, dict] = {}
        self.finalized: list[str] = []
        self.seen_payloads: list[str] = []

    def transport(self) -> MockTransport:
        return MockTransport(self.handle)

    def handle(self, request: Request) -> Response:
        path = request.url.path
        if "resolve" in path or "dns-query" in path:
            name = request.url.params.get("name", "")
            values = self.dns.records.get(name, set()) if self.dns else set()
            return Response(200, json={"Answer": [{"data": f'"{value}"'} for value in values]})
        if request.method == "GET" and path.endswith("/directory"):
            return Response(
                200,
                json={
                    "newNonce": "https://acme.test/nonce",
                    "newAccount": "https://acme.test/account",
                    "newOrder": "https://acme.test/order",
                },
            )
        if request.method == "HEAD":
            return Response(200, headers={"Replay-Nonce": "nonce-1"})
        self.seen_payloads.append(request.content.decode())
        headers = {"Replay-Nonce": "nonce-2"}
        if path == "/account":
            return Response(201, json={"status": "valid"}, headers={**headers, "Location": "https://acme.test/acct/1"})
        if path == "/order":
            identifiers = json.loads(self.payload(request))["identifiers"]
            self.orders["1"] = {
                "status": "pending",
                "identifiers": identifiers,
                "authorizations": [f"https://acme.test/authz/{index}" for index, _ in enumerate(identifiers)],
                "finalize": "https://acme.test/finalize/1",
            }
            return Response(
                201,
                json=self.orders["1"],
                headers={**headers, "Location": "https://acme.test/orders/1"},
            )
        if path.startswith("/authz/"):
            index = int(path.rsplit("/", 1)[1])
            identifier = self.orders["1"]["identifiers"][index]
            self.asked[path] = self.asked.get(path, 0) + 1
            return Response(
                200,
                json={
                    "status": "pending" if self.asked[path] == 1 else "valid",
                    "identifier": identifier,
                    "challenges": [
                        {"type": "dns-01", "token": f"token-{index}", "url": f"https://acme.test/chall/{index}"}
                    ],
                },
                headers=headers,
            )
        if path.startswith("/chall/"):
            return Response(200, json={"status": "valid"}, headers=headers)
        if path.startswith("/finalize/"):
            self.finalized.append(self.payload(request))
            self.orders["1"]["status"] = "valid"
            self.orders["1"]["certificate"] = "https://acme.test/cert/1"
            return Response(200, json=self.orders["1"], headers=headers)
        if path.startswith("/orders/"):
            return Response(200, json=self.orders["1"], headers=headers)
        if path.startswith("/cert/"):
            csr = base64.urlsafe_b64decode(json.loads(self.finalized[-1])["csr"] + "==")
            request_pem = x509.load_der_x509_csr(csr).public_bytes(serialization.Encoding.PEM).decode()
            return Response(200, text=sign(request_pem, self.days), headers=headers)
        raise AssertionError(f"the authority was asked something unexpected: {path}")

    @staticmethod
    def payload(request: Request) -> str:
        body = json.loads(request.content)["payload"]
        return base64.urlsafe_b64decode(body + "==").decode()


def signing_request(domains: list[str]) -> str:
    key = SERVER_KEY
    return (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domains[0])]))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name) for name in domains]), critical=False)
        .sign(key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
        .decode()
    )


async def nothing(seconds: float) -> None:
    """Waiting for DNS to propagate is what makes this slow in life and pointless in a test."""


def service(
    fake_transport: FakeTransport, dns: FakeDns, authority: FakeAuthority, secret: str = "secret"
) -> CertificateService:
    return CertificateService(
        fake_transport,
        AcmeAccountRepository(TokenCipher(secret)),
        AgentCertificateRepository(),
        dns,
        "soporte@example.com",
        client_factory=lambda: AsyncClient(transport=authority.transport(), base_url="https://acme.test"),
        sleep=nothing,
    )


async def private_server(factory: Factory, fake_transport: FakeTransport):
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    agent = await factory.agent(owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(
        ownership="dedicated",
        owner_org_id=organization.id,
        network="private",
        local_domain="interno.dooservice.sh",
    )
    fake_transport.replies["proxy.certificate_request"] = {"csr": signing_request([DOMAIN])}
    fake_transport.replies["proxy.certificate"] = {"ok": True}
    fake_transport.replies["proxy.configure"] = {"base_domain": "interno.dooservice.sh"}
    return owner, organization, await AgentRepository().get(agent.id)


class TestClaimingAPrivateServer:
    """The installer says it on the way in, and the answer has to say where the
    certificates come from: it is the only thing the server reads before its proxy
    starts, and a machine on an office network left answering HTTP-01 asks Let's
    Encrypt to reach an address nobody outside can resolve."""

    async def enroll(self, client: AsyncClient, factory: Factory, app: FastAPI, private: bool):
        user = await factory.signed_in_user("owner@example.com")
        org = await factory.org(user)
        issued = await client.post(f"/api/v2/orgs/{org.id}/agent-tokens", json={"label": "portatil"})
        app.state.config.put(
            PlatformDomainConfig(
                base_domain="dooservice.sh",
                acme_email="ops@example.com",
            )
        )
        return await client.post(
            "/api/v2/agents/enroll",
            json={
                "token": issued.json()["token"],
                "agent_id": "portatil",
                "public_key": AGENT_NATS_KEY,
                "private": private,
            },
        )

    async def test_it_is_told_its_certificate_arrives_from_outside(
        self, app: FastAPI, client: AsyncClient, factory: Factory
    ) -> None:
        response = await self.enroll(client, factory, app, private=True)

        assert response.status_code == 200, response.text
        assert response.json()["proxy"]["tls_mode"] == "supplied"

    async def test_it_is_given_a_domain_of_its_own(self, app: FastAPI, client: AsyncClient, factory: Factory) -> None:
        """The installer cannot ask, and the platform's own domain is not an option:
        it would publish, to everybody, an address only one office network reaches."""
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                FakeDns(),
            ),
        )
        response = await self.enroll(client, factory, app, private=True)

        assert response.status_code == 200, response.text
        agent = await AgentRepository().get(uuid.UUID(response.json()["agent_pk"]))
        assert agent.local_domain == "portatil.dooservice.sh"
        assert response.json()["proxy"]["base_domain"] == "portatil.dooservice.sh"

    async def test_a_server_the_internet_can_reach_still_answers_the_challenge(
        self, app: FastAPI, client: AsyncClient, factory: Factory
    ) -> None:
        response = await self.enroll(client, factory, app, private=False)

        assert response.status_code == 200, response.text
        assert response.json()["proxy"]["tls_mode"] == "acme_http"


class TestMarkingAServerPrivate:
    async def test_it_is_told_its_own_domain_and_where_its_certificate_comes_from(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id)
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {"base_domain": "interno.dooservice.sh"}

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "private", "local_domain": "interno.dooservice.sh"},
        )

        assert response.status_code == 200, response.text
        assert response.json()["network"] == "private"
        sent = [call for call in fake_transport.requests if call[1] == "proxy.configure"][-1][2]
        assert sent["base_domain"] == "interno.dooservice.sh"
        assert sent["tls_mode"] == "supplied"

    async def test_a_viewer_cannot(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id)
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        viewer = await factory.signed_in_user("visor@example.com")
        await factory.org_member(organization, viewer, OrgRole.VIEWER)

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "private", "local_domain": "interno.dooservice.sh"},
        )

        assert response.status_code == 403


class TestItsAddressStaysInside:
    async def test_marking_it_private_takes_down_its_own_name_and_moves_what_it_hosts(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id, server_ip="172.16.22.54")
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {"base_domain": "interno.dooservice.sh"}
        dns = FakeDns()
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                dns,
            ),
        )
        await PublishedHostnameRepository.save(
            owner_kind=HostnameOwner.AGENT,
            owner_id=agent.agent_id,
            label=agent.agent_id,
            fqdn=f"{agent.agent_id}.dooservice.sh",
            target="172.16.22.54",
            agent_pk=agent.id,
        )
        await PublishedHostnameRepository.save(
            owner_kind=HostnameOwner.ENVIRONMENT,
            owner_id="asistencia",
            label="asistencia",
            fqdn="asistencia.dooservice.sh",
            target="172.16.22.54",
            agent_pk=agent.id,
        )

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "private", "local_domain": "interno"},
        )

        assert response.status_code == 200, response.text
        assert await PublishedHostnameRepository.fqdns_for_agent(agent.id) == [
            "*.interno.dooservice.sh",
            "asistencia.interno.dooservice.sh",
        ]
        assert dns.retired == [f"{agent.agent_id}.dooservice.sh", "asistencia.dooservice.sh"]
        assert dns.published == {
            "asistencia.interno.dooservice.sh": "172.16.22.54",
            "*.interno.dooservice.sh": "172.16.22.54",
        }

    async def test_a_private_server_left_blank_is_named_after_itself(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        """Nobody is stopped at a field they cannot fill. What a private server cannot
        do is share the platform's domain, and the server already has a name."""
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id, server_ip="172.16.22.54")
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {"base_domain": ""}
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                FakeDns(),
            ),
        )

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "private", "local_domain": "  "},
        )

        assert response.status_code == 200, response.text
        assert response.json()["local_domain"] == f"{agent.agent_id}.dooservice.sh"

    async def test_two_servers_cannot_answer_under_one_domain(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        """The record of a name points at one address, so the second server to publish
        would take the first one's instances with it."""
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        first = await factory.agent(owner_org_id=organization.id, name="uno", server_ip="172.16.22.54")
        second = await factory.agent(owner_org_id=organization.id, name="dos", server_ip="172.16.22.55")
        for agent in (first, second):
            await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {"base_domain": "interno.dooservice.sh"}
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                FakeDns(),
            ),
        )
        taken = {"network": "private", "local_domain": "interno"}

        assert (
            await client.put(f"/api/v2/agents/{first.id}/network?org_id={organization.id}", json=taken)
        ).status_code == 200
        response = await client.put(f"/api/v2/agents/{second.id}/network?org_id={organization.id}", json=taken)

        assert response.status_code == 409, response.text
        assert response.json()["code"] == "server_domain_taken"


class TestTheDomainIsAlwaysOurs:
    """One name is typed and the platform's domain is added to it.

    So there is no name a form could send that would leave a server outside the zone
    we write records in, and a name that is not a name is refused instead of quietly
    turned into one.
    """

    async def setup_server(self, app: FastAPI, factory: Factory, fake_transport: FakeTransport):
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id, server_ip="203.0.113.9")
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {}
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                FakeDns(),
            ),
        )
        return organization, agent

    @pytest.mark.parametrize("entry", ["northwind", "  Northwind "])
    async def test_the_platform_domain_is_added_to_the_name(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport, entry: str
    ) -> None:
        organization, agent = await self.setup_server(app, factory, fake_transport)

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "public", "local_domain": entry},
        )

        assert response.status_code == 200, response.text
        assert response.json()["local_domain"] == "northwind.dooservice.sh"

    @pytest.mark.parametrize(
        "entry", ["northwind.demo", "northwind.dooservice.sh", "northwind,demo", "apu corp", "apu_corp", "-northwind"]
    )
    async def test_a_name_that_is_not_a_name_is_refused(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport, entry: str
    ) -> None:
        organization, agent = await self.setup_server(app, factory, fake_transport)

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "private", "local_domain": entry},
        )

        assert response.status_code == 400, response.text
        assert response.json()["code"] == "instance_name_invalid"
        assert (await AgentRepository().get(agent.id)).local_domain == ""


class TestAPublicServerMayHaveItsOwnDomain:
    async def test_it_keeps_the_platform_domain_when_the_field_is_left_empty(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id, server_ip="203.0.113.9")
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {}

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "public", "local_domain": ""},
        )

        assert response.status_code == 200, response.text
        assert response.json()["local_domain"] == ""

    async def test_giving_it_a_domain_renames_what_it_already_answers_for(
        self, app: FastAPI, client: AsyncClient, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id, server_ip="203.0.113.9")
        await AgentModel.filter(id=agent.id).update(ownership="dedicated", owner_org_id=organization.id)
        fake_transport.replies["proxy.configure"] = {}
        dns = FakeDns()
        Ports.of(app).replace(
            PlatformDomainsPort,
            PlatformDomains(
                PlatformDomainConfig(base_domain="dooservice.sh"),
                dns,
            ),
        )
        await PublishedHostnameRepository.save(
            owner_kind=HostnameOwner.ENVIRONMENT,
            owner_id="asistencia",
            label="asistencia",
            fqdn="asistencia.dooservice.sh",
            target="203.0.113.9",
            agent_pk=agent.id,
        )

        response = await client.put(
            f"/api/v2/agents/{agent.id}/network?org_id={organization.id}",
            json={"network": "public", "local_domain": "northwind"},
        )

        assert response.status_code == 200, response.text
        assert await PublishedHostnameRepository.fqdns_for_agent(agent.id) == [
            "*.northwind.dooservice.sh",
            "asistencia.northwind.dooservice.sh",
        ]
        assert dns.published["asistencia.northwind.dooservice.sh"] == "203.0.113.9"
        assert dns.retired == ["asistencia.dooservice.sh"]

    async def test_its_heartbeat_takes_down_the_server_name_and_publishes_only_environments(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        published: list[tuple[str, str]] = []

        retracted: list[str] = []

        class Recording(NullPlatformDomains):
            async def publish(
                self,
                label: str,
                target: str,
                owner_kind: HostnameOwner,
                owner_id: str,
                project_id: uuid.UUID | None = None,
                agent_pk: uuid.UUID | None = None,
                suffix: str = "",
            ) -> str:
                published.append((label, suffix))
                await dns.ensure_record(f"{label}.{suffix}", target)
                return f"{label}.{suffix}"

            async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str:
                retracted.append(owner_id)
                return ""

        listener = HeartbeatListener(fake_transport, AgentRepository(), FakeUsage(), Recording(), room=AgentCapacity())

        await listener.point_records_at(agent)

        assert published == [("*", agent.domain_suffix)]
        assert retracted == [agent.agent_id]
        assert dns.published == {f"*.{agent.domain_suffix}": agent.server_ip}


class TestNamingItsEnvironments:
    """Every path that names an environment has to know the server's own domain.

    There are two: a project's production environment is named when the project is
    created, and every other environment when it is provisioned. Missing one leaves
    instances answering under the platform's domain on a server nobody can reach.
    """

    async def test_a_production_environment_takes_the_servers_domain(self, app: FastAPI) -> None:
        dns = FakeDns()
        domains = PlatformDomains(PlatformDomainConfig(base_domain="dooservice.sh"), dns)
        agent_pk = uuid.uuid4()

        fqdn = await domains.publish(
            "hr-attendance",
            "172.16.22.54",
            HostnameOwner.ENVIRONMENT,
            str(uuid.uuid4()),
            agent_pk=agent_pk,
            suffix="northwind.dooservice.sh",
        )

        assert fqdn == "hr-attendance.northwind.dooservice.sh"
        assert dns.published == {"hr-attendance.northwind.dooservice.sh": "172.16.22.54"}

    async def test_a_name_left_under_the_platform_domain_is_moved_on_the_next_heartbeat(self, app: FastAPI) -> None:
        dns = FakeDns()
        domains = PlatformDomains(PlatformDomainConfig(base_domain="dooservice.sh"), dns)
        agent_pk = uuid.uuid4()
        await domains.publish(
            "hr-attendance",
            "172.16.22.54",
            HostnameOwner.ENVIRONMENT,
            "e1",
            agent_pk=agent_pk,
        )

        moved = await domains.republish_for_agent(agent_pk, "172.16.22.54", suffix="northwind.dooservice.sh")

        assert moved == ["hr-attendance.northwind.dooservice.sh"]
        assert dns.retired == ["hr-attendance.dooservice.sh"]


class TestWhenACertificateIsAskedFor:
    """Both paths that name an environment have to ask for one.

    A name that exists with no certificate behind it is a browser warning on a server
    the customer was told would have none, and the two paths are easy to fix one at a
    time and then forget.
    """

    async def test_creating_a_project_asks_for_one(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        asked: list[str] = []

        class Recording:
            async def ensure_for(self, agent: Agent, domains: list[str]) -> None:
                asked.append(agent.agent_id)

        issuing = BackgroundIssuing(Recording())

        issuing.start(agent)
        for task in list(issuing.running):
            await task

        assert asked == [agent.agent_id]

    async def test_a_public_server_is_not_asked_about(self, app: FastAPI, factory: Factory) -> None:
        issuing = BackgroundIssuing(None)

        issuing.start(await AgentRepository().get((await factory.agent()).id))

        assert issuing.running == set()


class TestIssuing:
    async def test_the_name_is_proved_over_dns_and_the_key_never_travels(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        authority = FakeAuthority(dns=dns)

        issued = await service(fake_transport, dns, authority).ensure_for(agent, [DOMAIN])

        assert issued is not None
        assert issued.domains == [DOMAIN]
        assert issued.expires_at is not None
        assert issued.expires_at > datetime.now(UTC)
        assert dns.removed == [(f"_acme-challenge.{DOMAIN}", dns.removed[0][1])]
        delivered = [call for call in fake_transport.requests if call[1] == "proxy.certificate"][-1][2]
        assert "BEGIN CERTIFICATE" in delivered["certificate"]
        assert "PRIVATE KEY" not in json.dumps(fake_transport.requests, default=str)

    async def test_a_second_call_with_the_same_names_does_not_order_again(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        authority = FakeAuthority(dns=dns)
        certificates = service(fake_transport, dns, authority)

        first = await certificates.ensure_for(agent, [DOMAIN])
        again = await certificates.ensure_for(agent, [DOMAIN])

        assert first is not None
        assert again is not None
        assert first.issued_at == again.issued_at
        assert len(authority.finalized) == 1

    async def test_a_new_environment_adds_its_name_to_the_certificate(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        authority = FakeAuthority(dns=dns)
        certificates = service(fake_transport, dns, authority)
        await certificates.ensure_for(agent, [DOMAIN])
        second = "northwind-development-ab12.interno.dooservice.sh"
        fake_transport.replies["proxy.certificate_request"] = {"csr": signing_request([DOMAIN, second])}

        issued = await certificates.ensure_for(agent, [second, DOMAIN])

        assert issued is not None
        assert issued.domains == sorted([DOMAIN, second])
        assert len(authority.finalized) == 2

    async def test_a_reachable_server_is_refused(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        owner = await factory.signed_in_user("owner@example.com")
        organization = await factory.org(owner)
        agent = await factory.agent(owner_org_id=organization.id)
        public = await AgentRepository().get(agent.id)

        with pytest.raises(ServerNotPrivateError):
            await service(fake_transport, FakeDns(), FakeAuthority()).issue(public, [DOMAIN])


class TestWaitingForDns:
    """The authority is told to look only once the record can be seen.

    Letting it check early is how an order dies: one failed check and the
    authorization is invalid for good, so the wait belongs on this side.
    """

    async def test_the_challenge_is_not_triggered_before_the_record_is_visible(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        blind = FakeDns()
        authority = FakeAuthority(dns=None)

        with pytest.raises(Exception, match="did not carry the challenge value"):
            await service(fake_transport, blind, authority).issue(agent, [DOMAIN])

        assert not [path for path in authority.seen_payloads if "chall" in path]
        assert blind.removed, "the record it wrote is taken down even when the order fails"


class TestRenewal:
    async def test_a_certificate_running_out_is_replaced(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        certificates = service(fake_transport, dns, FakeAuthority(days=10, dns=dns))
        await certificates.ensure_for(agent, [DOMAIN])
        await PublishedHostnameRepository.save(
            owner_kind=HostnameOwner.ENVIRONMENT,
            owner_id=str(uuid.uuid4()),
            label="northwind",
            fqdn=DOMAIN,
            target="172.16.22.54",
            project_id=None,
            agent_pk=agent.id,
        )
        sweeper = CertificateSweeper(certificates, AgentRepository(), PublishedHostnameRepository())

        renewed = await sweeper.sweep()

        assert renewed == 1

    async def test_one_with_time_left_is_left_alone(
        self, app: FastAPI, factory: Factory, fake_transport: FakeTransport
    ) -> None:
        _, _, agent = await private_server(factory, fake_transport)
        dns = FakeDns()
        certificates = service(fake_transport, dns, FakeAuthority(days=90, dns=dns))
        await certificates.ensure_for(agent, [DOMAIN])
        await PublishedHostnameRepository.save(
            owner_kind=HostnameOwner.ENVIRONMENT,
            owner_id=str(uuid.uuid4()),
            label="northwind",
            fqdn=DOMAIN,
            target="172.16.22.54",
            project_id=None,
            agent_pk=agent.id,
        )
        sweeper = CertificateSweeper(certificates, AgentRepository(), PublishedHostnameRepository())

        assert await sweeper.sweep() == 0
