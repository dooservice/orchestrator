"""The slug is the public address, never the server's id: it reveals nothing and can be rotated after a leak."""

from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.models import Model


class StatusPageModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    agent_pk = fields.UUIDField(unique=True)
    slug = fields.CharField(max_length=32, unique=True)
    title = fields.CharField(max_length=80, default="")
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "server_status_pages"
