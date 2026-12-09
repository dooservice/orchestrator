from __future__ import annotations

import asyncio
import contextvars

from dooservice_kernel.errors import ConflictError
from dooservice_kernel.http import Schema
from dooservice_kernel.registry import Module
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient

from dooservice_orchestrator.testing.harness import AppHarness


class DemoReply(Schema):
    value: str


class DemoError(ConflictError):
    code = "demo_conflict"
    title = "Demo Conflict"


class StubListener:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


class StubModule(Module):
    name = "stub"

    def __init__(self) -> None:
        self.startup_ran = False
        self.listener = StubListener()
        router = APIRouter()
        router.add_api_route("/demo", self.demo, methods=["GET"], response_model=DemoReply)
        router.add_api_route("/demo-conflict", self.conflict, methods=["GET"], response_model=DemoReply)
        router.add_api_route("/demo-crash", self.crash, methods=["GET"], response_model=DemoReply)
        self.routers = (router,)

    async def demo(self) -> DemoReply:
        return DemoReply(value="ok")

    async def conflict(self) -> DemoReply:
        raise DemoError("already exists")

    async def crash(self) -> DemoReply:
        raise RuntimeError("boom")

    def listeners(self, app: FastAPI) -> tuple[StubListener, ...]:
        return (self.listener,)

    async def on_startup(self, app: FastAPI) -> None:
        self.startup_ran = True


async def test_boot_health_and_module_assembly(harness: AppHarness) -> None:
    module = StubModule()
    builder, app = harness.build(modules=(module,))
    async with builder.lifespan(app):
        assert module.startup_ran
        assert module.listener.started
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            ready = await client.get("/health/ready")
            assert ready.status_code == 200
            assert ready.json()["checks"] == {"database": "ok", "nats": "ok"}
            demo = await client.get("/api/v2/demo")
            assert demo.status_code == 200
            assert demo.json() == {"value": "ok"}
            assert "x-request-id" in demo.headers
    assert module.listener.stopped
    assert not harness.transport.connected


async def test_ready_probe_survives_a_foreign_task_context(harness: AppHarness) -> None:
    """Under uvicorn the lifespan runs in its own task, so request handlers never
    inherit the contextvar that Tortoise.init() sets — they must reach the ORM
    through the global fallback. Reproduce that by issuing the request from a task
    created out of a context captured *before* the database was initialised."""
    clean_context = contextvars.copy_context()
    builder, app = harness.build(modules=())

    async def probe() -> int:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return (await client.get("/health/ready")).status_code

    async with builder.lifespan(app):
        status = await asyncio.get_running_loop().create_task(probe(), context=clean_context)
    assert status == 200


async def test_domain_error_renders_problem_details(harness: AppHarness) -> None:
    builder, app = harness.build(modules=(StubModule(),))
    async with (
        builder.lifespan(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/api/v2/demo-conflict")
    assert response.status_code == 409
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["code"] == "demo_conflict"
    assert body["title"] == "Demo Conflict"
    assert body["detail"] == "already exists"
    assert body["status"] == 409
    assert body["request_id"] == response.headers["x-request-id"]


async def test_unexpected_error_hides_detail(harness: AppHarness) -> None:
    builder, app = harness.build(modules=(StubModule(),))
    async with (
        builder.lifespan(app),
        AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as client,
    ):
        response = await client.get("/api/v2/demo-crash")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert "boom" not in body["detail"]


async def test_not_ready_without_the_bus(harness: AppHarness) -> None:
    """Every job, heartbeat and result crosses NATS; answering HTTP without it is not ready."""
    builder, app = harness.build(modules=())
    async with builder.lifespan(app):
        harness.transport.connection.is_connected = False
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ready = await client.get("/health/ready")

    assert ready.status_code == 503
    assert ready.json()["code"] == "bus_disconnected"
