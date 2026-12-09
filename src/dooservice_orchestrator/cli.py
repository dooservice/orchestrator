"""The command line: serving, every operator command, and the commands of each module."""

from __future__ import annotations

import asyncio
from importlib.metadata import version

from cyclopts import App
import uvicorn

from dooservice_orchestrator.application import OrchestratorApplication, OrchestratorSettings
from dooservice_orchestrator.commands.agents import AgentsCommands
from dooservice_orchestrator.commands.audit import AuditCommands
from dooservice_orchestrator.commands.backups import BackupsCommands
from dooservice_orchestrator.commands.credentials import CredentialsCommands
from dooservice_orchestrator.commands.database import DatabaseCommands
from dooservice_orchestrator.commands.domains import DomainsCommands
from dooservice_orchestrator.commands.identity import IdentityCommands
from dooservice_orchestrator.commands.nats import NatsCommands
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.registry import OrchestratorModules


class OrchestratorCli:
    """Config is loaded per command, never in `__init__`, so `--help` works without a config file."""

    def __init__(self) -> None:
        self.app = App(
            name="dooservice-orchestrator",
            help="Central API server for the dooservice platform.",
            version=version("dooservice-orchestrator"),
        )
        self.app.default(self.serve)
        self.app.command(self.serve)
        database = DatabaseCommands()
        agents = AgentsCommands()
        domains = DomainsCommands()
        backups = BackupsCommands()
        for command in (
            database.migrate,
            database.baseline,
            agents.agents,
            agents.fleet,
            domains.platform_domain,
            backups.backup_storage,
            backups.backup_now,
            agents.retire_project,
            domains.hostnames,
            CredentialsCommands().rewrap,
            IdentityCommands().mfa_reset,
            AuditCommands().audit_verify,
            NatsCommands().nats_self,
            database.copy_database,
        ):
            self.app.command(command)
        for module in OrchestratorModules.enabled_modules():
            commands = module.commands()
            if commands:
                group = App(name=module.name, help=f"Commands of the {module.name} module.")
                for command in commands:
                    group.command(command)
                self.app.command(group)

    def serve(self, *, host: str | None = None, port: int | None = None) -> None:
        """Run the API server.

        Parameters
        ----------
        host
            Bind address. Overrides `[server] host` from the config file.
        port
            Bind port. Overrides `[server] port` from the config file.
        """
        config = OrchestratorSettings.load()
        if not OrchestratorDatabase.on_sqlite(config.database.url):
            asyncio.run(DatabaseCommands().migration_runner().ensure_schema())
        application = OrchestratorApplication(config).build()
        uvicorn.run(
            application,
            host=host if host is not None else config.server.host,
            port=port if port is not None else config.server.port,
        )
