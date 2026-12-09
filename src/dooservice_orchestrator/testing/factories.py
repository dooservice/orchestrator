from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import AsyncClient
import nkeys

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.domain import Agent, AgentOwnership
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.identity.constants import MFA_UNLOCK_SECONDS, SESSION_COOKIE_NAME
from dooservice_orchestrator.modules.identity.domain import User
from dooservice_orchestrator.modules.identity.repository import MfaRepository, SessionRepository, UserRepository
from dooservice_orchestrator.modules.identity.totp import Totp
from dooservice_orchestrator.modules.orgs.domain import Organization, OrgRole, ProjectScope
from dooservice_orchestrator.modules.orgs.ports import NothingToClose
from dooservice_orchestrator.modules.orgs.repository import (
    OrganizationRepository,
    OrgMemberProjectRepository,
    OrgMemberRepository,
)
from dooservice_orchestrator.modules.orgs.service import OrgService
from dooservice_orchestrator.modules.projects.models import ProjectAgentModel
from dooservice_orchestrator.modules.resources.models import UsageCurrentModel
from dooservice_orchestrator.modules.resources.service import ProjectResources

from .fakes import FakeOrgResources

#: A server's public NATS key, as every enrollment now has to send one.
AGENT_NATS_KEY = nkeys.from_seed(nkeys.encode_seed(bytes(32), nkeys.PREFIX_BYTE_USER)).public_key.decode()


class Factory:
    """Seeds users, sessions and memberships directly through the repositories,
    so tests exercise routes without replaying the whole signup flow each time."""

    def __init__(self, app: FastAPI, client: AsyncClient) -> None:
        self.app = app
        self.client = client
        self.users = UserRepository()
        self.sessions = SessionRepository()
        self.org_members = OrgMemberRepository()
        self.member_projects = OrgMemberProjectRepository()
        self.orgs = OrgService(
            OrganizationRepository(),
            self.org_members,
            self.member_projects,
            self.users,
            FakeOrgResources(),
            NothingToClose(),
        )

    async def user(self, email: str, display_name: str = "") -> User:
        return await self.users.create(
            email=email,
            display_name=display_name or email.split("@", maxsplit=1)[0],
            avatar_url=None,
            password_hash=None,
        )

    async def enroll(self, user: User) -> str:
        """An authenticator in use for this person; the secret comes back so a test can
        compute the codes it shows."""
        secret = Totp.new_secret()
        factors = MfaRepository()
        await factors.save_pending(user.id, TokenCipher.of(Ports.of(self.app).get(Config)).encrypt(secret))
        await factors.confirm(user.id, 0)
        return secret

    async def sign_in(self, user: User, *, second_factor_done: bool = True, unlocked: bool = True) -> None:
        """By default a session past its second factor and unlocked for sensitive actions, so
        tests about something else need not walk through two-factor authentication."""
        session, token = await self.sessions.create(user.id, ttl_seconds=3600, second_factor_done=second_factor_done)
        if unlocked:
            await self.sessions.set_unlocked_until(
                session.id, datetime.now(UTC) + timedelta(seconds=MFA_UNLOCK_SECONDS)
            )
        signed = self.app.state.cookie_signer.sign(token)
        self.client.cookies.set(SESSION_COOKIE_NAME, signed)

    async def signed_in_user(self, email: str) -> User:
        user = await self.user(email)
        await self.sign_in(user)
        return user

    async def agent(
        self,
        region: str = "eu",
        online: bool = True,
        name: str = "test-agent",
        ownership: AgentOwnership = AgentOwnership.DEDICATED,
        owner_org_id: uuid.UUID | None = None,
        server_ip: str = "203.0.113.10",
        mem_percent: float | None = None,
        mem_used_gb: float | None = None,
        mem_total_gb: float | None = None,
        disk_used_gb: float | None = None,
        disk_total_gb: float | None = None,
        sealing_key: str = "",
        agent_version: str = "1.125.0",
    ) -> AgentModel:
        """A server somebody brought, which is the only kind there is. Pass
        `owner_org_id` when a route has to find it through the organization, and
        `ownership` to seed one nobody has claimed yet.

        `online` is not stored — it is `last_seen` against the clock. An agent asked
        for offline is one that reported two hours ago, which is what an offline agent
        actually looks like; `last_seen=None` would be one that has never reported,
        and those are told apart on purpose.
        """
        return await AgentModel.create(
            agent_id=f"agent-{uuid.uuid4().hex[:8]}",
            name=name,
            region=region,
            last_seen=datetime.now(UTC) - (timedelta() if online else timedelta(hours=2)),
            ownership=str(ownership),
            owner_org_id=owner_org_id,
            server_ip=server_ip,
            mem_percent=mem_percent,
            mem_used_gb=mem_used_gb,
            mem_total_gb=mem_total_gb,
            disk_used_gb=disk_used_gb,
            disk_total_gb=disk_total_gb,
            sealing_key=sealing_key,
            agent_version=agent_version,
        )

    async def usage(
        self,
        agent: AgentModel,
        project: ProjectAgentModel,
        organization: Organization,
        *,
        workers: int = 1,
        mode: str = "production",
        runtime_state: str = "running",
        db_bytes: int = 0,
    ) -> UsageCurrentModel:
        """One environment as its agent last reported it — which is where both the
        storage breakdown and a server's committed memory come from."""
        return await UsageCurrentModel.create(
            environment_id=uuid.uuid4(),
            org_id=organization.id,
            agent_id=agent.id,
            project_id=project.project_id,
            workers=workers,
            mode=mode,
            runtime_state=runtime_state,
            db_bytes=db_bytes,
            received_at=datetime.now(UTC),
        )

    @staticmethod
    def fake_agent(**telemetry: float | None) -> Agent:
        """An agent struct without a database, for scoring in isolation."""
        return Agent(
            id=uuid.uuid4(),
            agent_id="scored",
            name="scored",
            region="eu",
            server_ip="",
            registered_at=datetime.now(UTC),
            last_seen=datetime.now(UTC),
            uptime_seconds=0,
            last_backup_at=None,
            last_backup_ok=None,
            cpu_percent=None,
            mem_percent=telemetry.get("mem_percent"),
            mem_used_gb=None,
            mem_total_gb=None,
            disk_used_gb=telemetry.get("disk_used_gb"),
            disk_total_gb=telemetry.get("disk_total_gb"),
            ownership=AgentOwnership.DEDICATED,
            owner_org_id=None,
        )

    async def org(self, owner: User, name: str = "acme") -> Organization:
        return await self.orgs.create(owner.id, name)

    async def personal_org(self, owner: User) -> Organization:
        return await self.orgs.ensure_personal(owner.id)

    async def org_member(self, org: Organization, user: User, role: OrgRole = OrgRole.VIEWER) -> None:
        await self.org_members.add(org.id, user.id, role)

    async def scoped_to(self, org: Organization, user: User, *project_ids: uuid.UUID) -> None:
        """Narrows a member to named projects, which is what a scope is."""
        await self.org_members.set_role(
            org.id, user.id, (await self.org_members.get(org.id, user.id)).role, ProjectScope.SELECTED
        )
        await self.member_projects.set_for_member(org.id, user.id, list(project_ids))

    async def project(
        self,
        owner: User,
        agent: AgentModel,
        name: str = "demo",
        locked: bool = False,
        org_id: uuid.UUID | None = None,
        production_workers: int = 1,
        repo_full_name: str = "",
    ) -> ProjectAgentModel:
        """Every project belongs to an organization. Left unsaid, it belongs to the
        owner's own — which is what the API does when a request omits one."""
        if org_id is None:
            org_id = (await self.orgs.ensure_personal(owner.id)).id
        mapping = await ProjectAgentModel.create(
            project_id=uuid.uuid4(),
            agent_id=agent.id,
            project_name=name,
            odoo_version="19.0",
            region=agent.region,
            user_id=owner.id,
            locked=locked,
            org_id=org_id,
            has_repository=bool(repo_full_name),
            repo_full_name=repo_full_name or None,
        )
        await ProjectResources().create(mapping.project_id, production_workers)
        return mapping
