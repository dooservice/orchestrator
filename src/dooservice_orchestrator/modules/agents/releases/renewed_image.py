"""Records an environment's new image from its job result, before the job is marked
completed, so a screen reloading on «done» already shows it without waiting for a heartbeat."""

from __future__ import annotations

import uuid

import msgspec

from ..domain import AgentPlatform
from ..models import AgentModel


class RenewedImage:
    @staticmethod
    async def take(agent_pk: uuid.UUID, result: dict) -> None:
        environment_id, revision = str(result.get("environment_id") or ""), str(result.get("revision") or "")
        agent = await AgentModel.get_or_none(id=agent_pk)
        if agent is None or not environment_id or not revision or not agent.platform:
            return
        platform = msgspec.json.decode(agent.platform, type=AgentPlatform)
        revisions = {**platform.environment_revisions, environment_id: revision}
        pinned = set(platform.odoo_revisions.values())
        pending = [
            item for item in platform.environments_pending_image if item != environment_id or revision not in pinned
        ]
        updated = msgspec.structs.replace(platform, environment_revisions=revisions, environments_pending_image=pending)
        await AgentModel.filter(id=agent_pk).update(platform=msgspec.json.encode(updated).decode())
