"""Stored credentials and the master key."""

from __future__ import annotations

import logging

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.credentials.rewrap import Rewrap
from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.database.engine import OrchestratorDatabase

log = logging.getLogger(__name__)


class CredentialsCommands:
    async def rewrap(self, *, apply: bool = False) -> None:
        """Seal every stored credential again under the master key.

        Args:
            apply: write the new values; without it, only count them.
        """
        config = OrchestratorSettings.load()
        rewrap = Rewrap(TokenCipher.of(config))
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            outcome = await rewrap.run(apply)
        finally:
            await engine.close()
        for label, moved in outcome.moved.items():
            verb = "moved" if apply else "to move"
            print(f"{label}: {moved} {verb}, {outcome.already[label]} already under the master key")
        if not apply:
            print("\nNothing written. Run again with --apply.")
