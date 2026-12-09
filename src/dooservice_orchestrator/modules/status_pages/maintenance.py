from __future__ import annotations

from dooservice_transport.protocol.server_state import ConvergenceState

from dooservice_orchestrator.modules.agents.domain import Agent

from .schemas import MaintenanceStatus


class ServerMaintenance:
    @staticmethod
    def of(agent: Agent) -> MaintenanceStatus:
        platform = agent.platform
        window = (platform.schedule or agent.update_schedule).maintenance_window
        return MaintenanceStatus(
            start_hour=window.start_hour,
            end_hour=window.end_hour,
            timezone=agent.update_schedule.timezone or platform.system_timezone or "UTC",
            update_pending=platform.state == ConvergenceState.WAITING_WINDOW,
        )
