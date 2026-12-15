"""Whether each vault's bucket expires its folders when the orchestrator counts on it.

Read through the S3 API, daily and soon after a start. A rule that does not match is an
error in the log, so a vault whose files would expire before its copies is seen before a
restore needs them. The bucket's lock rules cannot be read that way on R2: they are set
and checked in the provider's dashboard.
"""

from __future__ import annotations

import logging

from dooservice_s3 import S3Error

from ..destinations import StorageDestinations
from ..domain import Destination
from ..presign import PresignService
from .generations import VaultFolders

log = logging.getLogger(__name__)


class VaultRules:
    def __init__(self, destinations: StorageDestinations) -> None:
        self.destinations = destinations

    async def run(self) -> int:
        """Says how many rules do not match."""
        wrong = 0
        for vault in self.destinations.vaults():
            wrong += len(await self.mismatched(vault))
        return wrong

    @staticmethod
    async def mismatched(vault: Destination) -> list[str]:
        try:
            found = await PresignService.client_for(vault).expirations()
        except S3Error:
            log.warning("could not read the lifecycle rules of %s: check them in the provider's dashboard", vault.name)
            return []
        wrong = [prefix for prefix, days in VaultFolders.expirations(vault).items() if found.get(prefix) != days]
        for prefix in wrong:
            log.error(
                "the bucket of %s expires %r after %s days, not %d: copies may outlive their files",
                vault.name,
                prefix or "everything",
                found.get(prefix, "no"),
                VaultFolders.expirations(vault)[prefix],
            )
        return wrong
