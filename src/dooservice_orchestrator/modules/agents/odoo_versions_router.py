"""Odoo versions come only from the signed release manifest, never named by hand."""

from __future__ import annotations

from dooservice_kernel.http import Schema
from fastapi import APIRouter

from dooservice_orchestrator.modules.identity.api import CurrentUserId

from .dependencies import AgentReleasesDep


class OdooVersion(Schema):
    version: str
    preview: bool


class OdooVersionsResponse(Schema):
    """Newest first. `latest` is what a new project starts on."""

    versions: list[OdooVersion]
    latest: str


class OdooVersionsController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["odoo-versions"])
        self.router.add_api_route("/odoo-versions", self.listed, methods=["GET"], response_model=OdooVersionsResponse)

    async def listed(self, user_id: CurrentUserId, releases: AgentReleasesDep) -> OdooVersionsResponse:
        preview = set(releases.odoo_preview)
        return OdooVersionsResponse(
            versions=[OdooVersion(version=version, preview=version in preview) for version in releases.odoo_versions],
            latest=releases.latest_odoo,
        )
