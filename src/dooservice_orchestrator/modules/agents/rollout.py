"""Rollout health figures for the agent repository's rollout workflow.

Guarded by a token of its own, not a session: it spans organizations. It exposes only
counts and server ids, no names, addresses or customers.
"""

from __future__ import annotations

from datetime import UTC, datetime
import hmac

from fastapi import APIRouter, Header

from dooservice_orchestrator.modules.jobs.api import JobRepository

from .constants import BASELINE, RECENT
from .dependencies import AgentReleasesDep, AgentRepositoryDep
from .domain import Agent
from .errors import RolloutTokenInvalidError
from .releases.platform_schemas import RolloutFigures
from .releases.settings_config import RolloutTokenDep


class RolloutController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["platform"])
        self.router.add_api_route(
            "/platform/rollout/{platform}", self.figures, methods=["GET"], response_model=RolloutFigures
        )

    async def figures(
        self,
        platform: str,
        token: RolloutTokenDep,
        agents: AgentRepositoryDep,
        releases: AgentReleasesDep,
        authorization: str = Header(default=""),
    ) -> RolloutFigures:
        if not token or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise RolloutTokenInvalidError()
        await releases.refresh()
        manifest = releases.current
        now = datetime.now(UTC)
        servers = [agent for agent in await agents.list_all() if agent.owner_org_id is not None]
        reached = [
            agent for agent in servers if manifest is not None and manifest.reaches(agent.agent_id, agent.early_updates)
        ]
        recent, recent_failed = await self.jobs(reached, now - RECENT, now)
        baseline, baseline_failed = await self.jobs(reached, now - RECENT - BASELINE, now - RECENT)
        return RolloutFigures(
            platform=platform,
            reached=len(reached),
            applied=sum(agent.platform.applied == platform for agent in reached),
            failed=[agent.agent_id for agent in reached if agent.platform.target == platform and agent.platform.failed],
            silent=sum(self.went_silent(agent, now) for agent in reached),
            job_failures=recent_failed,
            job_failure_ratio=recent_failed / recent if recent else 0.0,
            baseline_failure_ratio=baseline_failed / baseline if baseline else 0.0,
        )

    @staticmethod
    def went_silent(agent: Agent, now: datetime) -> bool:
        """Only servers heard within the day count, not machines switched off long ago."""
        return not agent.online and agent.last_seen is not None and now - agent.last_seen < RECENT

    @staticmethod
    async def jobs(agents: list[Agent], since: datetime, until: datetime) -> tuple[int, int]:
        if not agents:
            return 0, 0
        return await JobRepository().counts_between([agent.id for agent in agents], since, until)
