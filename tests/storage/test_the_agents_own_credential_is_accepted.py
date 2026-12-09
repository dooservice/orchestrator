"""Every route an agent moves a backup through takes the JWT the agent really holds.

From 24.56.0 these routes took a credential of at most 512 characters, and an agent's
JWT is about 1500: every upload, deletion and download was refused with a 422 before
it was read, and the backups stayed on their servers.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import time

from dooservice_kernel.ports import Ports
from dooservice_transport.request_signature import RequestSignature
from dooservice_transport.user_key import UserKey
from fastapi import FastAPI
from httpx import AsyncClient
import pytest

from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.nats_identity.service import CredentialService

AGENT_ID = "vps-7"
BACKUP_ID = "0c5e0f6a-3c1b-4f53-9d7e-1b2a3c4d5e6f"
ENVIRONMENT_ID = "1d6f1a7b-4d2c-4a64-8e8f-2c3b4d5e6f70"
ROUTES = {
    "/api/v2/agents/backup-storage/uploads": {
        "backup_id": BACKUP_ID,
        "environment_id": ENVIRONMENT_ID,
        "project_name": "shop",
        "environment_name": "production",
        "filename": "20261014-030000-full.zip",
        "file_size": 1024,
    },
    "/api/v2/agents/backup-storage/uploads/abort": {"backup_id": BACKUP_ID, "destination": "primary", "upload_id": "u"},
    "/api/v2/agents/backup-storage/uploads/complete": {
        "backup_id": BACKUP_ID,
        "destination": "primary",
        "upload_id": "u",
        "parts": [{"PartNumber": 1, "ETag": "e"}],
        "size_bytes": 1024,
    },
    "/api/v2/agents/backup-storage/downloads": {"backup_id": BACKUP_ID},
    "/api/v2/agents/backup-storage/deletions": {"backup_id": BACKUP_ID},
}


@pytest.mark.parametrize("route", sorted(ROUTES))
async def test_an_agents_jwt_is_read_and_not_refused_for_its_length(
    app: FastAPI, client: AsyncClient, route: str
) -> None:
    await AgentRepository().ensure_registered(AGENT_ID)
    credential = Ports.of(app).get(CredentialService).for_agent(AGENT_ID).jwt
    assert len(credential) > 1000, "the point is a JWT as long as a real one"

    answered = await client.post(route, json={"credential": credential, **ROUTES[route]})

    assert answered.status_code != 422, answered.text


async def test_an_agent_with_its_own_key_is_heard_only_when_it_signs(
    app: FastAPI, client: AsyncClient, tmp_path: Path
) -> None:
    """Its JWT is in every NATS connection; a copy of it no longer downloads a backup."""
    key = UserKey(tmp_path / "nats.seed")
    public_key = key.ensure()
    registered = await AgentRepository().ensure_registered(AGENT_ID)
    await AgentRepository().record_credentials(registered.id, datetime.now(UTC), public_key)
    jwt = Ports.of(app).get(CredentialService).identity_for(AGENT_ID, public_key).jwt
    route = "/api/v2/agents/backup-storage/downloads"
    body = json.dumps({"credential": jwt, **ROUTES[route]}).encode()
    signed = RequestSignature.headers(key.seed(), "POST", route, body, int(time.time()))

    unsigned = await client.post(route, content=body, headers={"Content-Type": "application/json"})
    answered = await client.post(route, content=body, headers={"Content-Type": "application/json", **signed})

    assert unsigned.status_code == 401
    assert answered.status_code != 401, answered.text
