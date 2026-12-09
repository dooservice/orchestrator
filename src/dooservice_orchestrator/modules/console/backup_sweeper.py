from __future__ import annotations

from dooservice_kernel.periodic import Periodic

from .constants import SWEEP_SECONDS
from .production_backup import ProductionConsoleBackup


class ConsoleBackupSweeper(Periodic):
    def __init__(self, backups: ProductionConsoleBackup) -> None:
        self.backups = backups
        super().__init__("console backup sweep", self.backups.sweep, every=SWEEP_SECONDS, first_after=SWEEP_SECONDS)
