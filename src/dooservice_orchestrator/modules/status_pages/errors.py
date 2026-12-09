from __future__ import annotations

from dooservice_kernel.errors import NotFoundError


class StatusPageNotFoundError(NotFoundError):
    code = "status_page_not_found"
    title = "Status Page Not Found"

    def __init__(self) -> None:
        super().__init__("there is no status page at this address")
