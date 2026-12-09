"""The pytest fixtures: a test asks for `client`, `factory`, `app`, `mailer` or `harness` by name."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest

from dooservice_orchestrator.modules.notifications.mailer import Mailer

from .factories import Factory
from .fakes import FakeMailer, FakeTransport
from .harness import AppHarness


@pytest.fixture
def config() -> Config:
    return AppHarness.default_config()


@pytest.fixture
def fake_transport() -> FakeTransport:
    return FakeTransport()


@pytest.fixture
def harness(config: Config, fake_transport: FakeTransport) -> AppHarness:
    return AppHarness(config, fake_transport)


@pytest.fixture
async def app(harness: AppHarness) -> AsyncGenerator[FastAPI]:
    builder, application = harness.build()
    async with builder.lifespan(application):
        yield application


@pytest.fixture
def mailer(app: FastAPI) -> FakeMailer:
    fake_mailer = FakeMailer()
    Ports.of(app).replace(Mailer, fake_mailer)
    return fake_mailer


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
def factory(app: FastAPI, client: AsyncClient) -> Factory:
    return Factory(app, client)
