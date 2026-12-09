from __future__ import annotations

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Module
from fastapi import FastAPI

from .keys import ConnectKeys
from .router import ConnectController


class ConnectModule(Module):
    name = "connect"
    provides = (ConnectKeys,)
    orm_model_modules = ("dooservice_orchestrator.modules.connect.models",)

    def __init__(self) -> None:
        self.routers = (ConnectController().router,)

    async def on_startup(self, app: FastAPI) -> None:
        config = Ports.of(app).get(Config)
        Ports.of(app).provide(ConnectKeys, ConnectKeys.of(config))
