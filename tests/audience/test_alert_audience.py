"""Who hears an organization's alerts: added addresses once confirmed, and each operator at their level."""

from __future__ import annotations

from dooservice_orchestrator.modules.alerts.domain import AlertSeverity
from dooservice_orchestrator.modules.alerts.models import AlertDeliveryModel
from dooservice_orchestrator.modules.audience.domain import AlertLevel
from dooservice_orchestrator.modules.audience.models import AlertRecipientModel
from dooservice_orchestrator.modules.audience.recipients import OrgAudience
from dooservice_orchestrator.modules.orgs.repository import OrganizationRepository
from dooservice_orchestrator.testing.factories import Factory

from ..alerts.test_alerts import RecordingMailer, service


def test_a_level_is_a_floor_on_severity() -> None:
    assert AlertLevel.ALL.hears(AlertSeverity.WARNING)
    assert AlertLevel.CRITICAL.hears(AlertSeverity.CRITICAL)
    assert not AlertLevel.CRITICAL.hears(AlertSeverity.WARNING)
    assert not AlertLevel.NONE.hears(AlertSeverity.CRITICAL)
    assert AlertLevel.CRITICAL.hears(None), "a test reaches everyone who hears anything"


async def test_an_added_address_hears_nothing_until_it_confirms(client, factory: Factory, mailer) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    params = {"org_id": str(organization.id)}

    added = await client.post("/api/v2/alerts/audience", params=params, json={"email": "Ops@Client.com"})

    assert added.status_code == 201
    assert added.json()["email"] == "ops@client.com"
    assert added.json()["confirmed"] is False
    assert mailer.messages[-1][0] == "ops@client.com"
    assert mailer.messages[-1][1].startswith("[CUENTA] ")
    audience = OrgAudience(OrganizationRepository())
    assert [person.address for person in await audience.everyone(organization.id)] == ["owner@example.com"]

    row = await AlertRecipientModel.get(email="ops@client.com")
    assert (await client.post("/api/v2/alerts/audience/confirm", json={"token": row.token})).status_code == 204

    assert [person.address for person in await audience.everyone(organization.id)] == [
        "owner@example.com",
        "ops@client.com",
    ]
    assert (await client.post("/api/v2/alerts/audience/confirm", json={"token": "nope"})).status_code == 404


async def test_an_operator_who_wants_only_critical_hears_no_warnings(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    params = {"org_id": str(organization.id)}

    assert (
        await client.put("/api/v2/alerts/audience/me", params=params, json={"level": "critical"})
    ).status_code == 204

    audience = OrgAudience(OrganizationRepository())
    assert await audience.recipients(organization.id, AlertSeverity.WARNING) == []
    assert len(await audience.recipients(organization.id, AlertSeverity.CRITICAL)) == 1
    shown = (await client.get("/api/v2/alerts/audience", params=params)).json()
    assert shown["members"][0]["level"] == "critical"
    assert shown["members"][0]["me"] is True


async def test_an_added_address_can_leave_with_its_token(client, factory: Factory, mailer) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await client.post("/api/v2/alerts/audience", params={"org_id": str(organization.id)}, json={"email": "a@b.co"})
    row = await AlertRecipientModel.get(email="a@b.co")

    assert (await client.post("/api/v2/alerts/audience/leave", json={"token": row.token})).status_code == 204

    assert await AlertRecipientModel.filter(email="a@b.co").count() == 0


async def test_a_bad_address_is_refused(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)

    response = await client.post(
        "/api/v2/alerts/audience", params={"org_id": str(organization.id)}, json={"email": "nope"}
    )

    assert response.status_code == 422
    assert response.json()["fields"] == [{"field": "email", "code": "invalid_email"}]


async def test_the_test_mail_reaches_everyone(client, factory: Factory, mailer) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)

    response = await client.post("/api/v2/alerts/test", params={"org_id": str(organization.id)})

    assert response.json() == {"sent": 1}
    assert mailer.messages[-1][1] == "[TEST] Test email", "in the language the owner reads"


async def test_each_mail_of_an_alert_is_kept(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    await service(RecordingMailer()).sweep()

    history = (await client.get("/api/v2/alerts/history", params={"org_id": str(organization.id)})).json()["items"]

    assert history[0]["deliveries"] == [{"address": "owner@example.com", "delivered": True}]
    assert await AlertDeliveryModel.all().count() == 1
