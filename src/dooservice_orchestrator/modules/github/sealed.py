"""Sealing a credential for the one agent that will use it.

The NATS broker sees every message, and so does a backup of this database. A sealed token
opens only with the private key of the agent that published the public key in its heartbeat.
"""

from __future__ import annotations

import base64

import nacl.public


class Sealed:
    @staticmethod
    def of(secret: str, sealing_key: str) -> str:
        """An agent that published no key gets an empty string, never the secret in the clear."""
        if not secret or not sealing_key:
            return ""
        box = nacl.public.SealedBox(nacl.public.PublicKey(base64.b64decode(sealing_key)))
        return base64.b64encode(box.encrypt(secret.encode())).decode()
