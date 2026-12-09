"""The platform's master key, apart from the session secret.

Everything the orchestrator stores encrypted, and the key Connect links are signed with,
come from it, each through its own derivation. The session secret then signs cookies and
nothing else, so rotating it signs everybody out and loses nothing. Losing the master key
loses what it encrypts: keep a copy outside the server.
"""

from __future__ import annotations

import base64
import binascii
from typing import ClassVar

from dooservice_kernel.config import Config
import msgspec

from .constants import MASTER_KEY_BYTES


class KeysConfig(msgspec.Struct, forbid_unknown_fields=True):
    """`master`: 32 random bytes in base64. Empty keeps the session secret as the root."""

    section: ClassVar[str] = "keys"

    master: str = ""


class MasterKey:
    @staticmethod
    def of(config: Config) -> bytes:
        """The master key's bytes, or nothing while none is configured."""
        written = config.section(KeysConfig).master.strip()
        if not written:
            return b""
        try:
            key = base64.b64decode(written, validate=True)
        except binascii.Error as error:
            raise ValueError("[keys] master is not base64") from error
        if len(key) != MASTER_KEY_BYTES:
            raise ValueError(f"[keys] master must be {MASTER_KEY_BYTES} bytes")
        return key
