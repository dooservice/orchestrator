from __future__ import annotations

from collections.abc import Mapping

from dooservice_kernel.config import Config
from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved, EnvironmentsGone

from .keys import ConnectKeys
from .models import ConnectionModel
from .router import ConnectController


class ConnectModule(Module):
    name = "connect"
    provides = (ConnectKeys,)
    orm_model_modules = ("dooservice_orchestrator.modules.connect.models",)

    def __init__(self) -> None:
        self.routers = (ConnectController().router,)

    def subscriptions(self) -> Mapping[type, Handler]:
        return {EnvironmentRemoved: self.environment_removed, EnvironmentsGone: self.environments_gone}

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await self.forget_environments(frozenset({event.environment_id}))

    async def environments_gone(self, event: EnvironmentsGone) -> None:
        await self.forget_environments(event.environment_ids)

    @staticmethod
    async def forget_environments(environment_ids: frozenset[str]) -> None:
        await ConnectionModel.filter(environment_id__in=list(environment_ids)).delete()

    async def on_startup(self, app: FastAPI) -> None:
        config = Ports.of(app).get(Config)
        Ports.of(app).provide(ConnectKeys, ConnectKeys.of(config))
