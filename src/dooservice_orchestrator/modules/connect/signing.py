"""What the platform signs for an environment's Odoo besides the «Connect» link.

An authorization link, opened by a person signed in to Odoo as themselves, and an operation
the agent carries to Odoo for the user who authorized it. Each names its purpose, so neither
is taken for the other or for a sign-in.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import secrets
from typing import Any

from .constants import AUTHORIZE_PATH, AUTHORIZE_SECONDS, NONCE_BYTES, QUERY_SECONDS
from .keys import ConnectKeys


class OdooSigning:
    def __init__(self, keys: ConnectKeys) -> None:
        self.keys = keys

    def authorize_link(self, host: str, environment_id: str, email: str, request: str, texts: dict[str, str]) -> str:
        """`texts` are the page's words in the person's language; Odoo fills in `{user}` and `{database}`."""
        claims = self.claims("authorize", environment_id, AUTHORIZE_SECONDS) | {
            "host": host,
            "email": email,
            "request": request,
            "texts": texts,
        }
        return f"https://{host}{AUTHORIZE_PATH}?token={self.sign(claims)}"

    def operation(self, environment_id: str, operation: str, values: dict[str, Any]) -> str:
        return self.sign(self.claims("query", environment_id, QUERY_SECONDS) | {"operation": operation} | values)

    @staticmethod
    def claims(purpose: str, environment_id: str, seconds: int) -> dict[str, Any]:
        return {
            "purpose": purpose,
            "environment": environment_id,
            "exp": datetime.now(UTC).timestamp() + seconds,
            "nonce": secrets.token_hex(NONCE_BYTES),
        }

    def sign(self, claims: dict[str, Any]) -> str:
        return self.keys.sign(json.dumps(claims).encode())
