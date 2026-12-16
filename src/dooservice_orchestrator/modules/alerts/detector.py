"""Server problems from the last heartbeat. Pure: no database and no clock, so rules stay easy to change."""

from __future__ import annotations

import json
import uuid

from dooservice_transport.releases import AgentVersion

from dooservice_orchestrator.modules.agents.api import AgentReleases
from dooservice_orchestrator.modules.agents.domain import Agent, AgentPlatform
from dooservice_protocol import AgentCapability, EnvironmentMode, EnvironmentState

from .constants import (
    AGENT_DOWN_AFTER_SECONDS,
    BACKUP_FAILURE_SETTLED_SECONDS,
    BUSY_MIN_POINTS,
    BUSY_PERCENT,
    DISK_FULL_WITHIN_DAYS,
    DISK_LOW_PERCENT,
    DISK_TREND_MIN_DAYS,
    DOWN_CONTAINER_STATUSES,
    DOWN_STATES,
    ERRORS_MIN,
    ERRORS_PERCENT,
    FAILING_STATE,
    INFRASTRUCTURE_DOWN_SETTLED_SECONDS,
    MEMORY_LIMIT_PERCENT,
    PLATFORM_BEHIND_AFTER_DAYS,
    SLOW_MIN_REQUESTS,
    SLOW_P95_MS,
    STOPPED_STATE,
    UNSTABLE_RESTARTS,
)
from .domain import Alert, AlertKind, AlertScope


class AlertDetector:
    def __init__(self, releases: AgentReleases) -> None:
        self.releases = releases

    def problems(self, agent: Agent) -> list[Alert]:
        found = (
            self.offline(agent),
            self.backup(agent),
            self.disk(agent),
            self.outdated(agent),
            self.unversioned(agent),
            self.update_failed(agent),
            self.platform_step_failed(agent),
            self.platform_behind(agent),
            self.infrastructure(agent),
        )
        return [alert for alert in found if alert is not None]

    def outdated(self, agent: Agent) -> Alert | None:
        """Below the oldest agent the platform still sends work to: its self-update is off or failing."""
        if agent.last_seen is None or not self.releases.requires_update(agent.agent_version):
            return None
        figures = {"version": agent.agent_version or "?", "min_version": self.releases.min_version}
        return self.alert(agent, AlertKind.AGENT_OUTDATED, json.dumps(figures))

    def unversioned(self, agent: Agent) -> Alert | None:
        """Without a version, `outdated` and every version rule let the server through, so this flags it."""
        if agent.last_seen is None or agent.agent_version:
            return None
        return self.alert(agent, AlertKind.AGENT_VERSION_UNKNOWN, "")

    def update_failed(self, agent: Agent) -> Alert | None:
        """A rolled-back release is never retried by itself, so somebody has to look."""
        if not agent.update_failed or not AgentVersion.older(agent.agent_version, agent.update_failed):
            return None
        figures = {"version": agent.update_failed, "current": agent.agent_version or "?"}
        return self.alert(agent, AlertKind.UPDATE_FAILED, json.dumps(figures))

    def platform_step_failed(self, agent: Agent) -> Alert | None:
        """A step rolled back from its new image is not retried on this platform; the agent's own is `update_failed`."""
        step = agent.platform.failed_step
        if agent.last_seen is None or not step or step == "agent":
            return None
        figures = {"step": step, "platform": agent.platform.target or "?"}
        return self.alert(agent, AlertKind.PLATFORM_STEP_FAILED, json.dumps(figures))

    def platform_behind(self, agent: Agent) -> Alert | None:
        manifest = self.releases.current
        if manifest is None or agent.last_seen is None or not agent.can(AgentCapability.PLATFORM):
            return None
        if agent.platform.applied == manifest.platform or not manifest.reaches(agent.agent_id, agent.early_updates):
            return None
        days = AgentPlatform.days_since(manifest)
        if days is None or days < PLATFORM_BEHIND_AFTER_DAYS:
            return None
        figures = {"applied": agent.platform.applied or "?", "latest": manifest.platform}
        return self.alert(agent, AlertKind.PLATFORM_BEHIND, json.dumps(figures))

    def infrastructure(self, agent: Agent) -> Alert | None:
        """Every environment on the server leans on these, so one down is the whole server down."""
        down = agent.infrastructure_down
        lasted = agent.infrastructure_down_for
        if not agent.online or not down or lasted is None or lasted < INFRASTRUCTURE_DOWN_SETTLED_SECONDS:
            return None
        figures = {"components": ", ".join(down)}
        return self.alert(agent, AlertKind.INFRASTRUCTURE_DOWN, json.dumps(figures))

    def busy(self, agent: Agent, points: list) -> Alert | None:
        """Memory or CPU above `BUSY_PERCENT` at every point of the last `BUSY_FOR`: the server is
        short of room for what it runs, and every instance on it pays."""
        if not agent.online or len(points) < BUSY_MIN_POINTS:
            return None
        for resource, field in (("memory", "mem_percent"), ("cpu", "cpu_percent")):
            values = [getattr(point, field) for point in points]
            if all(value is not None and value >= BUSY_PERCENT for value in values):
                figures = {"reason": resource, "percent": round(sum(values) / len(values))}
                return self.alert(agent, AlertKind.SERVER_BUSY, json.dumps(figures))
        return None

    def disk_filling(self, agent: Agent, points: list) -> Alert | None:
        """At the pace of the points given, the disk is full within `DISK_FULL_WITHIN_DAYS`. Quiet once
        `disk_low` speaks, and on a history too short to have a pace."""
        known = [point for point in points if point.disk_used_gb is not None]
        if not agent.online or not agent.disk_total_gb or agent.disk_used_gb is None or len(known) < 2:
            return None
        if agent.disk_used_gb / agent.disk_total_gb * 100 >= DISK_LOW_PERCENT:
            return None
        days = (known[-1].at - known[0].at).total_seconds() / 86400
        per_day = (known[-1].disk_used_gb - known[0].disk_used_gb) / days if days >= DISK_TREND_MIN_DAYS else 0
        if per_day <= 0:
            return None
        left = (agent.disk_total_gb - agent.disk_used_gb) / per_day
        if left > DISK_FULL_WITHIN_DAYS:
            return None
        figures = {"days": max(1, round(left)), "per_day_gb": round(per_day, 1)}
        return self.alert(agent, AlertKind.DISK_FILLING, json.dumps(figures))

    def offline(self, agent: Agent) -> Alert | None:
        """A server that never reported is new, not offline.

        Uses `AGENT_DOWN_AFTER_SECONDS`, not `online`, so one late heartbeat does not open and close an alert.
        """
        quiet_for = agent.quiet_seconds
        if quiet_for is None or quiet_for < AGENT_DOWN_AFTER_SECONDS:
            return None
        return self.alert(agent, AlertKind.AGENT_OFFLINE, json.dumps({"minutes": round(quiet_for / 60)}))

    def backup(self, agent: Agent) -> Alert | None:
        """One flag covers every environment, so a failure must settle before it is reported.

        Timed from the first failure: only a backup that ends well closes it, not the next one starting.
        """
        if agent.last_backup_ok is not False:
            return None
        failing_for = agent.backup_failing_for
        if failing_for is not None and failing_for < BACKUP_FAILURE_SETTLED_SECONDS:
            return None
        return self.alert(agent, AlertKind.BACKUP_FAILED, "")

    def disk(self, agent: Agent) -> Alert | None:
        """Odoo stops at a full disk rather than slowing, so the alert must come with room left to act."""
        if not agent.disk_total_gb or agent.disk_used_gb is None:
            return None
        percent = agent.disk_used_gb / agent.disk_total_gb * 100
        if percent < DISK_LOW_PERCENT:
            return None
        free = agent.disk_total_gb - agent.disk_used_gb
        return self.alert(agent, AlertKind.DISK_LOW, json.dumps({"percent": round(percent), "free_gb": round(free)}))

    def environments(
        self, agent: Agent, running: list, restarts: dict[uuid.UUID, tuple[int, bool]] | None = None
    ) -> list[Alert]:
        """Production only: development environments are stopped routinely and would make alerts noise.

        Callers skip this for offline servers, which the offline alert already covers. `restarts`
        holds each environment's restarts over `UNSTABLE_WINDOW`, and whether one was for memory.
        """
        found: list[Alert] = []
        for row in running:
            if row.mode != EnvironmentMode.PRODUCTION:
                continue
            state = self.down_state(row)
            if state:
                found.append(self.on(agent, row, AlertKind.ENVIRONMENT_DOWN, {"state": state}))
            count, oom = (restarts or {}).get(row.environment_id, (0, False))
            count += row.revived
            if count >= UNSTABLE_RESTARTS or oom:
                found.append(self.on(agent, row, AlertKind.ENVIRONMENT_UNSTABLE, {"restarts": count, "oom": oom}))
            found += self.load(agent, row)
        return found

    def load(self, agent: Agent, row) -> list[Alert]:
        """What the users of a production instance feel over the last hour, and memory about to run out."""
        found: list[Alert] = []
        if row.server_errors >= ERRORS_MIN and row.server_errors * 100 >= ERRORS_PERCENT * max(row.requests, 1):
            figures = {"errors": row.server_errors, "requests": row.requests}
            found.append(self.on(agent, row, AlertKind.ENVIRONMENT_ERRORS, figures))
        if row.requests >= SLOW_MIN_REQUESTS and row.p95_ms > SLOW_P95_MS:
            found.append(self.on(agent, row, AlertKind.ENVIRONMENT_SLOW, {"seconds": round(row.p95_ms / 1000, 1)}))
        if row.memory_limit_bytes and row.memory_bytes * 100 >= MEMORY_LIMIT_PERCENT * row.memory_limit_bytes:
            percent = round(row.memory_bytes * 100 / row.memory_limit_bytes)
            found.append(self.on(agent, row, AlertKind.MEMORY_AT_LIMIT, {"percent": percent}))
        return found

    @staticmethod
    def down_state(row) -> str:
        """Why a production environment is down, or nothing when it is not."""
        if row.failing:
            return FAILING_STATE
        if row.runtime_state in DOWN_STATES:
            return row.runtime_state or "unknown"
        if row.runtime_state == EnvironmentState.RUNNING and row.container_status in DOWN_CONTAINER_STATUSES:
            return row.container_status
        return ""

    @staticmethod
    def on(agent: Agent, row, kind: AlertKind, figures: dict) -> Alert:
        return Alert(
            scope=AlertScope.ENVIRONMENT,
            subject_id=str(row.environment_id),
            subject=row.environment_name or str(row.environment_id),
            agent_id=str(agent.id),
            kind=kind,
            detail=json.dumps(figures),
            project_id=row.project_id,
            environment_id=row.environment_id,
        )

    @staticmethod
    def stopped_on_purpose(running: list) -> set[str]:
        """Alerts of environments stopped from the panel close without a mail: nothing recovered."""
        return {
            f"{row.environment_id}:{AlertKind.ENVIRONMENT_DOWN}"
            for row in running
            if row.runtime_state == STOPPED_STATE
        }

    @staticmethod
    def alert(agent: Agent, kind: AlertKind, detail: str) -> Alert:
        """`detail` is JSON figures, never a sentence: mail and panel word it in the reader's language."""
        return Alert(
            scope=AlertScope.SERVER,
            subject_id=str(agent.id),
            subject=agent.name or agent.agent_id,
            agent_id=str(agent.id),
            kind=kind,
            detail=detail,
        )
