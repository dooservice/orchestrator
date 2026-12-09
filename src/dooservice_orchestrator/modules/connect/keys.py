"""The key «Connect» links are signed with; every Odoo holds only its public half.

Derived from the master key, or from the session secret while none is configured, so it
needs no storage and survives a restore; agents pick up a new public half on their next
fetch.
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from dooservice_kernel.config import Config

from dooservice_orchestrator.credentials.keys import MasterKey

from .constants import KEY_PURPOSE


class ConnectKeys:
    def __init__(self, secret: str | bytes) -> None:
        material = secret.encode() if isinstance(secret, str) else secret
        seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=KEY_PURPOSE).derive(material)
        self.private = Ed25519PrivateKey.from_private_bytes(seed)

    @classmethod
    def of(cls, config: Config) -> ConnectKeys:
        return cls(MasterKey.of(config) or config.session.secret)

    @property
    def public(self) -> str:
        return base64.b64encode(self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()

    def sign(self, claims: bytes) -> str:
        """`<claims>.<signature>`, base64url without padding, as `dooservice_connect` reads it."""
        encoded = base64.urlsafe_b64encode(claims).decode().rstrip("=")
        signature = base64.urlsafe_b64encode(self.private.sign(encoded.encode())).decode().rstrip("=")
        return f"{encoded}.{signature}"
