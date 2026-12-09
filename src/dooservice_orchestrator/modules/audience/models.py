"""Alert recipients beyond owners and admins, and their levels.

An added address hears nothing until it confirms by link, so a typo never leaks alerts to a stranger;
the same token lets it leave from any alert. No `alert_member_levels` row means the member hears everything.
"""

from __future__ import annotations

from tortoise import fields
from tortoise.models import Model


class AlertRecipientModel(Model):
    id = fields.UUIDField(primary_key=True)
    org_id = fields.UUIDField(db_index=True)
    email = fields.CharField(max_length=320)
    language = fields.CharField(max_length=8, default="es")
    level = fields.CharField(max_length=16, default="all")
    token = fields.CharField(max_length=64, unique=True)
    confirmed_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta(Model.Meta):
        table = "alert_recipients"
        unique_together = (("org_id", "email"),)


class AlertMemberLevelModel(Model):
    id = fields.UUIDField(primary_key=True)
    org_id = fields.UUIDField()
    user_id = fields.UUIDField()
    level = fields.CharField(max_length=16, default="all")

    class Meta(Model.Meta):
        table = "alert_member_levels"
        unique_together = (("org_id", "user_id"),)
