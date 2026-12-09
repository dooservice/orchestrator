from __future__ import annotations

from enum import StrEnum
import hashlib
import secrets

from .constants import SECRET_BYTES


class SecretKind(StrEnum):
    CODE = "code"
    ACCESS = "access"
    REFRESH = "refresh"


class Secrets:
    """Tokens, codes and request ids: random, shown once, kept only by their hash."""

    @staticmethod
    def new(prefix: str = "") -> str:
        return prefix + secrets.token_urlsafe(SECRET_BYTES)

    @staticmethod
    def hash(secret: str) -> str:
        return hashlib.sha256(secret.encode()).hexdigest()
