"""What the log keeps of requests: nothing of a monitor's polling, and the time of a slow one."""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dooservice_orchestrator.constants import CHATTY_LOGGERS, QUIET_PATH_PREFIX, SLOW_REQUEST_SECONDS

log = logging.getLogger(__name__)


class QuietHealthChecks(logging.Filter):
    """Reads uvicorn's access record: `(client, method, path, http_version, status)`."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True
        path, status = str(args[2]), args[4]
        return not (path.startswith(QUIET_PATH_PREFIX) and isinstance(status, int) and status < 400)


class SlowRequests:
    """Timed to the start of the answer, so a stream held open is not slow."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()

        async def timed(message: Message) -> None:
            if message["type"] == "http.response.start":
                took = time.monotonic() - started
                if took >= SLOW_REQUEST_SECONDS:
                    log.warning(
                        "slow request: %s %s %s in %.1f s", scope["method"], scope["path"], message["status"], took
                    )
            await send(message)

        await self.app(scope, receive, timed)


class RequestLogs:
    @staticmethod
    def install(app: FastAPI) -> None:
        for name in CHATTY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)
        logging.getLogger("uvicorn.access").addFilter(QuietHealthChecks())
        app.add_middleware(SlowRequests)
