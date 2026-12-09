"""Outages derived from alert events: an `opened`/`resolved` pair per subject and kind, unpaired means ongoing.

A server is called offline only after a quiet period, so its outage is backdated to when it went quiet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import uuid

from dooservice_orchestrator.modules.alerts.api import AlertRepository
from dooservice_orchestrator.modules.alerts.domain import AlertEvent, AlertKind, AlertState

from .constants import COMPONENT_KINDS, Component


@dataclass(frozen=True)
class Outage:
    component: Component
    started: datetime
    ended: datetime | None

    def within(self, start: datetime, end: datetime) -> float:
        overlap = min(self.ended or end, end) - max(self.started, start)
        return max(overlap.total_seconds(), 0.0)


class Outages:
    async def of(self, agent_pk: uuid.UUID, since: datetime) -> list[Outage]:
        events = await AlertRepository.server_events(agent_pk, list(COMPONENT_KINDS), since - timedelta(days=1))
        return self.paired(events)

    @staticmethod
    def paired(events: list[AlertEvent]) -> list[Outage]:
        opened: dict[str, AlertEvent] = {}
        outages: list[Outage] = []
        for event in events:
            identity = f"{event.subject_id}:{event.kind}"
            if event.state == AlertState.OPENED:
                opened.setdefault(identity, event)
                continue
            start = opened.pop(identity, None)
            if start is not None:
                outages.append(Outage(COMPONENT_KINDS[AlertKind(start.kind)], Outages.began(start), event.occurred_at))
        outages.extend(
            Outage(COMPONENT_KINDS[AlertKind(start.kind)], Outages.began(start), None) for start in opened.values()
        )
        return sorted(outages, key=lambda outage: outage.started)

    @staticmethod
    def began(event: AlertEvent) -> datetime:
        if event.kind != AlertKind.AGENT_OFFLINE:
            return event.occurred_at
        try:
            minutes = float(json.loads(event.detail).get("minutes", 0))
        except (ValueError, AttributeError):
            minutes = 0.0
        return event.occurred_at - timedelta(minutes=minutes)
