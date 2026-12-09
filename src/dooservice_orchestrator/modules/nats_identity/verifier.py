"""Reads back a JWT this orchestrator signed for an agent: the agent in its name, the key in
its subject, and its expiry.

A JWT is not a secret, it travels in every NATS connection: it says who is claimed, and only
a request signed by the named key's seed proves possession. A lapsed identity is accepted
only by renewal, within a grace period.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from typing import Any

from dooservice_transport.credentials import CredentialsFile
import msgspec
import nkeys

from .constants import AGENT_NAME_PREFIX
from .errors import CredentialNotRecognisedError


class JwtSegments:
    @staticmethod
    def _decode_segment(segment: str) -> bytes:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


class AgentClaims(msgspec.Struct, frozen=True):
    """`expires_at` 0 means never."""

    agent_id: str
    public_key: str
    expires_at: int


class CredentialVerifier:
    def __init__(self, signing_key_seed: str) -> None:
        self._keypair = nkeys.from_seed(signing_key_seed.strip().encode())

    def agent_id_of(self, document: str) -> str:
        return self.claims_of(document).agent_id

    def current_claims(self, document: str, grace_seconds: int = 0, now: int | None = None) -> AgentClaims:
        claims = self.claims_of(document)
        moment = int(time.time()) if now is None else now
        if claims.expires_at and claims.expires_at + grace_seconds < moment:
            raise CredentialNotRecognisedError("it has expired")
        return claims

    def claims_of(self, document: str) -> AgentClaims:
        """Takes the whole `.creds` document or the bare JWT."""
        jwt = CredentialsFile.read_jwt(document)
        if jwt is None:
            raise CredentialNotRecognisedError("no JWT found")
        claims = self._verified_claims(jwt)
        name = claims.get("name", "")
        if not isinstance(name, str) or not name.startswith(AGENT_NAME_PREFIX):
            raise CredentialNotRecognisedError("not an agent credential")
        expiry = claims.get("exp", 0)
        return AgentClaims(
            agent_id=name.removeprefix(AGENT_NAME_PREFIX),
            public_key=str(claims.get("sub", "")),
            expires_at=expiry if isinstance(expiry, int) else 0,
        )

    def _verified_claims(self, jwt: str) -> dict[str, Any]:
        try:
            header, body, signature = jwt.strip().split(".")
            payload = json.loads(JwtSegments._decode_segment(body))
            self._keypair.verify(f"{header}.{body}".encode(), JwtSegments._decode_segment(signature))
        except (ValueError, binascii.Error, json.JSONDecodeError) as error:
            raise CredentialNotRecognisedError("malformed credential") from error
        except nkeys.NkeysError as error:
            raise CredentialNotRecognisedError("signature does not verify") from error
        if not isinstance(payload, dict):
            raise CredentialNotRecognisedError("malformed credential")
        return payload
