from __future__ import annotations

from dooservice_kernel.errors import ForbiddenError, UnauthorizedError, UnavailableError


class NatsIdentityNotConfiguredError(UnavailableError):
    code = "nats_identity_not_configured"
    title = "NATS Identity Not Configured"

    def __init__(self) -> None:
        super().__init__(
            "cannot issue NATS credentials: set nats.account_signing_key and "
            "nats.account_public_key, or leave nats.mode at 'password'"
        )


class CredentialNotRecognisedError(UnauthorizedError):
    code = "credential_not_recognised"
    title = "Credential Not Recognised"

    def __init__(self, reason: str) -> None:
        super().__init__(f"this credential was not issued by this platform: {reason}")


class AgentNotEntitledError(ForbiddenError):
    code = "agent_not_entitled"
    title = "Agent Not Entitled"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"agent {agent_id} is no longer entitled to credentials")
