"""The link a person opens to authorize their Odoo user: short where the AI shows it, signed when
opened, so the address, the person and the page's words in their language are decided here then."""

from __future__ import annotations

import uuid

from dooservice_kernel.config import Config
from dooservice_kernel.ports import Ports

from dooservice_orchestrator.modules.connect.api import ConnectKeys, OdooSigning
from dooservice_orchestrator.modules.domains.api import PublishedHostnameRepository
from dooservice_orchestrator.modules.domains.domain import HostnameOwner
from dooservice_orchestrator.modules.identity.api import UserRepository
from dooservice_orchestrator.modules.notifications.api import EmailTemplates

from .constants import AUTHORIZE_LINK_PATH, AUTHORIZE_TEXTS
from .errors import McpOdooAddressMissingError
from .models import OdooAuthorizationModel
from .repository import OdooAuthorizations


class OdooAuthorizeLinks:
    def __init__(self, ports: Ports) -> None:
        self.ports = ports

    async def offer(self, user_id: uuid.UUID, project_id: uuid.UUID, environment_id: str, client_name: str) -> str:
        """The short link for the person's waiting request here, opened now when there is none."""
        await self.address(project_id, environment_id)
        authorizations = OdooAuthorizations()
        row = await authorizations.pending(user_id, environment_id)
        if row is None:
            row = await authorizations.open(user_id, project_id, environment_id, client_name)
        base = self.ports.get(Config).server.public_url.rstrip("/")
        return base + AUTHORIZE_LINK_PATH.format(request=row.request)

    async def signed(self, row: OdooAuthorizationModel) -> str:
        host = await self.address(row.project_id, row.environment_id)
        user = await UserRepository().get(row.user_id)
        templates = self.ports.get(EmailTemplates)
        kept = {"client": row.client_name, "user": "{user}", "database": "{database}"}
        texts = {key: templates.text(user.language, f"mcp.authorize.{key}", **kept) for key in AUTHORIZE_TEXTS}
        signing = OdooSigning(self.ports.get(ConnectKeys))
        return signing.authorize_link(host, row.environment_id, user.email, row.request, texts)

    @staticmethod
    async def address(project_id: uuid.UUID, environment_id: str) -> str:
        published = await PublishedHostnameRepository.find(HostnameOwner.ENVIRONMENT, environment_id)
        if published is None or published.project_id != project_id:
            raise McpOdooAddressMissingError()
        return published.fqdn
