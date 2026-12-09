from __future__ import annotations

import uuid

from dooservice_transport.credentials import CredentialsFile
from fastapi import FastAPI
from httpx import AsyncClient
import msgspec

from dooservice_orchestrator.modules.jobs.events import JobChanged
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.testing.factories import Factory
from dooservice_orchestrator.testing.fakes import FakeTransport


async def test_a_panel_hears_only_the_organizations_its_person_belongs_to(
    client: AsyncClient, factory: Factory
) -> None:
    stranger = await factory.user("stranger@example.com")
    elsewhere = await factory.org(stranger)
    member = await factory.signed_in_user("member@example.com")
    team = await factory.org(await factory.user("owner@example.com"))
    await factory.org_member(team, member, OrgRole.VIEWER)

    response = await client.get("/api/v2/me/bootstrap")

    assert response.status_code == 200
    body = response.json()
    jwt = CredentialsFile.read_jwt(body["live"]["nats_creds"])
    assert jwt is not None
    publish, subscribe = CredentialsFile.grants(jwt)
    assert subscribe == set(body["live"]["subjects"]) == {f"ui.{org['id']}.>" for org in body["orgs"]}
    assert f"ui.{team.id}.>" in subscribe
    assert f"ui.{elsewhere.id}.>" not in subscribe
    assert publish == set()
    assert CredentialsFile.claims_of(jwt)["nats"]["pub"] == {"deny": [">"]}


async def test_a_job_is_announced_only_to_the_organization_owning_its_server(
    app: FastAPI, factory: Factory, fake_transport: FakeTransport
) -> None:
    owner = await factory.user("owner@example.com")
    team = await factory.org(owner)
    await factory.org(await factory.user("other@example.com"))
    agent = await factory.agent(owner_org_id=team.id)
    job_id = uuid.uuid4()

    await app.state.events.publish(JobChanged(job_id, agent.id, "completed", ""))

    [(subject, payload)] = fake_transport.announcements
    assert subject == f"ui.{team.id}.job.updated"
    assert msgspec.json.decode(payload) == {
        "id": str(job_id),
        "status": "completed",
        "agent_pk": str(agent.id),
        "environment_id": "",
    }
