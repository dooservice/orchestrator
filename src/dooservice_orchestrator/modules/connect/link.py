"""A one-time, short-lived link that signs in to one environment's Odoo.

`dooservice_connect` opens the Odoo administrator's session; the panel account is never
mapped to an Odoo user. The email is in the claims only so the Odoo log records who came in.
Every Odoo trusts the same key, so the link also names the one environment it opens.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import secrets
import uuid

from .constants import CONNECT_PATH, LINK_SECONDS, NONCE_BYTES
from .keys import ConnectKeys


class ConnectLink:
    def __init__(self, keys: ConnectKeys) -> None:
        self.keys = keys

    def to(self, host: str, email: str, environment_id: uuid.UUID, now: datetime | None = None) -> str:
        moment = now or datetime.now(UTC)
        claims = {
            "host": host,
            "environment": str(environment_id),
            "email": email,
            "exp": moment.timestamp() + LINK_SECONDS,
            "nonce": secrets.token_hex(NONCE_BYTES),
        }
        return f"https://{host}{CONNECT_PATH}?token={self.keys.sign(json.dumps(claims).encode())}"
