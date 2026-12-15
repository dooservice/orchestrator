from __future__ import annotations

from dooservice_kernel.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnavailableError,
)


class StorageNotConfiguredError(NotFoundError):
    code = "storage_not_configured"
    title = "Storage Not Configured"

    def __init__(self) -> None:
        super().__init__("this organization has no storage of its own configured")


class StorageUnreachableError(UnavailableError):
    code = "storage_unreachable"
    title = "Storage Unreachable"

    def __init__(self, reason: str) -> None:
        super().__init__(f"could not reach that bucket with those credentials: {reason}")


class BackupsStayOnTheServerError(ConflictError):
    code = "backups_stay_on_the_server"
    title = "Backups Stay On The Server"

    def __init__(self) -> None:
        super().__init__("this organization's backups are kept on its own server, so there is nowhere to upload one to")


class CopiesNotRemovedError(UnavailableError):
    """The agent keeps its record of the backup and asks again."""

    code = "copies_not_removed"
    title = "Copies Not Removed"

    def __init__(self, backup_id: str, destinations: list[str]) -> None:
        super().__init__(f"backup {backup_id} still has copies in {', '.join(destinations)}; try again later")


class UploadIncompleteError(ConflictError):
    """The copy is failed and the agent sends it again."""

    code = "upload_incomplete"
    title = "Upload Incomplete"

    def __init__(self, backup_id: str, stored: int, sent: int) -> None:
        super().__init__(f"backup {backup_id}: the bucket holds {stored} bytes of the {sent} sent")


class BackupNotYoursError(ForbiddenError):
    code = "backup_not_yours"
    title = "Backup Not Yours"

    def __init__(self, backup_id: str) -> None:
        super().__init__(f"backup {backup_id} belongs to another organization or another server")


class EnvironmentNotOnThisServerError(ForbiddenError):
    code = "environment_not_on_this_server"
    title = "Environment Not On This Server"

    def __init__(self, environment_id: str) -> None:
        super().__init__(f"environment {environment_id} belongs to a project placed on another server")


class StorageEndpointNotAllowedError(BadRequestError):
    code = "storage_endpoint_not_allowed"
    title = "Storage Endpoint Not Allowed"

    def __init__(self, endpoint: str) -> None:
        super().__init__(f"{endpoint} must be an https address on the public internet")


class NothingToExportError(NotFoundError):
    code = "nothing_to_export"
    title = "Nothing To Export"

    def __init__(self, backup_id: str) -> None:
        super().__init__(f"backup {backup_id} has no copy kept as a dump and a file list")


class BackupNotFoundError(NotFoundError):
    """Another project's backup reads the same as a missing one."""

    code = "backup_not_found"
    title = "Backup Not Found"

    def __init__(self, backup_id: str) -> None:
        super().__init__(f"no backup {backup_id[:64]} in this project", {"backup_id": backup_id[:64]})


class VaultFilesRefusedError(ForbiddenError):
    code = "vault_files_refused"
    title = "Vault Files Refused"

    def __init__(self, destination: str) -> None:
        super().__init__(f"{destination} takes no filestore files of this environment in that generation now")
