from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .service import BackupStorage


class StorageDependencies:
    @staticmethod
    def provide_backup_storage(request: Request) -> BackupStorage:
        return Ports.of(request.app).get(BackupStorage)


BackupStorageDep = Annotated[BackupStorage, Depends(StorageDependencies.provide_backup_storage)]
