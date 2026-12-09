from __future__ import annotations

from dooservice_kernel.errors import ConflictError, NotFoundError, UnavailableError


class ConsoleUnsupportedError(ConflictError):
    """Also raised when the agent's live connection holds a JWT without the console subjects,
    which only a reconnect fixes."""

    code = "console_unsupported"
    title = "Console Unsupported"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"server {agent_id} cannot carry consoles yet; update its agent and reconnect it")


class ConsoleEnvironmentNotFoundError(NotFoundError):
    code = "console_environment_not_found"
    title = "Environment Not Found"

    def __init__(self, environment_id: str) -> None:
        super().__init__(f"environment {environment_id} does not exist in this project")


class ConsoleEnvironmentStoppedError(ConflictError):
    code = "console_environment_stopped"
    title = "Environment Not Running"

    def __init__(self, environment_id: str) -> None:
        super().__init__(f"environment {environment_id} is not running; start it before opening a console")


class ConsoleOperatorUnavailableError(ConflictError):
    code = "console_operator_unavailable"
    title = "Console Tools Not Ready"

    def __init__(self, odoo_version: str) -> None:
        super().__init__(f"this server is not ready to run consoles for Odoo {odoo_version} yet; try again shortly")


class ConsoleRefusedError(ConflictError):
    code = "console_refused"
    title = "Console Refused"

    def __init__(self, reason: str) -> None:
        super().__init__(f"the server refused the console: {reason}")


class ConsoleAgentUnreachableError(UnavailableError):
    code = "console_agent_unreachable"
    title = "Server Unreachable"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"server {agent_id} did not answer")


class ConsoleSessionNotFoundError(NotFoundError):
    """Also raised for somebody else's session, so its existence is not disclosed."""

    code = "console_session_not_found"
    title = "Console Session Not Found"

    def __init__(self, session_id: str) -> None:
        super().__init__(f"console session {session_id} is not open")
