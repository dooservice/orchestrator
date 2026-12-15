from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dooservice_kernel.application import ApplicationBuilder
from dooservice_kernel.config import Config
from dooservice_kernel.events import Events
from dooservice_kernel.hardening import WebHardening
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module, ModuleRegistry
from fastapi import FastAPI

from dooservice_orchestrator.constants import CONFIG_ENV_VAR, ORCHESTRATOR
from dooservice_orchestrator.credentials.keys import KeysConfig
from dooservice_orchestrator.database.engine import HandWrittenIndexes, OrchestratorEngine
from dooservice_orchestrator.modules.bus.api import BusProblems, NatsJobTransport
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.cluster.api import LeaderGatedRegistry
from dooservice_orchestrator.modules.nats_identity import CredentialService
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.registry import OrchestratorModules
from dooservice_orchestrator.request_logs import RequestLogs


class OrchestratorSettings:
    @staticmethod
    def sections() -> list[type]:
        return [*ModuleRegistry(OrchestratorModules.enabled_modules()).config_sections(), KeysConfig]

    @classmethod
    def read(cls, data: dict[str, Any]) -> Config:
        return Config.read(data, cls.sections())

    @classmethod
    def from_toml(cls, path: Path) -> Config:
        return Config.from_toml(path, cls.sections())

    @classmethod
    def load(cls) -> Config:
        return Config.load(cls.sections(), CONFIG_ENV_VAR)


class OrchestratorApplication(ApplicationBuilder):
    def __init__(
        self,
        config: Config,
        modules: Sequence[Module] | None = None,
        transport: JobTransport | None = None,
        use_generated_schemas: bool = False,
    ) -> None:
        nats = config.section(NatsConfig)
        self.transport = transport if transport is not None else NatsJobTransport(nats)
        self.credentials = CredentialService(nats, self.transport)
        super().__init__(
            config,
            OrchestratorModules.enabled_modules() if modules is None else modules,
            profile=ORCHESTRATOR,
            boundaries=(self.transport,),
            use_generated_schemas=use_generated_schemas,
            extensions=(WebHardening(config),),
        )
        self.registry = LeaderGatedRegistry(self.registry.modules)
        self.engine = OrchestratorEngine(
            self.engine.url,
            self.engine.model_modules,
            self.engine.migrations,
            self.engine.apps,
            HandWrittenIndexes.of(self.registry.modules),
        )

    def build(self) -> FastAPI:
        """The configuration and the event bus are ports too, so modules ask for them by type."""
        app = super().build()
        ports = Ports.of(app)
        ports.provide(Config, self.config)
        ports.provide(Events, app.state.events)
        ports.provide(JobTransport, self.transport)
        ports.provide(CredentialService, self.credentials)
        BusProblems().register(app)
        RequestLogs.install(app)
        return app
