from __future__ import annotations

from spica.errors.errors import UnavailableError


class EmailNotConfiguredError(UnavailableError):
    code = "email_not_configured"
    title = "Email Not Configured"

    def __init__(self) -> None:
        super().__init__("email sending is not configured on this server")
