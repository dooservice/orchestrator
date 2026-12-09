from __future__ import annotations

from dooservice_kernel.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
    UnavailableError,
    UpstreamError,
)


class GitHubNotConnectedError(ConflictError):
    code = "github_not_connected"
    title = "GitHub Not Connected"

    def __init__(self) -> None:
        super().__init__("connect your GitHub account first")


class GitHubNotConfiguredError(UnavailableError):
    code = "github_not_configured"
    title = "GitHub Not Configured"

    def __init__(self) -> None:
        super().__init__("the GitHub repos OAuth app is not configured on this server")


class GitHubApiError(UpstreamError):
    code = "github_api_error"
    title = "GitHub API Error"

    def __init__(self, detail: str) -> None:
        super().__init__(f"GitHub API error: {detail}")


class RepoAlreadyExistsError(ConflictError):
    code = "repo_exists"
    title = "Repository Already Exists"

    def __init__(self, name: str) -> None:
        super().__init__(f"repository '{name}' already exists")


class RepoCreationForbiddenError(ForbiddenError):
    code = "repo_creation_forbidden"
    title = "Repository Creation Forbidden"

    def __init__(self) -> None:
        super().__init__("GitHub denied repository creation (insufficient permissions)")


class OwnerTokenMissingError(BadRequestError):
    code = "owner_token_missing"
    title = "Owner Token Missing"

    def __init__(self) -> None:
        super().__init__("the project owner has no GitHub connection")


class WebhookSignatureError(UnauthorizedError):
    code = "invalid_webhook_signature"
    title = "Invalid Webhook Signature"

    def __init__(self) -> None:
        super().__init__("the webhook signature does not match")


class WebhookNotConfiguredError(UnavailableError):
    code = "webhooks_not_configured"
    title = "Webhooks Not Configured"

    def __init__(self) -> None:
        super().__init__("GitHub webhooks are not configured on this server")


class InvalidGitHubNameError(BadRequestError):
    code = "invalid_github_name"
    title = "Invalid GitHub Name"

    def __init__(self, kind: str, value: str) -> None:
        super().__init__(f"not a valid {kind}: {value[:100]}", {"kind": kind})


class RepoNotAccessibleError(ForbiddenError):
    """A repository the person linking it cannot push to, or that is not the one they named."""

    code = "repo_not_accessible"
    title = "Repository Not Accessible"

    def __init__(self, repo_full_name: str) -> None:
        super().__init__(f"you cannot push to {repo_full_name[:200]} on GitHub", {"repo": repo_full_name[:200]})
