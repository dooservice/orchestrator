from __future__ import annotations

from dooservice_kernel.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError, RateLimitedError


class McpRequestNotFoundError(NotFoundError):
    code = "mcp_request_not_found"
    title = "Authorization Not Found"

    def __init__(self) -> None:
        super().__init__("this authorization ended or never was; start the connection again from the agent")


class McpGrantNotFoundError(NotFoundError):
    code = "mcp_grant_not_found"
    title = "Connection Not Found"

    def __init__(self) -> None:
        super().__init__("this connection does not exist or is not yours")


class McpOrgClosedError(ForbiddenError):
    code = "mcp_org_closed"
    title = "Agents Turned Off"

    def __init__(self) -> None:
        super().__init__("this organization does not let agents connect; an admin turns it on in its settings")


class McpProjectsRequiredError(BadRequestError):
    code = "mcp_projects_required"
    title = "Projects Required"

    def __init__(self) -> None:
        super().__init__("choose at least one project of the organization the agent may see")


class McpLevelRequiredError(ForbiddenError):
    code = "mcp_level_required"
    title = "Connection Reads Only"

    def __init__(self) -> None:
        super().__init__(
            "this connection may only read; connect the agent again and allow it to work in development and staging"
        )


class McpWorkNotAllowedError(ForbiddenError):
    code = "mcp_work_not_allowed"
    title = "Work Not Allowed"

    def __init__(self) -> None:
        super().__init__("you are not a developer or admin of any chosen project, so the agent may only read")


class McpProductionClosedError(ForbiddenError):
    code = "mcp_production_closed"
    title = "Production Is Closed To Agents"

    def __init__(self) -> None:
        super().__init__("agents do not change production; clone it and work on the copy, or ask a person on the panel")


class McpNotAgentsEnvironmentError(ForbiddenError):
    code = "mcp_not_agents_environment"
    title = "Not This Agent's Environment"

    def __init__(self) -> None:
        super().__init__("an agent deletes only the temporary environments it cloned itself")


class McpTooManyJobsError(RateLimitedError):
    code = "mcp_too_many_jobs"
    title = "Too Many Jobs"

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"agents of this organization already have {limit} jobs running; follow one to its end first",
            {"limit": limit},
        )


class McpProposeNotAllowedError(ForbiddenError):
    code = "mcp_propose_not_allowed"
    title = "Proposing Not Allowed"

    def __init__(self) -> None:
        super().__init__("you are not an admin of any chosen project, so the agent may not propose on production")


class McpNotProductionError(BadRequestError):
    code = "mcp_not_production"
    title = "Not Production"

    def __init__(self) -> None:
        super().__init__("proposals are for production; in development and staging the agent acts by itself")


class McpProposalIncompleteError(BadRequestError):
    code = "mcp_proposal_incomplete"
    title = "Proposal Incomplete"

    def __init__(self, missing: str) -> None:
        super().__init__(f"this action needs {missing}", {"missing": missing})


class McpProposalNotFoundError(NotFoundError):
    code = "mcp_proposal_not_found"
    title = "Proposal Not Found"

    def __init__(self) -> None:
        super().__init__("this proposal does not exist or is not one you can see")


class McpProposalClosedError(ConflictError):
    code = "mcp_proposal_closed"
    title = "Proposal Already Decided"

    def __init__(self) -> None:
        super().__init__("this proposal was already decided or has expired")


class McpOdooUnavailableError(ConflictError):
    code = "mcp_odoo_unavailable"
    title = "Odoo Not Reachable Yet"

    def __init__(self) -> None:
        super().__init__("this server's agent cannot reach Odoo for agents yet; it does once it updates")


class McpProductionDataClosedError(ForbiddenError):
    code = "mcp_production_data_closed"
    title = "Production Data Closed To AI"

    def __init__(self) -> None:
        super().__init__("this organization does not let AI read production; an owner turns it on in its settings")


class McpWorkspacesUnavailableError(ConflictError):
    code = "mcp_workspaces_unavailable"
    title = "Workspaces Not Available Yet"

    def __init__(self) -> None:
        super().__init__("this server's agent cannot open workspaces for agents yet; it can once it updates")


class McpWorkspaceNotFoundError(NotFoundError):
    code = "mcp_workspace_not_found"
    title = "Workspace Not Found"

    def __init__(self) -> None:
        super().__init__("this workspace does not exist, is closed, or was opened by another connection")
