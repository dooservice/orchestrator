"""Backup problems of production environments, worth telling before the day a backup is needed.

A suspiciously small newest copy catches a database emptied by mistake: it dumps fine
and would replace good backups night after night.
"""

from __future__ import annotations

from datetime import datetime
import json

from dooservice_orchestrator.modules.storage.api import EnvironmentBackups
from dooservice_protocol import EnvironmentMode

from .constants import GROWTH_MIN_BYTES, GROWTH_RATIO, OFFSITE_LATE_AFTER
from .domain import Alert, AlertKind, AlertScope


class BackupDetector:
    def problems(self, agent_id: str, rows: list, health: dict[str, EnvironmentBackups], now: datetime) -> list[Alert]:
        found: list[Alert] = []
        for row in rows:
            facts = health.get(str(row.environment_id))
            if row.mode != EnvironmentMode.PRODUCTION or facts is None:
                continue
            found += [
                self.alert(agent_id, row, kind, detail)
                for kind, detail in (
                    self.offsite(facts, row, now),
                    self.suspicious(facts),
                    self.growing(facts),
                    self.restore_failed(facts),
                )
                if kind is not None
            ]
        return found

    @staticmethod
    def offsite(facts: EnvironmentBackups, row, now: datetime) -> tuple[AlertKind | None, dict]:
        if not facts.offsite_expected:
            return None, {}
        if facts.newest_stored_at is None:
            new = not (row.backup_local_bytes or row.backup_remote_bytes)
            return (None, {}) if new else (AlertKind.BACKUP_NOT_OFFSITE, {})
        late = now - facts.newest_stored_at
        if late <= OFFSITE_LATE_AFTER:
            return None, {}
        return AlertKind.BACKUP_NOT_OFFSITE, {"hours": round(late.total_seconds() / 3600)}

    @staticmethod
    def suspicious(facts: EnvironmentBackups) -> tuple[AlertKind | None, dict]:
        if not facts.suspicious:
            return None, {}
        figures = {"size_mb": facts.newest_bytes // 1024**2, "previous_mb": facts.previous_bytes // 1024**2}
        return AlertKind.BACKUP_SUSPICIOUS, figures

    @staticmethod
    def growing(facts: EnvironmentBackups) -> tuple[AlertKind | None, dict]:
        then, now = facts.week_ago_bytes, facts.stored_bytes
        if then is None or now is None or now <= then * GROWTH_RATIO or now - then <= GROWTH_MIN_BYTES:
            return None, {}
        return AlertKind.BACKUP_GROWING, {"from_gb": round(then / 1024**3, 1), "to_gb": round(now / 1024**3, 1)}

    @staticmethod
    def restore_failed(facts: EnvironmentBackups) -> tuple[AlertKind | None, dict]:
        if not facts.check_failed:
            return None, {}
        return AlertKind.RESTORE_TEST_FAILED, {"reason": facts.check_reason} if facts.check_reason else {}

    @staticmethod
    def alert(agent_id: str, row, kind: AlertKind, figures: dict) -> Alert:
        return Alert(
            scope=AlertScope.ENVIRONMENT,
            subject_id=str(row.environment_id),
            subject=row.environment_name or str(row.environment_id),
            agent_id=agent_id,
            kind=kind,
            detail=json.dumps(figures) if figures else "",
            project_id=row.project_id,
            environment_id=row.environment_id,
        )
