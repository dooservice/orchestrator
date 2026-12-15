"""Turning a heartbeat's usage into what the screens read.

An agent runs on a customer's machine, so its report is untrusted: a reading counts only for a
project this orchestrator placed on that agent, and never moves an environment another project
holds, since readings decide who may delete an environment and whether it is production.
"""

from __future__ import annotations

from datetime import datetime
import logging
import uuid

from dooservice_transport.protocol.messages import AgentHeartbeat

from dooservice_orchestrator.modules.projects.api import ProjectRepository

from .repository import UsageRepository

log = logging.getLogger(__name__)


class UsageMeter:
    def __init__(self, usage: UsageRepository, projects: ProjectRepository) -> None:
        self.usage = usage
        self.projects = projects

    async def record(self, heartbeat: AgentHeartbeat, agent_pk: uuid.UUID) -> None:
        if not heartbeat.usage:
            return

        known = await self.known_projects({entry.project_id for entry in heartbeat.usage}, agent_pk)
        held = await self.usage.held({uuid.UUID(entry.environment_id) for entry in heartbeat.usage})

        samples = []
        for entry in heartbeat.usage:
            if entry.project_id not in known:
                log.warning(
                    "agent %s reports usage for project %s, which is not placed on it here; not recorded",
                    agent_pk,
                    entry.project_id,
                )
                continue
            org_id = known[entry.project_id]
            if org_id is None:
                log.warning(
                    "project %s belongs to no organization; usage on agent %s not recorded", entry.project_id, agent_pk
                )
                continue
            holder = held.get(uuid.UUID(entry.environment_id))
            if holder is not None and str(holder.project_id) != entry.project_id:
                log.warning(
                    "agent %s reports environment %s under project %s, but it belongs to project %s; not recorded",
                    agent_pk,
                    entry.environment_id,
                    entry.project_id,
                    holder.project_id,
                )
                continue
            samples.append(
                {
                    "org_id": org_id,
                    "agent_id": agent_pk,
                    "project_id": uuid.UUID(entry.project_id),
                    "environment_id": uuid.UUID(entry.environment_id),
                    "environment_name": entry.environment_name,
                    "mode": entry.mode,
                    "runtime_state": entry.runtime_state,
                    "failing": entry.failing,
                    "workers": entry.workers,
                    "db_bytes": entry.db_bytes,
                    "filestore_bytes": entry.filestore_bytes,
                    "backup_local_bytes": entry.backup_local_bytes,
                    "backup_remote_bytes": entry.backup_remote_bytes,
                    "measured_at": self.parsed(entry.measured_at),
                    "container_status": entry.container_status[:16],
                    "health": entry.health[:16],
                    "restart_count": max(entry.restart_count, 0),
                    "oom_killed": entry.oom_killed,
                    "memory_bytes": max(entry.memory_bytes, 0),
                    "memory_limit_bytes": max(entry.memory_limit_bytes, 0),
                    "cpu_percent": max(entry.cpu_percent, 0.0),
                    "requests": max(entry.requests, 0),
                    "server_errors": max(entry.server_errors, 0),
                    "p95_ms": max(entry.p95_ms, 0),
                    "revived": max(entry.revived, 0),
                }
            )

        await self.usage.record(samples, held)

        forgotten = await self.usage.forget_environments_gone_from(
            agent_pk, {uuid.UUID(entry.environment_id) for entry in heartbeat.usage}
        )
        if forgotten:
            log.info("agent %s no longer has %d environments it once reported", agent_pk, forgotten)

    async def known_projects(self, project_ids: set[str], agent_pk: uuid.UUID) -> dict[str, uuid.UUID | None]:
        """Projects in the heartbeat that this orchestrator placed on this agent, mapped to their
        organization, which may be None.
        """
        mappings = await self.projects.list_for_projects([uuid.UUID(value) for value in project_ids])
        return {str(mapping.project_id): mapping.org_id for mapping in mappings if mapping.agent_id == agent_pk}

    @staticmethod
    def parsed(value: str) -> datetime | None:
        try:
            return datetime.fromisoformat(value) if value else None
        except ValueError:
            return None
