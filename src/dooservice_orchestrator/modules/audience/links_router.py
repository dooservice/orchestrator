from __future__ import annotations

from fastapi import APIRouter

from .dependencies import AudienceDep
from .schemas import AlertTokenRequest


class AudienceLinksController:
    """Token only, no session: the address following the link may have no account."""

    def __init__(self) -> None:
        self.router = APIRouter(prefix="/alerts/audience", tags=["alerts"])
        self.router.add_api_route("/confirm", self.confirm, methods=["POST"], status_code=204)
        self.router.add_api_route("/leave", self.leave, methods=["POST"], status_code=204)

    async def confirm(self, audience: AudienceDep, body: AlertTokenRequest) -> None:
        await audience.confirm(body.token)

    async def leave(self, audience: AudienceDep, body: AlertTokenRequest) -> None:
        await audience.leave(body.token)
