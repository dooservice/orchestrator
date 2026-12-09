from __future__ import annotations

from dooservice_kernel.http import Response, Schema
from pydantic import Field

from .domain import AlertKind, AlertScope, AlertState
from .models import AlertDeliveryModel, AlertModel


class AlertDeliveryResponse(Schema):
    address: str
    delivered: bool


class AlertResponse(Schema):
    """Carries delivery results: an alert nobody received must not look like one that was sent."""

    id: str
    state: AlertState
    scope: AlertScope
    agent_id: str
    project_id: str | None
    environment_id: str | None
    kind: str
    severity: str = "critical"
    subject: str
    detail: str
    occurred_at: str
    notified_at: str | None
    notified_count: int
    deliveries: list[AlertDeliveryResponse] = Field(default_factory=list)

    @classmethod
    async def many(cls, alerts: list[AlertModel]) -> list[AlertResponse]:
        sent: dict[str, list[AlertDeliveryResponse]] = {}
        for row in await AlertDeliveryModel.filter(alert_id__in=[alert.id for alert in alerts]).order_by("sent_at"):
            sent.setdefault(row.alert_id, []).append(
                AlertDeliveryResponse(address=row.address, delivered=row.delivered)
            )
        return [cls.of(alert, sent.get(alert.id, [])) for alert in alerts]

    @classmethod
    def of(cls, alert: AlertModel, deliveries: list[AlertDeliveryResponse] | None = None) -> AlertResponse:
        return cls(
            id=alert.id,
            state=AlertState(alert.state),
            scope=AlertScope(alert.scope),
            agent_id=str(alert.agent_id),
            project_id=str(alert.project_id) if alert.project_id else None,
            environment_id=str(alert.environment_id) if alert.environment_id else None,
            kind=alert.kind,
            severity=str(AlertKind(alert.kind).severity) if alert.kind in AlertKind else "critical",
            subject=alert.subject,
            detail=alert.detail,
            occurred_at=alert.occurred_at.isoformat(),
            notified_at=alert.notified_at.isoformat() if alert.notified_at else None,
            notified_count=alert.notified_count,
            deliveries=deliveries or [],
        )


class AlertHistoryPage(Response):
    """`next_before` is the `before` of the next, older page; null on the last one."""

    items: list[AlertResponse]
    next_before: str | None = None
