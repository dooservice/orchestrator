from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.events import Handler
from dooservice_kernel.periodic import Periodic
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI
from starlette.routing import Host

from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved, EnvironmentsGone

from .config import McpConfig
from .constants import PRUNE_SECONDS
from .listener import McpSessions
from .repository import JobRecord, OdooAuthorizations, ProposalRepository, RequestRepository, SecretRepository
from .router import McpController
from .server import DooserviceMcp
from .tools.workspaces import WorkspaceSweep


class McpModule(Module):
    """Agents reach Dooservice through MCP on their own host, signed in with OAuth.

    The panel's side (consent, connections) is always there; the MCP host answers only when
    `[mcp] enabled`, once its name points at the orchestrator.
    """

    name = "mcp"
    orm_model_modules = ("dooservice_orchestrator.modules.mcp.models",)
    config_sections = (McpConfig,)

    def __init__(self) -> None:
        self.routers = (McpController().router,)
        self.mcp: DooserviceMcp | None = None

    async def on_startup(self, app: FastAPI) -> None:
        config = Ports.of(app).get(Config)
        section = config.section(McpConfig)
        if not section.enabled:
            return
        self.mcp = DooserviceMcp(app, section, config.server.frontend_url)
        app.router.routes.insert(0, Host(section.host, app=self.mcp.app))

    def subscriptions(self) -> Mapping[type, Handler]:
        return {EnvironmentRemoved: self.environment_removed, EnvironmentsGone: self.environments_gone}

    @staticmethod
    async def environment_removed(event: EnvironmentRemoved) -> None:
        await OdooAuthorizations().forget_environments(frozenset({event.environment_id}))

    @staticmethod
    async def environments_gone(event: EnvironmentsGone) -> None:
        await OdooAuthorizations().forget_environments(event.environment_ids)

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        pruning = Periodic("mcp pruning", McpPruning.run, every=PRUNE_SECONDS, first_after=PRUNE_SECONDS)
        sweep = Periodic("mcp workspaces", WorkspaceSweep(app).run, every=PRUNE_SECONDS, first_after=PRUNE_SECONDS)
        return (pruning, sweep, McpSessions(self.mcp)) if self.mcp else (pruning, sweep)


class McpPruning:
    @staticmethod
    async def run() -> None:
        await RequestRepository().prune()
        await SecretRepository().prune()
        await JobRecord().prune()
        await ProposalRepository().expire()
        await OdooAuthorizations().prune()
