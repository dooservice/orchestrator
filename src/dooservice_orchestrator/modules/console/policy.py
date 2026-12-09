"""Whether an organization lets the AI into its production consoles. Off until an owner
turns it on: the AI reads real customers' data and sends it to the user's AI provider."""

from __future__ import annotations

import uuid

from dooservice_kernel.http import Schema
import msgspec
from tortoise import fields
from tortoise.models import Model


class ConsolePolicyModel(Model):
    org_id = fields.UUIDField(primary_key=True)
    production_ai = fields.BooleanField(default=False)
    updated_by = fields.UUIDField(null=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta(Model.Meta):
        table = "console_policies"


class ConsolePolicy(msgspec.Struct, frozen=True):
    production_ai: bool = False


class ConsolePolicySchema(Schema):
    production_ai: bool


class ConsolePolicies:
    async def of(self, org_id: uuid.UUID) -> ConsolePolicy:
        row = await ConsolePolicyModel.get_or_none(org_id=org_id)
        return ConsolePolicy(row.production_ai) if row else ConsolePolicy()

    async def set(self, org_id: uuid.UUID, policy: ConsolePolicy, by: uuid.UUID) -> ConsolePolicy:
        await ConsolePolicyModel.update_or_create(
            org_id=org_id, defaults={"production_ai": policy.production_ai, "updated_by": by}
        )
        return policy
