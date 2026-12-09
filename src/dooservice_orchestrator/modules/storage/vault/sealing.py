"""Only the platform's buckets are sealed; a customer's own bucket gets the zip as it is."""

from __future__ import annotations

import base64
import binascii
import uuid

from dooservice_transport.sealed_backup import BackupSeal

from ..constants import SEAL_KEY_BYTES
from ..domain import Destination


class BackupSealing:
    def __init__(self, seal_key: str = "") -> None:
        self.master = self.decoded(seal_key)

    @staticmethod
    def decoded(seal_key: str) -> bytes:
        if not seal_key:
            return b""
        try:
            master = base64.b64decode(seal_key, validate=True)
        except binascii.Error as error:
            raise ValueError("platform_storage.seal_key is not base64") from error
        if len(master) != SEAL_KEY_BYTES:
            raise ValueError(f"platform_storage.seal_key must be {SEAL_KEY_BYTES} bytes, not {len(master)}")
        return master

    def seals(self, destination: Destination) -> bool:
        return bool(self.master) and not destination.owned_by_customer

    def key_for(self, org_id: uuid.UUID) -> str:
        return base64.b64encode(BackupSeal.key_for(self.master, str(org_id))).decode()
