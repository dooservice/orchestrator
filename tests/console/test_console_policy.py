"""An organization's console policy: the AI on production, off until an owner turns it on."""

from __future__ import annotations

from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.testing.factories import Factory

URL = "/api/v2/console/policy"


async def test_the_ai_is_off_until_an_owner_turns_it_on(client, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(owner)
    params = {"org_id": str(organization.id)}

    before = (await client.get(URL, params=params)).json()
    after = (await client.put(URL, params=params, json={"production_ai": True})).json()

    assert before == {"production_ai": False}
    assert after == {"production_ai": True}


async def test_an_administrator_reads_it_but_does_not_change_it(client, factory: Factory) -> None:
    owner = await factory.user("owner@example.com")
    organization = await factory.org(owner)
    admin = await factory.signed_in_user("admin@example.com")
    await factory.org_member(organization, admin, OrgRole.ADMIN)
    params = {"org_id": str(organization.id)}

    assert (await client.get(URL, params=params)).status_code == 200
    assert (await client.put(URL, params=params, json={"production_ai": True})).status_code == 403
