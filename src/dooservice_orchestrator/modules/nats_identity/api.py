"""NATS identities for other modules: the credential service, its settings and the fields that carry a credential."""

from __future__ import annotations

from .config import NatsConfig
from .credential_field import AgentCredential, NatsUserKey
from .dependencies import AgentRequestsDep, CredentialServiceDep
from .service import CredentialService

__all__ = [
    "AgentCredential",
    "AgentRequestsDep",
    "CredentialService",
    "CredentialServiceDep",
    "NatsConfig",
    "NatsUserKey",
]
