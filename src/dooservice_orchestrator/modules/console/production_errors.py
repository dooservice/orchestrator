from __future__ import annotations

from dooservice_kernel.errors import ConflictError, ForbiddenError


class ConsoleProductionAiOffError(ForbiddenError):
    code = "console_production_ai_off"
    title = "AI Off on Production"

    def __init__(self) -> None:
        super().__init__("this organization has not turned on the AI tools on production")


class ConsoleProductionNotAllowedError(ForbiddenError):
    code = "console_production_not_allowed"
    title = "Production Console Not Allowed"

    def __init__(self) -> None:
        super().__init__("this person does not open production's console in this project; anyone may work on a copy")


class ConsoleProductionUnsupportedError(ConflictError):
    code = "console_production_unsupported"
    title = "Server Cannot Open Production Consoles"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"server {agent_id} needs a newer agent to open consoles on production")
