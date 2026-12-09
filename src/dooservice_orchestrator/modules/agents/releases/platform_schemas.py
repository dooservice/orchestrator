from __future__ import annotations

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import TimeZoneName
from pydantic import Field


class ComponentReportResponse(Schema):
    running: str = ""
    current: bool = True
    healthy: bool = True
    revision: str = ""
    pinned: str = ""


class UpdateWindowSchema(Schema):
    """From `start_hour` included to `end_hour` excluded, wrapping past midnight when it ends earlier."""

    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=0, le=23)


class UpdateScheduleSchema(Schema):
    """An empty `timezone` is the server's system zone. `agent_window` is ignored."""

    timezone: TimeZoneName = ""
    automatic: bool = True
    maintenance_window: UpdateWindowSchema = Field(default_factory=lambda: UpdateWindowSchema(start_hour=2, end_hour=5))
    agent_window: UpdateWindowSchema | None = None


class AgentPlatformResponse(Schema):
    applied: str = ""
    target: str = ""
    state: str = ""
    failed_step: str = ""
    blocked_by: str = ""
    components: dict[str, ComponentReportResponse] = Field(default_factory=dict)
    environments_pending_image: list[str] = Field(default_factory=list)
    environments_rejecting_image: list[str] = Field(default_factory=list)
    early: bool = False
    adopted: str = ""
    environment_revisions: dict[str, str] = Field(default_factory=dict)
    odoo_revisions: dict[str, str] = Field(default_factory=dict)
    schedule: UpdateScheduleSchema | None = None
    system_timezone: str = ""


class EarlyUpdatesRequest(Schema):
    early_updates: bool


class FreeSpaceRequest(Schema):
    unused_days: int = Field(ge=15, le=30)


class FreeSpaceResponse(Schema):
    retired: int
    freed_bytes: int


class RolloutFigures(Schema):
    platform: str
    reached: int
    applied: int
    failed: list[str]
    silent: int
    job_failures: int
    job_failure_ratio: float
    baseline_failure_ratio: float
