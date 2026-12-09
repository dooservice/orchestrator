"""Which production environment of a server proves its backup next.

One whose newest test failed goes first; then the one tested longest ago or never, and
not in the last six days. An environment already tested in this round is not asked twice.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_orchestrator.modules.resources.api import UsageRepository

from ..constants import NEVER_TESTED, TESTED_RECENTLY
from .check_rows import CheckRows


class RestoreQueue:
    @staticmethod
    async def next_for(agent_pk: uuid.UUID, tested: set[str]) -> str:
        rows = await UsageRepository.production_readings(agent_pk)
        since = datetime.now(UTC) - TESTED_RECENTLY
        due: list[tuple[bool, datetime, str]] = []
        for row in rows:
            environment_id = str(row.environment_id)
            if environment_id in tested:
                continue
            last = await CheckRows.latest(environment_id)
            failed = CheckRows.failed(last)
            when = last.checked_at if last else NEVER_TESTED
            if failed or when < since:
                due.append((not failed, when, environment_id))
        return min(due)[2] if due else ""
