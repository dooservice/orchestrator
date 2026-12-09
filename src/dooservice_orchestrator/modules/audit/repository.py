from __future__ import annotations

from collections.abc import AsyncIterator
import uuid

from .constants import WALK_BATCH
from .domain import AuditEntry, StoredAnchor
from .models import AuditAnchorModel, AuditEventModel


class AuditRepository:
    async def append(self, entry: AuditEntry) -> None:
        await AuditEventModel.create(
            sequence=entry.sequence,
            created_at=entry.created_at,
            actor_kind=entry.actor_kind,
            actor_id=entry.actor_id,
            actor_email=entry.actor_email,
            action=entry.action,
            org_id=entry.org_id,
            project_id=entry.project_id,
            subject_kind=entry.subject_kind,
            subject_id=entry.subject_id,
            data=entry.data,
            prev_hash=entry.prev_hash,
            hash=entry.hash,
        )

    async def last(self) -> AuditEntry | None:
        model = await AuditEventModel.all().order_by("-sequence").first()
        return model.to_struct() if model else None

    async def page_for_org(
        self,
        org_id: uuid.UUID,
        before: int | None,
        limit: int,
        action: str | None = None,
        project_id: uuid.UUID | None = None,
    ) -> list[AuditEntry]:
        """Newest first, from just under `before`: a cursor that holds while entries keep arriving."""
        query = AuditEventModel.filter(org_id=org_id)
        if before is not None:
            query = query.filter(sequence__lt=before)
        if action:
            query = query.filter(action=action)
        if project_id:
            query = query.filter(project_id=project_id)
        return [model.to_struct() for model in await query.order_by("-sequence").limit(limit)]

    async def walk(self) -> AsyncIterator[AuditEntry]:
        """Every entry in order, a batch at a time."""
        after = 0
        while batch := await AuditEventModel.filter(sequence__gt=after).order_by("sequence").limit(WALK_BATCH):
            for model in batch:
                yield model.to_struct()
            after = batch[-1].sequence


class AuditAnchorRepository:
    async def add(self, stored: StoredAnchor) -> None:
        await AuditAnchorModel.create(
            sequence=stored.anchor.sequence,
            head_hash=stored.anchor.head_hash,
            anchored_at=stored.anchor.anchored_at,
            copies=stored.copies,
        )

    async def last(self) -> StoredAnchor | None:
        model = await AuditAnchorModel.all().order_by("-sequence").first()
        return model.to_struct() if model else None

    async def every(self) -> list[StoredAnchor]:
        return [model.to_struct() for model in await AuditAnchorModel.all().order_by("sequence")]
