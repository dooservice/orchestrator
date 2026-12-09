"""Daily list of existing projects, for deletions a module missed via `ProjectDeleted`.

With no project at all nothing is published: an empty list would mark every row as orphaned.
"""

from __future__ import annotations

from dooservice_kernel.events import Events
from dooservice_kernel.periodic import Periodic

from .constants import FIRST_RECONCILE_AFTER_SECONDS, RECONCILE_EVERY_SECONDS
from .events import ProjectsReconciled
from .repository import ProjectRepository


class ProjectsReconciler(Periodic):
    def __init__(self, events: Events) -> None:
        self.events = events
        super().__init__(
            "projects reconcile",
            self.reconcile,
            every=RECONCILE_EVERY_SECONDS,
            first_after=FIRST_RECONCILE_AFTER_SECONDS,
        )

    async def reconcile(self) -> None:
        existing = frozenset(project.project_id for project in await ProjectRepository().list_all())
        if existing:
            await self.events.publish(ProjectsReconciled(existing))
