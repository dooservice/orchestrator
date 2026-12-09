from __future__ import annotations

import uuid

from tortoise import fields
from tortoise.models import Model


class CollectorRunModel(Model):
    id = fields.UUIDField(primary_key=True, default=uuid.uuid4)
    agent_pk = fields.UUIDField(db_index=True)
    trigger = fields.CharField(max_length=16)
    halted = fields.CharField(max_length=32, default="")
    removed = fields.JSONField(default=list)
    freed_bytes = fields.BigIntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "collector_runs"
        ordering = ("-created_at",)
