from __future__ import annotations

import math

from dooservice_kernel.errors import ConflictError, NotFoundError


class InsufficientCapacityError(ConflictError):
    """409: the memory the server can promise is promised to its other environments.

    Carries the figures so a screen can say how much is missing.
    """

    code = "insufficient_capacity"
    title = "Not Enough Room"

    def __init__(self, agent: str, needed_gb: float, free_gb: float) -> None:
        self.agent = agent
        self.needed_gb = needed_gb
        self.free_gb = free_gb
        figures = MemoryFigures(agent, needed_gb, free_gb)
        super().__init__(
            f"{agent} has {figures.free} GB of memory left to promise and this needs {figures.needed} GB",
            figures.params(),
        )


class InsufficientFreeMemoryError(ConflictError):
    """409: there is memory to promise, but what runs is using it right now."""

    code = "insufficient_free_memory"
    title = "Not Enough Free Memory"

    def __init__(self, agent: str, needed_gb: float, free_gb: float) -> None:
        figures = MemoryFigures(agent, needed_gb, free_gb)
        super().__init__(
            f"{agent} has {figures.free} GB of memory free right now and this needs {figures.needed} GB",
            figures.params(),
        )


class MemoryFigures:
    """Rounded against the asker: what is left down, what is needed up."""

    def __init__(self, agent: str, needed_gb: float, free_gb: float) -> None:
        self.agent = agent
        self.free = f"{math.floor(free_gb * 10) / 10:.1f}"
        self.needed = f"{math.ceil(needed_gb * 10) / 10:.1f}"

    def params(self) -> dict[str, str | int]:
        return {"agent": self.agent, "needed": self.needed, "free": self.free}


class WorkersCannotDecreaseError(ConflictError):
    """Shrinking would strand sessions already being served on the agent."""

    code = "workers_cannot_decrease"
    title = "Workers Cannot Decrease"

    def __init__(self, current: int, requested: int) -> None:
        super().__init__(f"this project runs {current} workers; {requested} would be fewer")


class ProjectResourcesNotFoundError(NotFoundError):
    """Means a project was created outside the path that configures it."""

    code = "project_resources_not_found"
    title = "Project Resources Not Found"

    def __init__(self, project_id: str) -> None:
        super().__init__(f"project {project_id} has no resource configuration")


class EnvironmentNotInProjectError(NotFoundError):
    """Another project's environment reads the same as a missing one."""

    code = "environment_not_found"
    title = "Environment Not Found"

    def __init__(self, environment_id: str) -> None:
        super().__init__(f"no environment {environment_id} in this project", {"environment_id": environment_id})
