from __future__ import annotations

import logging

from dooservice_kernel.problems import ProblemRenderer
from dooservice_transport.errors import AgentError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import nats.errors

from .constants import AGENT_ERROR, AGENT_OFFLINE

log = logging.getLogger(__name__)


class BusProblems:
    def __init__(self) -> None:
        self.renderer = ProblemRenderer()

    def register(self, app: FastAPI) -> None:
        app.add_exception_handler(AgentError, self.handle_agent_error)
        app.add_exception_handler(nats.errors.NoRespondersError, self.handle_agent_offline)

    async def handle_agent_error(self, request: Request, error: Exception) -> JSONResponse:
        """The agent's own code and params when it sent them; an agent older than failure codes sends neither."""
        log.warning("agent error on %s: %s", request.url.path, error)
        refused = error if isinstance(error, AgentError) else AgentError(str(error))
        return self.renderer.render(502, refused.code or AGENT_ERROR, "Agent Error", str(error), refused.params)

    async def handle_agent_offline(self, request: Request, error: Exception) -> JSONResponse:
        log.warning("no agent responding on %s", request.url.path)
        return self.renderer.render(502, AGENT_OFFLINE, "Agent Offline", "The agent for this project is not responding")
