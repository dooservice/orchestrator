from __future__ import annotations

from dooservice_kernel.errors import ConflictError, ForbiddenError, NotFoundError


class WorkersCannotDecreaseError(ConflictError):
    code = "workers_cannot_decrease"
    title = "Workers Cannot Decrease"

    def __init__(self, current: int, requested: int) -> None:
        super().__init__(f"workers can only be increased, not decreased: {current} -> {requested}")


class CustomDomainNotAllowedError(ConflictError):
    code = "custom_domain_not_allowed"
    title = "Custom Domain Not Allowed"

    def __init__(self, domain: str) -> None:
        super().__init__(f"{domain} is under a domain of the platform; use a domain of your own")


class EnvironmentNotFoundError(NotFoundError):
    """Same answer as a missing environment, so a project cannot be used to reach another's."""

    code = "environment_not_found"
    title = "Environment Not Found"

    def __init__(self, environment_id: str) -> None:
        super().__init__(f"environment {environment_id} is not one of this project's")


class ProductionNeedsAdminError(ForbiddenError):
    code = "production_needs_admin"
    title = "Production Needs Admin"

    def __init__(self) -> None:
        super().__init__("only an admin can rebuild or delete the production environment")


class CloneFromBackupUnsupportedError(ConflictError):
    code = "clone_from_backup_unsupported"
    title = "Clone From Backup Unsupported"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"{agent_id} cannot clone from a backup until its agent is updated")


class RestartUnsupportedError(ConflictError):
    code = "restart_unsupported"
    title = "Restart Unsupported"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"{agent_id} cannot restart an environment until its agent is updated")


class ImageRenewalBusyError(ConflictError):
    """A second renewal would recreate the container the first is recreating."""

    code = "image_renewal_busy"
    title = "Already Applying"

    def __init__(self) -> None:
        super().__init__("this environment is already taking its new image")


class EnvironmentWithoutRepositoryError(ConflictError):
    code = "environment_without_repository"
    title = "No Repository"

    def __init__(self) -> None:
        super().__init__("this project has no repository linked, so there is no branch to deploy")
