from __future__ import annotations

from dooservice_kernel.errors import ConflictError, ForbiddenError, NotFoundError


class SubmoduleNotFoundError(NotFoundError):
    code = "addon_not_found"
    title = "Submodule Not Found"

    def __init__(self, submodule_id: str) -> None:
        super().__init__(f"this environment has no submodule {submodule_id}")


class RepositoryNotVisibleError(ConflictError):
    """Refused before anything is written: declaring a submodule nobody can read breaks the next deploy."""

    code = "addon_unreadable"
    title = "Repository Cannot Be Read"

    def __init__(self, url: str, detail: str) -> None:
        super().__init__(f"{url} cannot be read with the connected account: {detail}")


class NoMainRepositoryError(ConflictError):
    code = "no_main_repository"
    title = "Project Has No Repository"

    def __init__(self, project_name: str) -> None:
        super().__init__(f"{project_name} has no repository of its own, so it cannot declare submodules")


class NoGitHubAccountError(ConflictError):
    code = "no_github_account"
    title = "No GitHub Account Connected"

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} needs an account with access, and this project has none connected")


class UnreadableAddressError(ConflictError):
    """Refused rather than normalized: `file://` and `ext::` reach the server's own disk, and a
    silently rewritten typo declares something nobody asked for.
    """

    code = "unreadable_address"
    title = "Address Not Understood"

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} is neither git@host:owner/repo nor https://host/owner/repo")


class SubmoduleNotDeclaredError(ConflictError):
    """Usually the connected account cannot write in the repository; retrying does not fix it,
    it is done by hand.
    """

    code = "submodule_not_declared"

    def __init__(self, repo_url: str, detail: str = "") -> None:
        super().__init__(f"{repo_url} could not be changed in the project's repository: {detail}")


class SubmoduleAlreadyHereError(ConflictError):
    code = "addon_already_here"

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} is already declared in this environment's branch")


class DeployKeyMissingError(ConflictError):
    """Declaring it before its key is in place would commit a submodule the next deploy cannot read."""

    code = "deploy_key_missing"
    title = "Deploy Key Not Installed"

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} needs its deploy key installed before it is added")


class SubmoduleIsTheProjectError(ConflictError):
    code = "addon_is_the_project"
    title = "Submodule Is The Project"

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} is this project's own repository")


class DeployInProgressError(ConflictError):
    """Refused rather than queued: a second deploy could repeat the first, or deploy an older
    commit after a newer one.
    """

    code = "deploy_in_progress"
    title = "Deployment In Progress"

    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id} is still under way on this environment")


class NewRepositoryNeedsAdminError(ForbiddenError):
    code = "new_repository_needs_admin"
    title = "New Repository Needs Admin"

    def __init__(self, repo: str) -> None:
        super().__init__(f"only an admin of the project brings {repo[:200]} in", {"repo": repo[:200]})
