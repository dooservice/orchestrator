from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.nats_identity.api import CredentialService
from dooservice_orchestrator.modules.nats_identity.constants import ORG_NOTICES

from .schemas import LiveCredentialsResponse


class LiveCredentials:
    """A person's credential names the organizations they belong to when it is issued, so a
    notice for one organization never reaches anybody outside it."""

    def __init__(self, credentials: CredentialService, transport: JobTransport) -> None:
        self.credentials = credentials
        self.transport = transport

    def issue(self, user_id: uuid.UUID, org_ids: list[uuid.UUID]) -> LiveCredentialsResponse:
        names = sorted(str(org_id) for org_id in org_ids)
        issued = self.credentials.for_notices(str(user_id), names)
        return LiveCredentialsResponse(
            nats_ws_url=self.transport.websocket_url(),
            nats_creds=issued.to_creds_file(),
            expires_at=issued.expires_at,
            subjects=[ORG_NOTICES.format(org_id=name) for name in names],
        )
