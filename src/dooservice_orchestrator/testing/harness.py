from __future__ import annotations

import os

from fastapi import FastAPI
import nkeys
from spica.config.config import Config
from spica.config.sections import SessionConfig
from spica.modules.registry import Module

from dooservice_orchestrator.application import OrchestratorApplication
from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig

from .fakes import FakeTransport


class AppHarness:
    """Builds the full application (with fakes at the boundaries) and drives its lifespan."""

    def __init__(self, config: Config, transport: FakeTransport) -> None:
        self.config = config
        self.transport = transport
        self.config.database.url = "sqlite://:memory:"

    @staticmethod
    def throwaway_account() -> NatsConfig:
        """A real signing key, generated per run.

        The orchestrator signs every NATS identity with this and refuses to start
        without one — there is no shared password behind it any more — so a test
        harness that omits it is not a lighter deployment, it is a broken one.
        """
        signing = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
        account = nkeys.encode_seed(os.urandom(32), nkeys.PREFIX_BYTE_ACCOUNT)
        return NatsConfig(
            account_signing_key=signing.decode(),
            account_public_key=nkeys.from_seed(account).public_key.decode(),
        )

    @staticmethod
    def default_config() -> Config:
        return Config(
            session=SessionConfig(secret="test-secret"),
            sections=[AppHarness.throwaway_account(), AgentsConfig(releases_url="")],
        )

    def build(self, modules: tuple[Module, ...] | None = None) -> tuple[OrchestratorApplication, FastAPI]:
        builder = OrchestratorApplication(self.config, modules, transport=self.transport, use_generated_schemas=True)
        return builder, builder.build()
