"""The audit trail."""

from __future__ import annotations

import logging

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.audit.repository import AuditAnchorRepository, AuditRepository
from dooservice_orchestrator.modules.audit.verification import AuditVerifier
from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig
from dooservice_orchestrator.modules.storage.vault.audit_anchors import RemoteAnchors

log = logging.getLogger(__name__)


class AuditCommands:
    async def audit_verify(self, *, local_only: bool = False) -> None:
        """Walk the audit trail's chain and check every anchor against it.

        Reports the first broken link and every anchor that does not hold; exits 1 if any.

        Args:
            local_only: skip the anchors copied to the platform's buckets.
        """
        config = OrchestratorSettings.load()
        remote = RemoteAnchors(
            [] if local_only else RemoteAnchors.of(config.section(PlatformStorageConfig)).destinations
        )
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            report = await AuditVerifier(AuditRepository(), AuditAnchorRepository(), remote).verify()
        finally:
            await engine.close()
        state = "intact" if report.chain.intact else "BROKEN"
        print(f"{report.chain.entries} entries · chain {state} · {report.anchors_checked} anchors checked")
        print(f"head {report.chain.head_hash}")
        if not report.chain.intact:
            print(f"first broken link at {report.chain.broken_at}: {report.chain.problem}")
        for problem in report.problems:
            print(f"anchor {problem.sequence} ({problem.source}): {problem.problem}")
        if not remote.enabled:
            print("No platform storage checked: only the anchors kept in the database.")
        raise SystemExit(0 if report.intact else 1)
