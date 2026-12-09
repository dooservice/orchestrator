from __future__ import annotations

from dooservice_kernel.errors import ForbiddenError, NotFoundError


class ProjectNotFoundError(NotFoundError):
    """Also raised for non-members, so membership cannot probe which projects exist."""

    code = "project_not_found"
    title = "Project Not Found"

    def __init__(self, project_id: str) -> None:
        super().__init__(f"project {project_id} does not exist")


class PermissionDeniedError(ForbiddenError):
    code = "permission_denied"
    title = "Permission Denied"

    def __init__(self, permission: str, role: str) -> None:
        super().__init__(f"role '{role}' is not allowed to '{permission}'")
