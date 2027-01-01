from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from spica.config.config import Config
from spica.modules.ports import Ports

from ..config import AgentsConfig


class RolloutToken:
    @staticmethod
    def provide_rollout_token(request: Request) -> str:
        return Ports.of(request.app).get(Config).section(AgentsConfig).rollout_token


RolloutTokenDep = Annotated[str, Depends(RolloutToken.provide_rollout_token)]
