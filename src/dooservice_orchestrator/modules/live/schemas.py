from __future__ import annotations

from dooservice_kernel.http import Schema

from dooservice_orchestrator.modules.identity.api import UserResponse
from dooservice_orchestrator.modules.orgs.api import OrgResponse


class LiveCredentialsResponse(Schema):
    """`subjects` are the only ones the credential may subscribe to; it publishes nothing."""

    nats_ws_url: str
    nats_creds: str
    expires_at: int
    subjects: list[str]


class BootstrapResponse(Schema):
    """What the panel needs before drawing its first page, in one answer."""

    user: UserResponse
    orgs: list[OrgResponse]
    live: LiveCredentialsResponse
