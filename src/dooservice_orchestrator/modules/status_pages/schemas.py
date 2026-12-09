from __future__ import annotations

from datetime import datetime

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import Label

from .constants import Component, Level


class DayStatus(Schema):
    date: str
    level: Level
    down_seconds: int
    tracked: bool


class ComponentStatus(Schema):
    key: Component
    name: str
    level: Level
    uptime_percent: float
    days: list[DayStatus]


class IncidentStatus(Schema):
    component: Component
    title: str
    started_at: datetime
    ended_at: datetime | None
    minutes: int


class MaintenanceStatus(Schema):
    start_hour: int
    end_hour: int
    timezone: str
    update_pending: bool


class StatusReport(Schema):
    """Public: nothing in it may name a project, a customer or the machine."""

    title: str
    level: Level
    updated_at: datetime
    components: list[ComponentStatus]
    incidents: list[IncidentStatus]
    maintenance: MaintenanceStatus


class StatusPageRequest(Schema):
    title: Label = ""


class StatusPageResponse(Schema):
    enabled: bool
    slug: str = ""
    title: str = ""
