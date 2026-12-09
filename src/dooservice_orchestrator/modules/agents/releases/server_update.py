"""Where one server stands with the published release, decided once for every screen.

A server that never adopted a platform pins nothing, so its containers are measured
against the published images instead. A server that took the platform ahead of its ring
counts as reached.
"""

from __future__ import annotations

from enum import StrEnum

from dooservice_transport.releases import AgentVersion

from ..constants import BUSY_STATES
from ..domain import Agent
from .platform_schemas import AgentPlatformResponse, ComponentReportResponse
from .releases import AgentReleases


class UpdateState(StrEnum):
    UP_TO_DATE = "up_to_date"
    AVAILABLE = "available"
    INSTALLING = "installing"
    WAITING_WINDOW = "waiting_window"
    FAILED = "failed"


class ServerUpdate:
    def __init__(self, agent: Agent, releases: AgentReleases) -> None:
        self.agent = agent
        self.releases = releases

    def reached(self) -> bool:
        manifest, platform = self.releases.current, self.agent.platform
        if manifest is None:
            return False
        taken = manifest.platform in (platform.target, platform.adopted)
        return taken or manifest.reaches(self.agent.agent_id, self.agent.early_updates)

    def pinned(self, platform: AgentPlatformResponse) -> AgentPlatformResponse:
        """The published image of each shared container the server does not pin yet."""
        manifest = self.releases.current
        if manifest is None:
            return platform
        for name, image in manifest.images.infrastructure.items():
            report = platform.components.get(name)
            if report is None or report.pinned:
                continue
            platform.components[name] = ComponentReportResponse(
                running=report.running,
                current=report.revision == image.tag,
                healthy=report.healthy,
                revision=report.revision,
                pinned=image.tag,
            )
        return platform

    def state(self, platform: AgentPlatformResponse) -> UpdateState:
        agent, latest = self.agent, self.releases.latest_platform
        if agent.platform.failed_step or (
            agent.update_failed and AgentVersion.older(agent.agent_version, agent.update_failed)
        ):
            return UpdateState.FAILED
        if agent.platform.state in BUSY_STATES:
            return UpdateState.INSTALLING
        if self.releases.outdated(agent.agent_version) or (latest and agent.platform.adopted != latest):
            return UpdateState.AVAILABLE
        if any(not report.current for report in platform.components.values()):
            return UpdateState.WAITING_WINDOW
        return UpdateState.UP_TO_DATE
