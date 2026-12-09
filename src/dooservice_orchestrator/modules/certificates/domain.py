from __future__ import annotations

from datetime import datetime
import uuid

import msgspec


class AgentCertificate(msgspec.Struct):
    agent_pk: uuid.UUID
    domains: list[str]
    issued_at: datetime
    expires_at: datetime | None
