"""Every server against the published platform, as terminal lines.

It spans organizations, so it is a command on the orchestrator's host, not a page.
"""

from __future__ import annotations

from collections import Counter

from dooservice_transport.releases import ReleaseManifest

from ..constants import COLUMNS
from ..domain import Agent


class FleetReport:
    def __init__(self, manifest: ReleaseManifest | None) -> None:
        self.manifest = manifest

    def heading(self) -> list[str]:
        manifest = self.manifest
        if manifest is None:
            return ["No trusted release manifest could be read.", ""]
        stopped = ", halted" if manifest.halted else ""
        share = f" {manifest.rollout_percent}%" if manifest.ring == "all" else ""
        return [
            f"Platform {manifest.platform or '-'}: agent {manifest.version}, ring {manifest.ring}{share}{stopped}",
            "",
            COLUMNS.format(server="server", version="agent", platform="platform", state="state", detail=""),
        ]

    def line(self, agent: Agent) -> str:
        platform = agent.platform
        if not agent.online:
            state = "offline"
        elif (
            self.manifest is not None
            and self.manifest.platform
            and not self.manifest.reaches(agent.agent_id, agent.early_updates)
        ):
            state = "not reached"
        else:
            state = platform.state or "no platform yet"
        detail = platform.failed_step or platform.blocked_by
        pending = len(platform.environments_pending_image)
        if pending:
            detail = f"{detail}  {pending} environment(s) on an older Odoo image".strip()
        detail = f"{detail}  {self.hours(agent)}".strip()
        return COLUMNS.format(
            server=agent.agent_id[:26],
            version=agent.agent_version or "?",
            platform=platform.adopted or platform.applied or "-",
            state=state + (" early" if agent.early_updates else ""),
            detail=detail,
        )

    @staticmethod
    def hours(agent: Agent) -> str:
        """`02-05 America/Lima`."""
        schedule = agent.update_schedule
        window = schedule.maintenance_window
        zone = schedule.timezone or (agent.platform.system_timezone and f"{agent.platform.system_timezone}, system")
        manual = "" if schedule.automatic else " manual"
        return f"{window.start_hour:02d}-{window.end_hour:02d} {zone or 'system time'}{manual}"

    @staticmethod
    def revisions(agent: Agent) -> str:
        """`odoo 18.0-20261010 x3`."""
        pieces = [
            f"{name} {piece.revision or '?'}"
            for name, piece in sorted(agent.platform.components.items())
            if piece.revision
        ]
        environments = Counter(revision or "?" for revision in agent.platform.environment_revisions.values())
        pieces += [f"odoo {revision} x{count}" for revision, count in sorted(environments.items())]
        return f"      {'  '.join(pieces)}" if pieces else ""

    def lines(self, agents: list[Agent]) -> list[str]:
        servers = [agent for agent in agents if agent.owner_org_id is not None]
        found: list[str] = list(self.heading())
        for agent in servers:
            found += [self.line(agent), *filter(None, [self.revisions(agent)])]
        return found
