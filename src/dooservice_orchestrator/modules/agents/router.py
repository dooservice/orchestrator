from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import uuid

from dooservice_kernel.dependencies import AppConfig
from dooservice_kernel.events import Events
from dooservice_kernel.ports import Ports
from fastapi import APIRouter, Query, Request

from dooservice_models import TlsMode
from dooservice_orchestrator.modules.audit.domain import Actor, AuditAction, AuditScope, Subject, SubjectKind
from dooservice_orchestrator.modules.audit.ports import AuditTrailDep
from dooservice_orchestrator.modules.bus.api import AppTransport
from dooservice_orchestrator.modules.domains.api import (
    PlatformDomainConfig,
    PlatformDomainsDep,
    ProxyConfigDeliveryDep,
    ServerWildcard,
)
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.identity.api import CurrentUserId
from dooservice_orchestrator.modules.jobs.api import JobDispatcherDep, JobRepository
from dooservice_orchestrator.modules.nats_identity.api import CredentialServiceDep
from dooservice_orchestrator.modules.orgs.api import OrgAdminAccess, OrgMemberAccess, OrgServiceDep
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_protocol.jobs import JobKind

from .constants import METRICS_MAX_HOURS
from .dependencies import (
    AgentDirectoryDep,
    AgentReleasesDep,
    AgentRepositoryDep,
    AgentSettingsDeliveryDep,
    EnrollmentServiceDep,
    EnrollmentTokenRepositoryDep,
)
from .domain import ServerNetwork
from .errors import ServerDomainTakenError
from .events import AgentDeleted
from .history import MetricsHistory
from .releases.platform_schemas import EarlyUpdatesRequest, FreeSpaceRequest, FreeSpaceResponse
from .releases.update_requests import UpdateRequests
from .schemas import (
    AgentMetricResponse,
    AgentProxyConfig,
    AgentResponse,
    AgentUpdateResponse,
    CreateEnrollmentTokenRequest,
    EnrollAgentRequest,
    EnrollAgentResponse,
    EnrollmentTokenResponse,
    IssuedEnrollmentTokenResponse,
    PlacementOptionsResponse,
    ServerNetworkRequest,
    StatusReply,
)

log = logging.getLogger(__name__)


class AgentsController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["agents"])
        self.router.add_api_route(
            "/placement-options", self.placement_options, methods=["GET"], response_model=PlacementOptionsResponse
        )
        self.router.add_api_route("/agents", self.list_agents, methods=["GET"], response_model=list[AgentResponse])
        self.router.add_api_route(
            "/agents/{agent_pk:uuid}", self.get_agent, methods=["GET"], response_model=AgentResponse
        )
        self.router.add_api_route(
            "/agents/{agent_pk}", self.delete_agent, methods=["DELETE"], response_model=StatusReply
        )
        self.router.add_api_route(
            "/agents/{agent_pk:uuid}/metrics", self.metrics, methods=["GET"], response_model=list[AgentMetricResponse]
        )
        self.router.add_api_route(
            "/agents/{agent_pk}/network", self.set_network, methods=["PUT"], response_model=AgentResponse
        )
        self.router.add_api_route(
            "/agents/{agent_pk}/update", self.update_agent, methods=["POST"], response_model=AgentUpdateResponse
        )
        self.router.add_api_route(
            "/agents/{agent_pk}/early-updates", self.set_early_updates, methods=["PUT"], response_model=AgentResponse
        )
        self.router.add_api_route(
            "/agents/{agent_pk}/gitd/free-space", self.free_space, methods=["POST"], response_model=FreeSpaceResponse
        )

    async def placement_options(
        self,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        orgs: OrgServiceDep,
        releases: AgentReleasesDep,
        org_id: uuid.UUID,
    ) -> PlacementOptionsResponse:
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        agents = await directory.placement_options(access.org_id)
        return PlacementOptionsResponse(agents=[AgentResponse.of(agent, releases) for agent in agents])

    async def list_agents(
        self,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        orgs: OrgServiceDep,
        releases: AgentReleasesDep,
        org_id: uuid.UUID,
    ) -> list[AgentResponse]:
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        return [AgentResponse.of(agent, releases) for agent in await directory.list_for_org(access.org_id)]

    async def get_agent(
        self,
        agent_pk: uuid.UUID,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        orgs: OrgServiceDep,
        releases: AgentReleasesDep,
        org_id: uuid.UUID,
    ) -> AgentResponse:
        """One server's page, without listing the whole fleet to find it."""
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        return AgentResponse.of(await directory.find_for_org(agent_pk, access.org_id), releases)

    async def metrics(
        self,
        agent_pk: uuid.UUID,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        orgs: OrgServiceDep,
        org_id: uuid.UUID,
        hours: int = Query(default=24, ge=1, le=METRICS_MAX_HOURS),
    ) -> list[AgentMetricResponse]:
        """The server's load over the last hours, a point every five minutes."""
        access = await orgs.resolve(org_id, user_id, OrgRole.VIEWER)
        agent = await directory.find_for_org(agent_pk, access.org_id)
        since = datetime.now(UTC) - timedelta(hours=hours)
        return [
            AgentMetricResponse(
                at=point.at,
                cpu_percent=point.cpu_percent,
                mem_percent=point.mem_percent,
                mem_used_gb=point.mem_used_gb,
                disk_used_gb=point.disk_used_gb,
            )
            for point in await MetricsHistory.since(agent.id, since)
        ]

    async def set_network(
        self,
        agent_pk: uuid.UUID,
        data: ServerNetworkRequest,
        user_id: CurrentUserId,
        agents: AgentRepositoryDep,
        directory: AgentDirectoryDep,
        domains: PlatformDomainsDep,
        proxy: ProxyConfigDeliveryDep,
        releases: AgentReleasesDep,
    ) -> AgentResponse:
        """A private server always gets a domain of its own: the platform's would resolve
        publicly to an address only its network reaches. Records and proxy settings are
        updated now rather than on the next heartbeat.
        """
        await directory.authorize_settings(agent_pk, user_id)
        domain = domains.instance_domain(data.local_domain)
        if data.network == str(ServerNetwork.PRIVATE) and not domain:
            domain = domains.domain_for_server((await agents.get(agent_pk)).agent_id, await agents.domains_in_use())
        if domain and await agents.domain_taken_by_another(domain, agent_pk):
            raise ServerDomainTakenError(domain)
        agent = await agents.set_network(agent_pk, data.network, domain)
        if agent.private:
            await domains.retract(HostnameOwner.AGENT, agent.agent_id)
        await domains.republish_for_agent(agent.id, agent.server_ip, suffix=agent.domain_suffix)
        await ServerWildcard(domains).keep(agent.agent_id, agent.id, agent.server_ip, agent.domain_suffix)
        await proxy.deliver_to_agent(agent)
        return AgentResponse.of(agent, releases)

    async def update_agent(
        self,
        agent_pk: uuid.UUID,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        releases: AgentReleasesDep,
        dispatcher: JobDispatcherDep,
    ) -> AgentUpdateResponse:
        """The job ends once the agent hands off to its updater; the panel follows the
        version on the heartbeat."""
        agent = await directory.authorize_settings(agent_pk, user_id)
        requests = UpdateRequests(JobRepository(), releases)
        requests.ensure_updatable(agent)
        await requests.ensure_not_asked(agent)
        await requests.ensure_idle(agent)
        job_id = await dispatcher.dispatch(agent.id, agent.agent_id, str(JobKind.AGENT_UPDATE), {}, user_id)
        return AgentUpdateResponse(job_id=job_id, from_version=agent.agent_version, to_version=releases.latest_version)

    async def free_space(
        self,
        agent_pk: uuid.UUID,
        data: FreeSpaceRequest,
        user_id: CurrentUserId,
        directory: AgentDirectoryDep,
        transport: AppTransport,
    ) -> FreeSpaceResponse:
        """Removes repository copies unused for `unused_days` ahead of gitd's own cleanup.
        A copy an environment borrows from is never removed."""
        agent = await directory.authorize_settings(agent_pk, user_id)
        freed = await transport.request_agent(
            agent.agent_id, str(JobKind.GITD_FREE_SPACE), {"unused_days": data.unused_days}, timeout=300
        )
        return FreeSpaceResponse(retired=freed.get("retired", 0), freed_bytes=freed.get("freed_bytes", 0))

    async def set_early_updates(
        self,
        agent_pk: uuid.UUID,
        data: EarlyUpdatesRequest,
        user_id: CurrentUserId,
        agents: AgentRepositoryDep,
        directory: AgentDirectoryDep,
        releases: AgentReleasesDep,
        settings: AgentSettingsDeliveryDep,
    ) -> AgentResponse:
        await directory.authorize_settings(agent_pk, user_id)
        agent = await agents.set_early_updates(agent_pk, data.early_updates)
        try:
            await settings.deliver(agent)
        except Exception:
            log.warning("could not give %s its update settings now; its heartbeat will", agent.agent_id)
        return AgentResponse.of(agent, releases)

    async def delete_agent(
        self,
        agent_pk: uuid.UUID,
        request: Request,
        user_id: CurrentUserId,
        agents: AgentRepositoryDep,
        directory: AgentDirectoryDep,
        domains: PlatformDomainsDep,
        audit: AuditTrailDep,
    ) -> StatusReply:
        agent = await directory.authorize_delete(agent_pk, user_id)
        await agents.delete(agent_pk)
        await domains.retract_agent(agent_pk)
        await Ports.of(request.app).get(Events).publish(AgentDeleted(agent_pk, agent.agent_id))
        await audit.record(
            Actor.user(user_id),
            AuditAction.SERVER_REMOVED,
            Subject(SubjectKind.SERVER, agent.agent_id),
            AuditScope(agent.owner_org_id),
        )
        return StatusReply()


class AgentEnrollmentController:
    """No session: the one-time token in the body is the credential."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/agents", tags=["agents"])
        self.router.add_api_route("/enroll", self.enroll, methods=["POST"], response_model=EnrollAgentResponse)

    async def enroll(
        self,
        data: EnrollAgentRequest,
        enrollment: EnrollmentServiceDep,
        credentials: CredentialServiceDep,
        agents: AgentRepositoryDep,
        config: AppConfig,
        audit: AuditTrailDep,
    ) -> EnrollAgentResponse:
        """The key sent, or none, replaces any previous installation's key as the only one
        its HTTP requests are trusted from."""
        agent = await enrollment.enroll(data.token, data.agent_id, data.private)
        identity = credentials.identity_for(agent.agent_id, data.public_key)
        await agents.record_credentials(agent.id, datetime.now(UTC), data.public_key)
        await audit.record(
            Actor.agent(agent.agent_id),
            AuditAction.SERVER_ENROLLED,
            Subject(SubjectKind.SERVER, agent.agent_id),
            AuditScope(agent.owner_org_id),
            {"private": data.private},
        )
        platform = config.section(PlatformDomainConfig)
        return EnrollAgentResponse(
            agent_pk=agent.id,
            agent_id=agent.agent_id,
            org_id=agent.owner_org_id,
            nats_creds=identity.creds or None,
            nats_jwt=identity.jwt,
            nats_url=identity.nats_url,
            proxy=AgentProxyConfig(
                base_domain=agent.domain_suffix or platform.base_domain,
                secondary_domains=platform.secondary_domains,
                acme_email=platform.acme_email,
                staging=platform.acme_staging,
                dashboard_enabled=platform.dashboard_enabled,
                dashboard_domain=platform.dashboard_domain,
                tls_mode=str(TlsMode.SUPPLIED if agent.private else TlsMode.ACME_HTTP),
            )
            if platform.enabled
            else None,
        )


class EnrollmentTokensController:
    def __init__(self) -> None:
        self.router = APIRouter(prefix="/orgs/{org_id}/agent-tokens", tags=["agents"])
        self.router.add_api_route("", self.list_tokens, methods=["GET"], response_model=list[EnrollmentTokenResponse])
        self.router.add_api_route(
            "", self.create_token, methods=["POST"], status_code=201, response_model=IssuedEnrollmentTokenResponse
        )
        self.router.add_api_route("/{token_id}", self.revoke_token, methods=["DELETE"], response_model=StatusReply)

    async def list_tokens(
        self, access: OrgMemberAccess, tokens: EnrollmentTokenRepositoryDep
    ) -> list[EnrollmentTokenResponse]:
        return [EnrollmentTokenResponse.from_token(token) for token in await tokens.list_for_org(access.org_id)]

    async def create_token(
        self, data: CreateEnrollmentTokenRequest, access: OrgAdminAccess, enrollment: EnrollmentServiceDep
    ) -> IssuedEnrollmentTokenResponse:
        issued = await enrollment.issue(access.org_id, access.user_id, data.label, data.timezone)
        return IssuedEnrollmentTokenResponse(
            **EnrollmentTokenResponse.from_token(issued.record).model_dump(), token=issued.plaintext
        )

    async def revoke_token(
        self, token_id: uuid.UUID, access: OrgAdminAccess, tokens: EnrollmentTokenRepositoryDep
    ) -> StatusReply:
        await tokens.revoke(access.org_id, token_id)
        return StatusReply()
