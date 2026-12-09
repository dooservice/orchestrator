"""Every route against every caller, from the route table and the roles' permissions.

Someone with no way in gets the same 404 as for something that does not exist; someone in
with too small a role gets 403; anybody allowed gets past the guard, whatever the handler
then answers with fake data. The application and its callers are built once per module;
a world is rebuilt only for an allowed call that may change it.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
import uuid

from dooservice_kernel.ports import Ports
from httpx import ASGITransport, AsyncClient, Response
import pytest
import pytest_asyncio

from dooservice_orchestrator.modules.orgs.domain import OrgAccess
from dooservice_orchestrator.modules.projects.guards import ProjectGuard
from dooservice_orchestrator.modules.projects.ports import ProjectHoldPort
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport
from dooservice_orchestrator.testing.harness import AppHarness
from dooservice_orchestrator.testing.routes import OrgRule, ProjectRule, Route, RouteTable

from .world import Caller, Sessions, World

pytestmark = pytest.mark.asyncio(loop_scope="module")


@dataclass
class HeldProjects:
    """A hold on the projects named, and none on any other."""

    held: set[uuid.UUID] = field(default_factory=set)

    async def stage_of(self, org_id: uuid.UUID, project_id: uuid.UUID) -> str | None:
        return "restricted" if project_id in self.held else None

    async def stages_of(self, org_id: uuid.UUID, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, str | None]:
        return {project_id: await self.stage_of(org_id, project_id) for project_id in project_ids}


@dataclass
class Matrix:
    client: AsyncClient
    factory: Factory
    sessions: Sessions
    holds: HeldProjects
    shared: World

    async def world_for(self, route: Route, allowed: bool) -> World:
        """Refused calls never reach the handler, so they share one world."""
        if allowed and route.mutates:
            return await World.build(self.factory, self.sessions)
        return self.shared

    async def call(self, route: Route, world: World, **path: str) -> Response:
        """Every route is told the organization; a handler that checks it also gets the rest it needs."""
        rule = route.rule if isinstance(route.rule, OrgRule) else None
        return await self.client.request(
            route.method,
            route.url(world.path_values(**path)),
            params={"org_id": str(world.organization.id), **(rule.query if rule else {})},
            json=rule.body if rule else None,
        )


class Expect:
    """What a refusal by a guard looks like, told apart from what a handler answers."""

    SESSION_CODES = frozenset({"authentication_required", "mfa_unlock_required"})
    PROJECT_GUARD_CODES = SESSION_CODES | {"project_not_found", "permission_denied", "environment_not_found"}
    ORG_GUARD_CODES = SESSION_CODES | {"org_not_found", "org_permission_denied", "agent_not_found"}

    @staticmethod
    def code(response: Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return ""
        return str(body.get("code", "")) if isinstance(body, dict) else ""

    @classmethod
    def past_the_guard(cls, response: Response, codes: frozenset[str]) -> None:
        assert response.status_code not in (401, 403), response.text
        assert cls.code(response) not in codes, response.text

    @classmethod
    def answer(cls, response: Response) -> tuple[int, object]:
        """An error by its code, anything else by its whole body."""
        if response.status_code >= 400:
            return (response.status_code, cls.code(response))
        return (response.status_code, response.json() if response.content else None)

    @classmethod
    def refused(cls, response: Response, status: int, codes: set[str]) -> None:
        assert response.status_code == status, response.text
        assert cls.code(response) in codes, response.text


class Cases:
    TABLE = RouteTable.of(AppHarness(AppHarness.default_config(), FakeTransport()).build()[1])

    @classmethod
    def project(cls) -> list:
        return [
            pytest.param(route, caller, id=f"{route.label} as {caller}")
            for route in cls.TABLE.project_routes()
            for caller in Caller
        ]

    @classmethod
    def org(cls) -> list:
        return [
            pytest.param(route, caller, id=f"{route.label} as {caller}")
            for route in cls.TABLE.org_routes()
            for caller in Caller.org_callers()
        ]

    @classmethod
    def each(cls, routes: list[Route]) -> list:
        return [pytest.param(route, id=route.label) for route in routes]

    @classmethod
    def with_environment(cls) -> list:
        return cls.each([route for route in cls.TABLE.project_routes() if route.names("environment_id")])


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def matrix() -> AsyncGenerator[Matrix]:
    fake_transport = FakeTransport()
    fake_transport.replies["query.environments"] = {"environments": []}
    builder, application = AppHarness(AppHarness.default_config(), fake_transport).build()
    async with builder.lifespan(application):
        holds = HeldProjects()
        Ports.of(application).replace(ProjectHoldPort, holds)
        transport = ASGITransport(app=application, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            factory = Factory(application, client)
            sessions = await Sessions.open(factory)
            shared = await World.build(factory, sessions)
            yield Matrix(client, factory, sessions, holds, shared)


async def test_every_route_says_who_may_call_it() -> None:
    """A new route is guarded by `ProjectGuard` or `OrgGuard`, or added to the table by hand."""
    assert Cases.TABLE.unclassified() == []
    assert Cases.TABLE.stale() == []
    assert Cases.TABLE.unexpectedly_open() == []


@pytest.mark.parametrize(("route", "caller"), Cases.project())
async def test_a_project_route_answers_each_caller(matrix: Matrix, route: Route, caller: Caller) -> None:
    assert isinstance(route.rule, ProjectRule)
    permissions = caller.project_permissions
    allowed = permissions is not None and route.rule.permission in permissions
    world = await matrix.world_for(route, allowed)
    matrix.sessions.act_as(caller)

    response = await matrix.call(route, world)

    if permissions is None:
        Expect.refused(response, 404, {"project_not_found"})
    elif not allowed:
        Expect.refused(response, 403, {"permission_denied"})
    else:
        Expect.past_the_guard(response, Expect.PROJECT_GUARD_CODES)


@pytest.mark.parametrize(("route", "caller"), Cases.org())
async def test_an_organization_route_answers_each_caller(matrix: Matrix, route: Route, caller: Caller) -> None:
    assert isinstance(route.rule, OrgRule)
    role = caller.org_role
    allowed = role is not None and OrgAccess.RANKED.index(role) >= OrgAccess.RANKED.index(route.rule.minimum)
    world = await matrix.world_for(route, allowed)
    matrix.sessions.act_as(caller)

    response = await matrix.call(route, world)

    if role is None:
        Expect.refused(response, 404, {"org_not_found", "agent_not_found"})
    elif not allowed:
        Expect.refused(response, 403, {"org_permission_denied"})
    else:
        Expect.past_the_guard(response, Expect.ORG_GUARD_CODES)


@pytest.mark.parametrize("route", Cases.each(Cases.TABLE.project_routes()))
async def test_a_locked_project_refuses_only_what_the_lock_covers(matrix: Matrix, route: Route) -> None:
    assert isinstance(route.rule, ProjectRule)
    world = await World.build(matrix.factory, matrix.sessions, locked=True)
    matrix.sessions.act_as(Caller.OWNER)

    response = await matrix.call(route, world)

    if route.rule.unlocked:
        Expect.refused(response, 423, {"project_locked"})
    else:
        assert Expect.code(response) != "project_locked", response.text


@pytest.mark.parametrize("route", Cases.each(Cases.TABLE.project_routes()))
async def test_a_project_on_hold_refuses_only_changes(matrix: Matrix, route: Route) -> None:
    """Reading, downloading backups and deleting stay open: the data is the customer's."""
    assert isinstance(route.rule, ProjectRule)
    world = await World.build(matrix.factory, matrix.sessions)
    matrix.holds.held.add(world.project.project_id)
    matrix.sessions.act_as(Caller.OWNER)

    response = await matrix.call(route, world)

    if route.rule.permission in ProjectGuard.changes:
        Expect.refused(response, 423, {"project_on_hold"})
    else:
        assert Expect.code(response) != "project_on_hold", response.text


@pytest.mark.parametrize("route", Cases.with_environment())
async def test_another_projects_environment_answers_as_one_that_does_not_exist(matrix: Matrix, route: Route) -> None:
    """The owner reaches both projects, so only the route can tell them apart: named through
    the wrong project, an environment must be neither read nor acted on, nor even seen busy."""
    world = await World.build(matrix.factory, matrix.sessions)
    matrix.sessions.act_as(Caller.OWNER)

    foreign = await matrix.call(route, world, environment_id=str(world.decoy_environment.environment_id))
    missing = await matrix.call(route, world, environment_id=str(uuid.uuid4()))

    assert Expect.answer(foreign) == Expect.answer(missing), foreign.text


@pytest.mark.parametrize("route", Cases.each(Cases.TABLE.private_routes()))
async def test_a_private_route_refuses_anybody_signed_out(matrix: Matrix, route: Route) -> None:
    matrix.sessions.act_as(None)

    response = await matrix.call(route, matrix.shared)

    assert response.status_code == 401, response.text


@pytest.mark.parametrize("route", Cases.each(Cases.TABLE.fresh_code_routes()))
async def test_a_sensitive_route_asks_for_a_fresh_code(matrix: Matrix, route: Route) -> None:
    """Even the owner, signed in with both factors, types a code again first."""
    matrix.sessions.act_without_a_fresh_code()

    response = await matrix.call(route, matrix.shared)

    Expect.refused(response, 403, {"mfa_unlock_required"})
