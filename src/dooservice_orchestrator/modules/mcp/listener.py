from __future__ import annotations

import asyncio

from .server import DooserviceMcp


class McpSessions:
    """Runs the MCP server's session manager for as long as the application runs: a server
    mounted inside FastAPI does not get its own lifespan. It runs in a task of its own, as it
    must be left in the task it was entered in."""

    def __init__(self, mcp: DooserviceMcp) -> None:
        self.mcp = mcp
        self.stopping = asyncio.Event()
        self.running: asyncio.Task[None] | None = None

    async def start(self) -> None:
        started = asyncio.Event()
        self.running = asyncio.create_task(self.run(started), name="mcp sessions")
        await started.wait()

    async def run(self, started: asyncio.Event) -> None:
        async with self.mcp.server.session_manager.run():
            started.set()
            await self.stopping.wait()

    async def stop(self) -> None:
        self.stopping.set()
        if self.running is not None:
            await self.running
