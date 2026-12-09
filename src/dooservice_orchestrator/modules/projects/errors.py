from __future__ import annotations

from dooservice_kernel.errors import ConflictError, DomainError, LockedError, NotFoundError


class ProjectLockedError(LockedError):
    code = "project_locked"
    title = "Project Locked"

    def __init__(self, project_id: str) -> None:
        super().__init__(f"project {project_id} is locked; unlock it before destructive operations")


class GitHubRepoNotLinkedError(NotFoundError):
    code = "github_not_linked"
    title = "No GitHub Repository Linked"

    def __init__(self, project_id: str) -> None:
        super().__init__(f"project {project_id} has no linked GitHub repository")


class ProjectNameTakenError(ConflictError):
    """Names are unique platform-wide: every project is a host under the one platform domain."""

    code = "project_name_taken"
    title = "Project Name Taken"

    def __init__(self, name: str, base_domain: str) -> None:
        super().__init__(f"a project named {name} already answers on {base_domain}")


class ProjectNameReservedError(ConflictError):
    code = "project_name_reserved"
    title = "Project Name Reserved"

    def __init__(self, name: str) -> None:
        super().__init__(f"{name} is reserved; choose another name")


class ProjectOnHoldError(DomainError):
    """A held project may only be read, have its backups downloaded, or be deleted until it
    is released. Carries the stage for the panel."""

    status = 423
    code = "project_on_hold"
    title = "Project On Hold"

    def __init__(self, project_id: str, stage: str) -> None:
        super().__init__(f"project {project_id} is held: {stage}", {"stage": stage})
