from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from dooservice_transport.protocol.server_state import ConvergenceState

from dooservice_orchestrator.modules.agents.domain import Agent

from .constants import (
    COMPONENT_NAMES,
    DAY,
    DEFAULT_TITLE,
    HISTORY_DAYS,
    INCIDENT_DAYS,
    INCIDENT_TITLES,
    LEVEL_ORDER,
    MAJOR_DAY_SECONDS,
    MINOR_LEVELS,
    OPEN_LEVELS,
    Component,
    Level,
)
from .maintenance import ServerMaintenance
from .outages import Outage
from .schemas import ComponentStatus, DayStatus, IncidentStatus, StatusReport


class Report:
    def __init__(self, agent: Agent, outages: list[Outage], now: datetime | None = None) -> None:
        self.agent = agent
        self.outages = outages
        self.now = now or datetime.now(UTC)
        self.today = self.now.replace(hour=0, minute=0, second=0, microsecond=0)

    def build(self, title: str) -> StatusReport:
        components = [self.component(component) for component in Component]
        return StatusReport(
            title=title or DEFAULT_TITLE,
            level=Report.worst(component.level for component in components),
            updated_at=self.now,
            components=components,
            incidents=self.incidents(),
            maintenance=ServerMaintenance.of(self.agent),
        )

    def component(self, component: Component) -> ComponentStatus:
        mine = [outage for outage in self.outages if outage.component == component]
        days = [self.day(mine, component, self.today - DAY * back) for back in range(HISTORY_DAYS - 1, -1, -1)]
        start = max(self.today - DAY * (HISTORY_DAYS - 1), self.agent.registered_at)
        tracked = max((self.now - start).total_seconds(), 1.0)
        down = sum(outage.within(start, self.now) for outage in mine)
        level = OPEN_LEVELS[component] if any(outage.ended is None for outage in mine) else Level.OPERATIONAL
        if (
            component == Component.SERVER
            and level == Level.OPERATIONAL
            and self.agent.platform.state == ConvergenceState.APPLYING
        ):
            level = Level.MAINTENANCE
        return ComponentStatus(
            key=component,
            name=COMPONENT_NAMES[component],
            level=level,
            uptime_percent=round(max(100.0 * (1 - down / tracked), 0.0), 2),
            days=days,
        )

    def day(self, outages: list[Outage], component: Component, start: datetime) -> DayStatus:
        end = min(start + DAY, self.now)
        down = int(sum(outage.within(start, end) for outage in outages))
        level = Level.OPERATIONAL
        if down:
            level = OPEN_LEVELS[component] if down >= MAJOR_DAY_SECONDS else MINOR_LEVELS[component]
        return DayStatus(
            date=start.date().isoformat(), level=level, down_seconds=down, tracked=end > self.agent.registered_at
        )

    def incidents(self) -> list[IncidentStatus]:
        since = self.now - DAY * INCIDENT_DAYS
        recent = [outage for outage in self.outages if (outage.ended or self.now) >= since]
        return [
            IncidentStatus(
                component=outage.component,
                title=INCIDENT_TITLES[outage.component],
                started_at=outage.started,
                ended_at=outage.ended,
                minutes=max(round(((outage.ended or self.now) - outage.started).total_seconds() / 60), 1),
            )
            for outage in sorted(recent, key=lambda outage: outage.started, reverse=True)
        ]

    @staticmethod
    def worst(levels: Iterable[Level]) -> Level:
        return max(levels, key=LEVEL_ORDER.index, default=Level.OPERATIONAL)
