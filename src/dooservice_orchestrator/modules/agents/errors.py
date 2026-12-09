from __future__ import annotations

from dooservice_kernel.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    UnavailableError,
)


class AgentNotFoundError(NotFoundError):
    code = "agent_not_found"
    title = "Agent Not Found"

    def __init__(self, identifier: str) -> None:
        super().__init__(f"agent {identifier} does not exist")


class AgentHasProjectsError(ConflictError):
    code = "agent_has_projects"
    title = "Agent Still Hosts Projects"

    def __init__(self, agent_pk: str) -> None:
        super().__init__(f"agent {agent_pk} still hosts projects; delete or migrate them first")


class EnrollmentTokenInvalidError(UnauthorizedError):
    """Same answer for unknown, expired and used tokens: an unauthenticated caller learns nothing."""

    code = "enrollment_token_invalid"
    title = "Invalid Enrollment Token"

    def __init__(self) -> None:
        super().__init__("this enrollment token is not valid")


class EnrollmentTokenNotFoundError(NotFoundError):
    code = "enrollment_token_not_found"
    title = "Enrollment Token Not Found"

    def __init__(self, token_id: str) -> None:
        super().__init__(f"no revocable enrollment token {token_id} in this organization")


class AgentAlreadyOwnedError(ConflictError):
    code = "agent_already_owned"
    title = "Agent Already Owned"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"agent {agent_id} already belongs to another organization")


class AgentIdRetiredError(ForbiddenError):
    code = "agent_id_retired"
    title = "Server Name Retired"

    def __init__(self, agent_id: str, usable_from: str) -> None:
        super().__init__(
            f"a server named {agent_id} was removed recently; its name can be used again from "
            f"{usable_from}, or enroll this one under another name with --name"
        )


class AgentNotUsableError(ForbiddenError):
    code = "agent_not_usable"
    title = "Agent Not Usable"

    def __init__(self, agent_pk: str) -> None:
        super().__init__(f"agent {agent_pk} is not available to this organization")


class AgentOfflineError(UnavailableError):
    code = "agent_offline"
    title = "Agent Offline"

    def __init__(self, agent_pk: str) -> None:
        super().__init__(f"agent {agent_pk} is offline")


class ServerDomainTakenError(ConflictError):
    """Two servers under one domain would silently overwrite each other's records."""

    code = "server_domain_taken"
    title = "Domain Already In Use"

    def __init__(self, domain: str) -> None:
        super().__init__(f"another server already answers under {domain}")


class AgentUpdateRequiredError(ConflictError):
    code = "agent_update_required"
    title = "Agent Update Required"

    def __init__(self, agent_id: str, version: str, min_version: str) -> None:
        super().__init__(
            f"agent {agent_id} runs {version or 'an unknown version'}; {min_version} or later is required",
            {"version": version, "min_version": min_version},
        )


class RolloutTokenInvalidError(UnauthorizedError):
    """Also raised when no token is configured."""

    code = "rollout_token_invalid"
    title = "Invalid Rollout Token"

    def __init__(self) -> None:
        super().__init__("this rollout token is not valid")


class ImageRenewalUnavailableError(ConflictError):
    code = "image_renewal_unavailable"
    title = "The Server Cannot Renew Images Yet"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"{agent_id} runs an agent too old to take a new Odoo image on request")


class AgentUpdateInProgressError(ConflictError):
    code = "agent_update_in_progress"
    title = "Agent Update In Progress"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"agent {agent_id} is already updating")


class AgentBusyError(ConflictError):
    code = "agent_busy"
    title = "Server Busy"

    def __init__(self, agent_id: str, kinds: list[str]) -> None:
        super().__init__(f"{agent_id} is running {', '.join(kinds)}", {"count": len(kinds)})


class AgentCannotUpdateError(ConflictError):
    code = "agent_cannot_update"
    title = "Agent Cannot Update Itself"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"agent {agent_id} reports no version and cannot update itself")


class InvalidWindowError(BadRequestError):
    code = "invalid_window"
    title = "Empty Update Window"

    def __init__(self, hour: int) -> None:
        super().__init__(f"a window from {hour}:00 to {hour}:00 is empty", {"hour": hour})


class OdooVersionUnsupportedError(BadRequestError):
    code = "odoo_version_unsupported"
    title = "Odoo Version Not Available"

    def __init__(self, version: str, offered: list[str]) -> None:
        super().__init__(f"Odoo {version or '(none)'} is not on the platform; it offers {', '.join(offered)}")


class SharedApplyUnavailableError(ConflictError):
    code = "shared_apply_unavailable"
    title = "Apply Now Unavailable"

    def __init__(self) -> None:
        super().__init__("this server cannot replace its shared containers when asked yet; update its agent")


class SharedApplyBusyError(ConflictError):
    code = "shared_apply_busy"
    title = "Already Applying"

    def __init__(self) -> None:
        super().__init__("this server is already replacing its shared containers")
