from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.paging import PageCursor
from tortoise.expressions import Q

from .constants import RESOLVED_ALERTS_KEPT_DAYS
from .domain import Alert, AlertEvent, AlertState
from .models import AlertDeliveryModel, AlertModel


class AlertRepository:
    @staticmethod
    async def server_events(agent_pk: uuid.UUID, kinds: list[str], since: datetime) -> list[AlertEvent]:
        """A server's opened and resolved events of these kinds since then, oldest first."""
        rows = await AlertModel.filter(agent_id=agent_pk, kind__in=kinds, occurred_at__gte=since).order_by(
            "occurred_at"
        )
        return [row.to_event() for row in rows]

    async def prune(self) -> int:
        """Both events of an episode resolved long ago go; an open one stays however old."""
        cutoff = datetime.now(UTC) - timedelta(days=RESOLVED_ALERTS_KEPT_DAYS)
        old = await AlertModel.filter(
            Q(state=str(AlertState.RESOLVED), occurred_at__lt=cutoff) | Q(resolved_at__lt=cutoff)
        ).values_list("id", flat=True)
        if not old:
            return 0
        await AlertDeliveryModel.filter(alert_id__in=old).delete()
        return await AlertModel.filter(id__in=old).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await AlertModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await AlertModel.filter(project_id__isnull=False).exclude(project_id__in=list(existing)).delete()

    async def open_on(self, agent_id: uuid.UUID) -> dict[str, AlertModel]:
        """Keyed `{subject_id}:{kind}` like the detector's problems, so the sweep compares them directly."""
        return await self.still_open(AlertModel.filter(agent_id=agent_id))

    async def open_per_server(self) -> dict[uuid.UUID, dict[str, AlertModel]]:
        per_server: dict[uuid.UUID, dict[str, AlertModel]] = {}
        for identity, opened in (await self.still_open(AlertModel.all())).items():
            per_server.setdefault(opened.agent_id, {})[identity] = opened
        return per_server

    @staticmethod
    async def still_open(query) -> dict[str, AlertModel]:
        rows = await query.filter(state=str(AlertState.OPENED), resolved_at__isnull=True).order_by("occurred_at")
        return {f"{row.subject_id}:{row.kind}": row for row in rows}

    async def settled_recently(self, agent_id: uuid.UUID, within_seconds: float) -> set[str]:
        """Recently resolved problems: a flap is still recorded but not mailed."""
        since = datetime.now(UTC) - timedelta(seconds=within_seconds)
        rows = await AlertModel.filter(
            agent_id=agent_id, state=str(AlertState.RESOLVED), occurred_at__gte=since
        ).values("subject_id", "kind")
        return {f"{row['subject_id']}:{row['kind']}" for row in rows}

    async def record(self, alert: Alert, org_id: uuid.UUID | None, state: AlertState) -> AlertModel:
        return await AlertModel.create(
            id=uuid.uuid4().hex,
            state=str(state),
            scope=str(alert.scope),
            subject_id=uuid.UUID(alert.subject_id),
            agent_id=uuid.UUID(alert.agent_id),
            project_id=alert.project_id,
            environment_id=alert.environment_id,
            org_id=org_id,
            kind=str(alert.kind),
            subject=alert.subject,
            detail=alert.detail,
            occurred_at=datetime.now(UTC),
        )

    async def resolve(self, opened: AlertModel) -> AlertModel:
        """A new event paired with `opened` by subject and kind; duration is the difference of their times."""
        now = datetime.now(UTC)
        await AlertModel.filter(
            subject_id=opened.subject_id, kind=opened.kind, state=str(AlertState.OPENED), resolved_at__isnull=True
        ).update(resolved_at=now)
        opened.resolved_at = now
        return await AlertModel.create(
            id=uuid.uuid4().hex,
            state=str(AlertState.RESOLVED),
            scope=opened.scope,
            subject_id=opened.subject_id,
            agent_id=opened.agent_id,
            project_id=opened.project_id,
            environment_id=opened.environment_id,
            org_id=opened.org_id,
            kind=opened.kind,
            subject=opened.subject,
            detail="",
            occurred_at=now,
        )

    async def mark_notified(self, event: AlertModel, recipients: int) -> None:
        """Delivery bookkeeping, not history: written once, from null, like `resolved_at`."""
        event.notified_at = datetime.now(UTC)
        event.notified_count = recipients
        await event.save()

    async def open_for_orgs(
        self,
        org_ids: list[uuid.UUID],
        agent_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
    ) -> list[AlertModel]:
        if not org_ids:
            return []
        open_events = await self.still_open(self.scoped(org_ids, agent_id, project_id))
        return sorted(open_events.values(), key=lambda event: event.occurred_at, reverse=True)

    async def history_for_orgs(
        self,
        org_ids: list[uuid.UUID],
        limit: int,
        agent_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        cursor: PageCursor | None = None,
    ) -> list[AlertModel]:
        """Newest first, all after `cursor` when one is given."""
        query = self.scoped(org_ids, agent_id, project_id)
        if cursor is not None:
            query = query.filter(Q(occurred_at__lt=cursor.moment) | Q(occurred_at=cursor.moment, id__lt=cursor.key))
        return await query.order_by("-occurred_at", "-id").limit(limit)

    @staticmethod
    def scoped(
        org_ids: list[uuid.UUID],
        agent_id: uuid.UUID | None,
        project_id: uuid.UUID | None,
    ):
        """The organization filter is never optional: a server or project id alone is not proof of access."""
        query = AlertModel.filter(org_id__in=org_ids or [uuid.UUID(int=0)])
        if agent_id is not None:
            query = query.filter(agent_id=agent_id)
        if project_id is not None:
            query = query.filter(project_id=project_id)
        return query
