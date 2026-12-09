"""What the platform has published into its zone, and on whose behalf.

`label` is the part the platform decides and never changes; `fqdn` is what exists in the
zone now. Keeping both lets a change of base domain be a rename rather than a guess.
"""

from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.models import Model


class PublishedHostnameModel(Model):
    """A name this platform published, and where it points."""

    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    label = fields.CharField(max_length=255)
    fqdn = fields.CharField(max_length=255, unique=True)
    target = fields.CharField(max_length=45, default="")
    owner_kind = fields.CharField(max_length=32)
    owner_id = fields.CharField(max_length=64)
    project_id = fields.UUIDField(null=True, db_index=True)
    agent_pk = fields.UUIDField(null=True, db_index=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "published_hostnames"
        unique_together = (("owner_kind", "owner_id"),)
