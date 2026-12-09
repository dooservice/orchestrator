"""Per-identity NATS credentials: every agent and every browser watching a job connects
with a JWT that carries its own permissions."""

from __future__ import annotations

from .errors import NatsIdentityNotConfiguredError
from .minter import CredentialMinter, Credentials
from .service import CredentialService

__all__ = [
    "CredentialMinter",
    "CredentialService",
    "Credentials",
    "NatsIdentityNotConfiguredError",
]
