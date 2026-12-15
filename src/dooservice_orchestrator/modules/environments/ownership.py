from collections.abc import Callable, Coroutine
from typing import Annotated, Any
import uuid

from fastapi import Depends

from dooservice_orchestrator.modules.access.domain import ProjectRole
from dooservice_orchestrator.modules.bus.api import AgentQueries, AppTransport
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.projects.domain import ProjectAccess
from dooservice_orchestrator.modules.resources.api import UsageRepository
from dooservice_protocol import EnvironmentMode

from .errors import EnvironmentNotFoundError, ProductionNeedsAdminError
from .snapshots import EnvironmentSnapshots

AccessDependency = Callable[..., Coroutine[Any, Any, ProjectAccess]]


class EnvironmentOwnership:
    """Whether the environment a request names belongs to the project it came through.

    Without this, a member of one project could name another project's environment on the same
    server, and the agent, which keys everything by environment, would act on it. The last usage
    reading answers first, then the kept snapshot, and only then the server, so a page of a
    server that is away still opens.
    """

    @classmethod
    async def check(cls, access: ProjectAccess, environment_id: str, transport: JobTransport) -> None:
        await cls.locate(access, environment_id, transport)

    @staticmethod
    async def locate(access: ProjectAccess, environment_id: str, transport: JobTransport) -> EnvironmentMode:
        """The environment's mode, once it is known to be this project's."""
        try:
            wanted = uuid.UUID(environment_id)
        except ValueError as malformed:
            raise EnvironmentNotFoundError(environment_id) from malformed
        reading = await UsageRepository.reading(wanted) or await EnvironmentSnapshots().get(wanted)
        if reading is not None and reading.project_id != access.project_id:
            raise EnvironmentNotFoundError(environment_id)
        if reading is not None and reading.mode in set(EnvironmentMode):
            return EnvironmentMode(reading.mode)
        listed = await AgentQueries(transport).environments(
            access.agent_id, access.mapping.project_name, access.project_id
        )
        found = listed.find(str(wanted))
        if found is None:
            raise EnvironmentNotFoundError(environment_id)
        return found.mode

    @classmethod
    async def ensure_admin_for_production(
        cls, access: ProjectAccess, environment_id: str, transport: JobTransport
    ) -> None:
        if access.membership.role is ProjectRole.ADMIN:
            return
        if await cls.locate(access, environment_id, transport) is EnvironmentMode.PRODUCTION:
            raise ProductionNeedsAdminError()

    @classmethod
    def require(cls, guard: AccessDependency) -> AccessDependency:
        """Runs after the project guard, for routes with the environment in the path."""

        async def dependency(
            environment_id: str, transport: AppTransport, access: Annotated[ProjectAccess, Depends(guard)]
        ) -> ProjectAccess:
            await cls.check(access, environment_id, transport)
            return access

        return dependency
