"""Credentials the orchestrator stores and has to replay, encrypted.

`v2:` values are sealed under a key derived from the master key, `v1:` under one derived
from the session secret, from before there was a master key; both are read, and new
values are written as `v2:` once a master key is configured. `rewrap` moves the `v1:`
ones over. The purpose bytes never change: every stored value was sealed under them.
"""

from __future__ import annotations

import base64

from dooservice_kernel.config import Config
from dooservice_kernel.security import SecretCipher
import nacl.encoding
import nacl.hash
import nacl.secret

from .constants import TOKEN_PURPOSE
from .keys import MasterKey


class TokenCipher(SecretCipher):
    MASTER_PREFIX = "v2:"

    def __init__(self, secret: str, master: bytes = b"") -> None:
        super().__init__(secret, TOKEN_PURPOSE)
        self.master = (
            nacl.secret.SecretBox(
                nacl.hash.blake2b(
                    master,
                    digest_size=nacl.secret.SecretBox.KEY_SIZE,
                    person=TOKEN_PURPOSE,
                    encoder=nacl.encoding.RawEncoder,
                )
            )
            if master
            else None
        )

    @classmethod
    def of(cls, config: Config) -> TokenCipher:
        return cls(config.session.secret, MasterKey.of(config))

    def encrypt(self, plaintext: str) -> str:
        if not plaintext or self.master is None:
            return super().encrypt(plaintext)
        return self.MASTER_PREFIX + base64.urlsafe_b64encode(self.master.encrypt(plaintext.encode())).decode()

    def decrypt(self, value: str) -> str:
        if value and value.startswith(self.MASTER_PREFIX):
            if self.master is None:
                raise ValueError("a value sealed under the master key, and no master key configured")
            return self.master.decrypt(base64.urlsafe_b64decode(value[len(self.MASTER_PREFIX) :])).decode()
        return super().decrypt(value)

    def rewrapped(self, value: str) -> str:
        """The same secret sealed under the master key; one already there is returned as it is."""
        if not value or value.startswith(self.MASTER_PREFIX):
            return value
        return self.encrypt(self.decrypt(value))
