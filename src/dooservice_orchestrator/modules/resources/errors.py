from __future__ import annotations

import math

from dooservice_kernel.errors import ConflictError, NotFoundError


class InsufficientCapacityError(ConflictError):
    """409: the answer is a smaller ask or a bigger server.

    Carries the figures so a screen can say how much is missing.
    """

    code = "insufficient_capacity"
    title = "Not Enough Room"

    def __init__(self, agent: str, needed_gb: float, free_gb: float) -> None:
        self.agent = agent
        self.needed_gb = needed_gb
        self.free_gb = free_gb
        free = f"{math.floor(free_gb * 10) / 10:.1f}"
        needed = f"{math.ceil(needed_gb * 10) / 10:.1f}"
        super().__init__(
            f"{agent} has {free} GB of memory left to promise and this needs {needed} GB",
            {"agent": agent, "needed": needed, "free": free},
        )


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
