"""The orchestrator's own NATS identity."""

from __future__ import annotations

import logging

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.modules.cluster.config import ClusterConfig
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.nats_identity.constants import (
    ORCHESTRATOR_IDENTITY_NAME,
    ORCHESTRATOR_IDENTITY_TTL_SECONDS,
)
from dooservice_orchestrator.modules.nats_identity.minter import CredentialMinter
from dooservice_orchestrator.modules.nats_identity.profiles import NatsProfiles

log = logging.getLogger(__name__)


class NatsCommands:
    def nats_self(self) -> None:
        """Print a new NATS identity for the orchestrator itself, from the profile in the code.

        Run it when a release grants the orchestrator new subjects, or after turning
        `[cluster] enabled` on, which needs its leader bucket; write the output over
        `data/nats/orchestrator.creds` and restart the orchestrator.
        """
        config = OrchestratorSettings.load()
        nats = config.section(NatsConfig)
        minter = CredentialMinter(nats.account_signing_key, nats.account_public_key)
        profile = NatsProfiles.orchestrator(config.section(ClusterConfig).buckets())
        identity = minter.issue(ORCHESTRATOR_IDENTITY_NAME, profile, ORCHESTRATOR_IDENTITY_TTL_SECONDS)
        print(identity.to_creds_file(), end="")
