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
        cutoff = datetime.now(UTC) - timedelta(days=RESOLVED_ALERTS_KEPT_DAYS)
        old = await AlertModel.filter(state=str(AlertState.RESOLVED), occurred_at__lt=cutoff).values_list(
            "id", flat=True
        )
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

    @staticmethod
    async def still_open(query) -> dict[str, AlertModel]:
        """`opened` events with nothing newer for the same subject and kind.

        Derived from the history rather than an "is open" column, which would require rewriting rows.
        """
        newest: dict[str, tuple[str, str]] = {}
        for row in await query.order_by("-occurred_at").values("id", "subject_id", "kind", "state"):
            identity = f"{row['subject_id']}:{row['kind']}"
            newest.setdefault(identity, (row["id"], row["state"]))

        open_ids = {identity: event_id for identity, (event_id, state) in newest.items() if state == AlertState.OPENED}
        if not open_ids:
            return {}

        events = {event.id: event for event in await AlertModel.filter(id__in=list(open_ids.values()))}
        return {identity: events[event_id] for identity, event_id in open_ids.items() if event_id in events}

    async def settled_recently(self, agent_id: uuid.UUID, within_seconds: float) -> set[str]:
        """Recently resolved problems: a flap is still recorded but not mailed."""
        since = datetime.now(UTC) - timedelta(seconds=within_seconds)
        rows = await AlertModel.filter(
            agent_id=agent_id, state=str(AlertState.RESOLVED), occurred_at__gte=since
        ).values("subject_id", "kind")
        return {f"{row['subject_id']}:{row['kind']}" for row in rows}

    async def open_without_server(self, existing: list[uuid.UUID]) -> list[AlertModel]:
        return list((await self.still_open(AlertModel.exclude(agent_id__in=existing))).values())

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
            occurred_at=datetime.now(UTC),
        )

    async def mark_notified(self, event: AlertModel, recipients: int) -> None:
        """The only write to an existing row, and only from null: delivery bookkeeping, not history."""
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
