from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.models import Model


class ConnectionModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    project_id = fields.UUIDField(db_index=True)
    environment_id = fields.CharField(max_length=64)
    user_id = fields.UUIDField(db_index=True)
    host = fields.CharField(max_length=253)
    production = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "environment_connections"
