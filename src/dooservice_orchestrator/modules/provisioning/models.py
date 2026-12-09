from __future__ import annotations

from typing import ClassVar
import uuid

from tortoise import fields
from tortoise.models import Model


class CloudCredentialModel(Model):
    sealed_columns: ClassVar[tuple[str, ...]] = ("token",)

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField(db_index=True)
    cloud = fields.CharField(max_length=32)
    label = fields.CharField(max_length=255, default="")
    token = fields.CharField(max_length=1024)
    token_hint = fields.CharField(max_length=8, default="")
    updated_by = fields.UUIDField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "cloud_credentials"
        unique_together = (("org_id", "cloud"),)


class ProvisionedServerModel(Model):
    """Outlives the provider's record on purpose, so a server that never finished installing stays visible."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    org_id = fields.UUIDField(db_index=True)
    cloud = fields.CharField(max_length=32)
    provider_id = fields.CharField(max_length=64)
    name = fields.CharField(max_length=255)
    region = fields.CharField(max_length=64)
    size = fields.CharField(max_length=64)
    ip = fields.CharField(max_length=45, default="")
    state = fields.CharField(max_length=16, default="creating", db_index=True)
    detail = fields.TextField(default="")
    token_id = fields.UUIDField(null=True)
    created_by = fields.UUIDField()
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "provisioned_servers"
