from __future__ import annotations

from typing import Annotated

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from ..config import AgentsConfig


class RolloutToken:
    @staticmethod
    def provide_rollout_token(request: Request) -> str:
        return Ports.of(request.app).get(Config).section(AgentsConfig).rollout_token


RolloutTokenDep = Annotated[str, Depends(RolloutToken.provide_rollout_token)]
