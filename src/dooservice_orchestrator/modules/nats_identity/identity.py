from __future__ import annotations

import msgspec


class AgentIdentity(msgspec.Struct, frozen=True):
    """`jwt` for an agent with its own key, `creds` for one without; an empty `nats_url`
    leaves the agent where it is."""

    expires_at: int
    jwt: str = ""
    creds: str = ""
    nats_url: str = ""

    def delivery(self) -> dict:
        """Shaped as `NatsCredentialsSetArgs` reads it."""
        return msgspec.to_builtins(self)
