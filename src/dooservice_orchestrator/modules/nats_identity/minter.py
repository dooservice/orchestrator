"""Signs NATS user credentials in operator mode: issuing an identity is a signature, and
nothing is registered on the NATS server.

The claim format is implemented here rather than taken from the only Python library for
it, which describes itself as not well-tested; this code grants access to the bus.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
import time
from typing import Any

from dooservice_transport.credentials import CredentialsFile
import nkeys

from .constants import JWT_HEADER, USER_SEED_BYTES
from .errors import NatsIdentityNotConfiguredError


class JwtParts:
    @staticmethod
    def _b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _compact(payload: dict[str, Any]) -> bytes:
        return json.dumps(payload, separators=(",", ":")).encode()

    @staticmethod
    def _public_key_of(keypair: nkeys.KeyPair) -> str:
        return keypair.public_key.decode()


@dataclass(frozen=True, slots=True)
class Credentials:
    jwt: str
    seed: str
    public_key: str
    expires_at: int

    def to_creds_file(self) -> str:
        """Its layout is core's: the agent reading it ships separately."""
        return CredentialsFile.render(self.jwt, self.seed)


class CredentialMinter:
    """Holds the account's signing key, never its root key: a leaked signing key is revoked by
    dropping it from the account, a leaked root key means rebuilding the account."""

    def __init__(self, signing_key_seed: str, account_public_key: str) -> None:
        if not signing_key_seed or not account_public_key:
            raise NatsIdentityNotConfiguredError()
        self._signing_key_seed = signing_key_seed.strip().encode()
        self._account_public_key = account_public_key.strip()

    def issue(self, name: str, permissions: dict[str, Any], ttl_seconds: int) -> Credentials:
        """A ttl of zero never expires; only the orchestrator's own identity needs that, since
        nothing renews it."""
        seed, public_key = self._new_user_keypair()
        jwt, expires_at = self.issue_for_key(name, public_key, permissions, ttl_seconds)
        return Credentials(jwt=jwt, seed=seed, public_key=public_key, expires_at=expires_at)

    def issue_for_key(
        self, name: str, public_key: str, permissions: dict[str, Any], ttl_seconds: int
    ) -> tuple[str, int]:
        """For a key whose seed is kept elsewhere, so the private half never travels."""
        issued_at = int(time.time())
        expires_at = issued_at + ttl_seconds if ttl_seconds > 0 else 0
        jwt = self._sign(
            subject=public_key,
            name=name,
            permissions=permissions,
            issued_at=issued_at,
            expires_at=expires_at,
        )
        return jwt, expires_at

    @staticmethod
    def _new_user_keypair() -> tuple[str, str]:
        seed = nkeys.encode_seed(os.urandom(USER_SEED_BYTES), nkeys.PREFIX_BYTE_USER)
        return seed.decode(), JwtParts._public_key_of(nkeys.from_seed(seed))

    def _sign(
        self,
        *,
        subject: str,
        name: str,
        permissions: dict[str, Any],
        issued_at: int,
        expires_at: int,
    ) -> str:
        keypair = nkeys.from_seed(self._signing_key_seed)
        claims: dict[str, Any] = {
            "jti": "",
            "iat": issued_at,
            "iss": JwtParts._public_key_of(keypair),
            "sub": subject,
            "name": name,
            "nats": {
                "issuer_account": self._account_public_key,
                "type": "user",
                "version": 2,
                "subs": -1,
                "data": -1,
                "payload": -1,
                **permissions,
            },
        }
        if expires_at:
            claims["exp"] = expires_at
        claims["jti"] = self._claim_id(claims)

        header = JwtParts._b64(JwtParts._compact(JWT_HEADER))
        body = JwtParts._b64(JwtParts._compact(claims))
        signature = JwtParts._b64(keypair.sign(f"{header}.{body}".encode()))
        return f"{header}.{body}.{signature}"

    @staticmethod
    def _claim_id(claims: dict[str, Any]) -> str:
        body = dict(claims)
        body["jti"] = ""
        digest = hashlib.sha256(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
        return base64.b32encode(digest.digest()).decode().rstrip("=")
