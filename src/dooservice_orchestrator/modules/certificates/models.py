"""Only public halves are stored; the server's private key stays on the server.

The ACME account key is a platform secret and is stored encrypted.
"""

from __future__ import annotations

from datetime import datetime
import json
from typing import ClassVar
import uuid

from cryptography import x509
from tortoise import fields
from tortoise.models import Model

from .domain import AgentCertificate


class AcmeAccountModel(Model):
    sealed_columns: ClassVar[tuple[str, ...]] = ("account_key",)

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    directory_url = fields.CharField(max_length=255, unique=True)
    email = fields.CharField(max_length=255, default="")
    account_key = fields.TextField()
    account_url = fields.CharField(max_length=500, default="")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "acme_accounts"


class AgentCertificateModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    agent_pk = fields.UUIDField(unique=True)
    domains = fields.TextField(default="[]")
    certificate = fields.TextField(default="")
    issued_at = fields.DatetimeField(auto_now=True)
    expires_at = fields.DatetimeField(null=True)

    class Meta(Model.Meta):
        table = "agent_certificates"

    def to_struct(self) -> AgentCertificate:
        return AgentCertificate(
            agent_pk=self.agent_pk,
            domains=json.loads(self.domains),
            issued_at=self.issued_at,
            expires_at=self.expires_at,
        )


class CertificateExpiry:
    @staticmethod
    def expiry_of(certificate: str) -> datetime | None:
        try:
            leaf = x509.load_pem_x509_certificate(certificate.encode())
        except ValueError:
            return None
        return leaf.not_valid_after_utc
