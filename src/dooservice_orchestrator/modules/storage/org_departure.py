"""Deleting what storage keeps of a deleted organization.

Its copies in platform locations go, object first and row second. Its own bucket is not
touched, but the credentials and rows about it go, with its environments' daily weights.
"""

from __future__ import annotations

import logging

from dooservice_orchestrator.modules.orgs.events import OrgDeleted

from .constants import CUSTOMER_DESTINATION
from .repository import BackupCopyRepository, StorageFigureRepository
from .service import BackupStorage

log = logging.getLogger(__name__)


class OrgDeparture:
    """`storage` is set when the module starts."""

    def __init__(self) -> None:
        self.storage: BackupStorage | None = None

    async def org_deleted(self, event: OrgDeleted) -> None:
        if self.storage is None:
            return
        removed = await self.storage.forget_all(event.org_id)
        await self.storage.customer_storage.forget(event.org_id)
        await BackupCopyRepository.forget_org_in(event.org_id, [CUSTOMER_DESTINATION])
        await StorageFigureRepository.forget_org(event.org_id)
        log.info("deleted %d off-site copies of %s, an organization that was deleted", removed, event.org_id)
