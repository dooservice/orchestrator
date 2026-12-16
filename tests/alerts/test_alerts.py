"""Telling somebody once, when something changes — and writing down that we did.

The rules are the easy part. What makes alerts usable is two properties that pull
against each other: a mail only on the edge, so an hour-long outage is one message
rather than sixty; and a row for every edge, so the record says how often it happened,
how long each time, and whether anybody was reached.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace
import uuid

from dooservice_transport.releases import AgentBinary, ReleaseManifest
import msgspec

from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.domain import AgentOwnership
from dooservice_orchestrator.modules.agents.history import AgentMetric
from dooservice_orchestrator.modules.agents.models import AgentModel
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.alerts.constants import ALERT_QUIET_AFTER_RESOLVED_SECONDS
from dooservice_orchestrator.modules.alerts.detector import AlertDetector
from dooservice_orchestrator.modules.alerts.domain import AlertKind
from dooservice_orchestrator.modules.alerts.mail_writer import AlertMailWriter
from dooservice_orchestrator.modules.alerts.models import AlertModel
from dooservice_orchestrator.modules.alerts.repository import AlertRepository
from dooservice_orchestrator.modules.alerts.service import AlertService
from dooservice_orchestrator.modules.audience.domain import AlertAddress
from dooservice_orchestrator.modules.notifications.config import BrandConfig
from dooservice_orchestrator.modules.notifications.templates import EmailTemplates
from dooservice_orchestrator.testing.factories import Factory


def no_release() -> AgentReleases:
    return AgentReleases(AgentsConfig(releases_url=""))


def requiring(min_version: str) -> AgentReleases:
    releases = no_release()
    binary = AgentBinary(path="agent/x/dooservice-agent", sha256="0" * 64)
    releases.current = ReleaseManifest(version=min_version, binaries={"linux-amd64": binary}, min_version=min_version)
    return releases


class RecordingMailer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, to: str, subject: str, html: str) -> None:
        self.sent.append((to, subject))


class FixedRecipient:
    def __init__(self, *addresses: str, language: str = "es") -> None:
        self.addresses = [AlertAddress(address, language) for address in addresses or ("owner@example.com",)]

    async def recipients(self, org_id, severity) -> list[AlertAddress]:
        return self.addresses


def service(mailer: RecordingMailer, recipients=None, releases: AgentReleases | None = None) -> AlertService:
    return AlertService(
        AgentRepository(),
        AlertRepository(),
        recipients or FixedRecipient(),
        mailer,
        EmailTemplates(BrandConfig()),
        releases or no_release(),
        recovery_settled=timedelta(0),
        container_settled=timedelta(0),
        mail_after=timedelta(0),
    )


def offline_agent(**telemetry):
    """An agent struct as the sweeper sees one, without a database."""
    return Factory.fake_agent(**telemetry)


def test_a_server_that_never_reported_is_new_not_down() -> None:
    """Otherwise the first mail a customer gets is about the machine they are still
    installing, in the minutes before its first heartbeat."""
    fresh = offline_agent()
    fresh.last_seen = None

    assert AlertDetector(no_release()).offline(fresh) is None


def test_a_server_that_stopped_reporting_is_down() -> None:
    """Offline is `last_seen` against the clock, so this needs nothing set but a
    heartbeat old enough."""
    gone = offline_agent()
    gone.last_seen = datetime.now(UTC) - timedelta(hours=2)

    alert = AlertDetector(no_release()).offline(gone)

    assert alert is not None
    assert alert.kind is AlertKind.AGENT_OFFLINE


def test_the_disk_alert_says_what_is_left() -> None:
    """A percentage alone is not actionable — "92% full" reads differently on a 40 GB
    disk than on a 2 TB one."""
    full = offline_agent(disk_used_gb=37.0, disk_total_gb=40.0)

    alert = AlertDetector(no_release()).disk(full)

    assert alert is not None
    assert json.loads(alert.detail) == {"percent": 92, "free_gb": 3}, "figures, worded by whoever reads them"
    writer = AlertMailWriter(EmailTemplates(BrandConfig()))
    assert writer.detail("es", "disk_low", alert.detail) == "92 % usado · 3 GB libres"
    assert writer.detail("en", "disk_low", alert.detail) == "92% used · 3 GB free"


def test_a_disk_with_room_says_nothing() -> None:
    assert AlertDetector(no_release()).disk(offline_agent(disk_used_gb=10.0, disk_total_gb=40.0)) is None


def test_a_backup_nobody_reported_on_is_not_a_failure() -> None:
    """`None` is "no backup has run yet", which is a different thing from one that
    tried and failed. Only the second is worth a mail."""
    agent = offline_agent()
    agent.last_backup_ok = None

    assert AlertDetector(no_release()).backup(agent) is None


async def test_a_new_problem_is_mailed_and_an_old_one_is_not(client, factory: Factory) -> None:
    """The whole point of keeping a row. Sweeps run every five minutes; the mail goes
    out on the first one that finds the problem."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", name="geo-1", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    mailer = RecordingMailer()

    assert await service(mailer).sweep() == 1
    assert await service(mailer).sweep() == 0, "the second sweep found the same problem, not a new one"

    assert len(mailer.sent) == 1
    assert "geo-1" in mailer.sent[0][1]
    assert await AlertModel.filter(state="opened").count() == 1


async def test_recovery_is_worth_a_second_mail(client, factory: Factory) -> None:
    """Somebody who got the first one is owed the second. Otherwise the only way to
    learn a machine came back is to go and look."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="geo-1", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()
    await service(mailer).sweep()

    agent.disk_used_gb = 10.0
    await agent.save()
    sent = await service(mailer).sweep()

    assert sent == 1
    assert mailer.sent[-1][1].startswith("[RESUELTO]")
    events = await AlertModel.filter(kind="disk_low").order_by("occurred_at")
    assert [event.state for event in events] == ["opened", "resolved"]
    assert events[0].id != events[1].id


async def test_a_problem_that_comes_back_is_a_second_incident(client, factory: Factory) -> None:
    """A resolved alert is history, not a mute button — and the second occurrence is
    its own row.

    Sharing one row per problem deduplicated sweeps perfectly and destroyed the record:
    a server that fell over five times showed one line saying "since a minute ago",
    with no way to see how often, how long, or whether the mail left each time.
    """
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="geo-1", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()
    await service(mailer).sweep()
    agent.disk_used_gb = 10.0
    await agent.save()
    await service(mailer).sweep()

    agent.disk_used_gb = 39.0
    await agent.save()
    await service(mailer).sweep()

    events = await AlertModel.filter(kind="disk_low").order_by("occurred_at")
    assert [event.state for event in events] == ["opened", "resolved", "opened"]
    assert len({event.id for event in events}) == 3, "three events, three rows"
    assert len(mailer.sent) == 2, "y el tercero no se manda: vuelve en el mismo cuarto de hora"


async def test_a_problem_that_comes_back_right_away_is_written_but_not_mailed(client, factory: Factory) -> None:
    """A problem that comes and goes within a minute is an incident flickering.

    It happened and it was costly: `backup_failed` opening and closing every sixty seconds
    —twelve episodes on one server, seventy-one seconds on average— and two emails per
    episode about backups that finished fine.
    """
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="geo-1", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()

    for used in (39.0, 10.0, 39.0, 10.0, 39.0):
        agent.disk_used_gb = used
        await agent.save()
        await service(mailer).sweep()

    assert len(await AlertModel.filter(kind="disk_low")) == 5, "el historial guarda los cinco"
    assert len(mailer.sent) == 2, "el buzón recibe el primero y nada más"


async def test_after_the_quiet_window_the_same_problem_mails_again(client, factory: Factory) -> None:
    """Silencing a flicker is not silencing a relapse: a disk that fills up again tomorrow is
    news, and silencing it for ever would be worse than the noise.
    """
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="geo-1", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()
    await service(mailer).sweep()
    agent.disk_used_gb = 10.0
    await agent.save()
    await service(mailer).sweep()

    # The whole episode ages out of the quiet window. The whole of it and not just its
    # close: leaving the close behind its open would read as an incident still running,
    # which is the opposite of what this is about.
    for event in await AlertModel.all():
        event.occurred_at -= timedelta(seconds=ALERT_QUIET_AFTER_RESOLVED_SECONDS + 60)
        await event.save()
    agent.disk_used_gb = 39.0
    await agent.save()
    await service(mailer).sweep()

    assert len(mailer.sent) == 3, "y el tercero sí sale"


async def test_an_unclaimed_server_is_recorded_with_nobody_to_tell(client, factory: Factory) -> None:
    """It has no owner, so there is no address to invent. The alert still exists —
    an operator can see it."""
    await factory.agent(region="eu", ownership=AgentOwnership.UNCLAIMED, disk_used_gb=39.0, disk_total_gb=40.0)
    mailer = RecordingMailer()

    assert await service(mailer).sweep() == 0
    assert await AlertModel.filter(kind="disk_low").count() == 1


async def test_a_failed_send_leaves_the_alert_unnotified(client, factory: Factory) -> None:
    """So the next sweep tries again. Marking it sent when it was not would mean the
    one mail that mattered is the one silently dropped."""

    class BrokenMailer:
        async def send(self, to: str, subject: str, html: str) -> None:
            raise RuntimeError("smtp is down")

    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    broken = AlertService(
        AgentRepository(),
        AlertRepository(),
        FixedRecipient(),
        BrokenMailer(),
        EmailTemplates(BrandConfig()),
        no_release(),
        mail_after=timedelta(0),
    )

    assert await broken.sweep() == 0
    assert (await AlertModel.get(kind="disk_low")).notified_at is None


async def test_the_open_list_is_scoped_to_the_organization(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", name="mine", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    await factory.agent(region="eu", name="theirs", owner_org_id=uuid.uuid4(), disk_used_gb=39.0, disk_total_gb=40.0)
    await service(RecordingMailer()).sweep()

    response = await client.get("/api/v2/alerts", params={"org_id": str(organization.id)})

    assert response.status_code == 200
    assert [alert["subject"] for alert in response.json()] == ["mine"]


async def test_a_broken_production_instance_is_an_alert(client, factory: Factory) -> None:
    """The one people find out about from a customer. The heartbeat has been carrying
    it all along."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", name="geo-1", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, mode="production", runtime_state="failed")
    mailer = RecordingMailer()

    assert await service(mailer).sweep() == 1
    assert "[CRÍTICO][ENTORNO]" in mailer.sent[0][1]
    assert "Producción no está funcionando" in mailer.sent[0][1]


async def test_a_production_stopped_on_purpose_is_not(client, factory: Factory) -> None:
    """Somebody stopped it from the panel: nobody is waiting on it, however long it stays so."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, mode="production", runtime_state="stopped")

    assert await service(RecordingMailer()).sweep() == 0


async def test_a_stopped_development_instance_is_not(client, factory: Factory) -> None:
    """Stopping one is a normal thing to do, and they are stopped most of the time.
    Mailing about it would make the whole feature noise."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, mode="development", runtime_state="exited")

    assert await service(RecordingMailer()).sweep() == 0


async def test_an_offline_server_does_not_also_report_its_environments(client, factory: Factory) -> None:
    """One dead machine, one mail. Its readings are frozen at whatever was true when it
    stopped reporting, so checking them says nothing — and saying it twenty times says
    nothing twenty times."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", online=False, owner_org_id=organization.id, name="geo-1")
    agent.last_seen = datetime.now(UTC) - timedelta(hours=2)
    await agent.save()
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, mode="production", runtime_state="failed")
    mailer = RecordingMailer()

    await service(mailer).sweep()

    assert [subject for _, subject in mailer.sent] == ["[CRÍTICO][SERVIDOR] geo-1 — El servidor dejó de reportar"]


async def test_two_instances_down_recover_independently(client, factory: Factory) -> None:
    """One server can hold the same kind for several environments. Two recovering must
    not close the third."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    first = await factory.usage(agent, project, organization, mode="production", runtime_state="failed")
    await factory.usage(agent, project, organization, mode="production", runtime_state="failed")
    mailer = RecordingMailer()
    assert await service(mailer).sweep() == 2

    first.runtime_state = "running"
    await first.save()
    await service(mailer).sweep()

    still_down = await AlertRepository().open_on(agent.id)
    assert [event.kind for event in still_down.values()] == ["environment_down"]


async def test_everyone_who_runs_the_organization_hears(client, factory: Factory) -> None:
    """A stopped production instance needs whoever is awake, not whoever is the owner."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    mailer = RecordingMailer()

    sent = await service(mailer, FixedRecipient("owner@example.com", "admin@example.com")).sweep()

    assert sent == 2
    assert {address for address, _ in mailer.sent} == {"owner@example.com", "admin@example.com"}
    assert (await AlertModel.get(kind="disk_low")).notified_count == 2


async def test_the_history_says_whether_the_mail_left(client, factory: Factory) -> None:
    """The question somebody brings here: did the alert not fire, or did the mail not
    go out? Without this they are the same thing."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    await service(RecordingMailer()).sweep()

    response = await client.get("/api/v2/alerts/history", params={"org_id": str(organization.id)})

    assert response.status_code == 200
    entry = response.json()["items"][0]
    assert entry["state"] == "opened"
    assert entry["notified_count"] == 1
    assert entry["notified_at"] is not None


async def test_alerts_can_be_narrowed_to_one_server(client, factory: Factory) -> None:
    """A server's own page should show its own problems, not the fleet's."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    mine = await factory.agent(
        region="eu", name="mine", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    await factory.agent(region="eu", name="other", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    await service(RecordingMailer()).sweep()

    response = await client.get("/api/v2/alerts", params={"org_id": str(organization.id), "agent_id": str(mine.id)})

    assert [alert["subject"] for alert in response.json()] == ["mine"]


async def test_alerts_can_be_narrowed_to_one_project(client, factory: Factory) -> None:
    """Server problems have no project, so a project asks only about its own
    environments — a full disk belongs on the server's page, not on every project
    that happens to live there."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, mode="production", runtime_state="failed")
    await service(RecordingMailer()).sweep()

    response = await client.get(
        "/api/v2/alerts", params={"org_id": str(organization.id), "project_id": str(project.project_id)}
    )

    assert [alert["kind"] for alert in response.json()] == ["environment_down"]


async def test_narrowing_never_reaches_outside_the_organization(client, factory: Factory) -> None:
    """The server id comes from a query string. What makes the answer safe is the
    organization, not the narrowing."""
    stranger = await factory.user("stranger@example.com")
    theirs = await factory.org(stranger, name="theirs")
    their_agent = await factory.agent(
        region="eu", name="theirs", owner_org_id=theirs.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    await service(RecordingMailer()).sweep()

    user = await factory.signed_in_user("owner@example.com")
    mine = await factory.org(user, name="mine")

    response = await client.get("/api/v2/alerts", params={"org_id": str(mine.id), "agent_id": str(their_agent.id)})

    assert response.json() == []


async def test_sixty_sweeps_of_one_outage_are_one_row(client, factory: Factory) -> None:
    """The other half of the same decision. The sweep runs every minute, so an outage
    that lasts an hour is found sixty times — and it is one incident."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    mailer = RecordingMailer()

    for _ in range(5):
        await service(mailer).sweep()

    assert await AlertModel.filter(kind="disk_low").count() == 1
    assert len(mailer.sent) == 1, "and one mail, not five"


async def test_the_history_keeps_what_each_incident_reported(client, factory: Factory) -> None:
    """What the record is for: a row per outage, each with its own delivery state, so
    "did anybody get told, that time" has an answer."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0)
    mailer = RecordingMailer()
    await service(mailer).sweep()
    agent.disk_used_gb = 10.0
    await agent.save()
    await service(mailer).sweep()
    agent.disk_used_gb = 39.0
    await agent.save()
    await service(mailer).sweep()

    response = await client.get("/api/v2/alerts/history", params={"org_id": str(organization.id)})

    entries = response.json()["items"]
    assert [entry["state"] for entry in entries] == ["opened", "resolved", "opened"]
    assert [entry["notified_count"] for entry in entries] == [0, 1, 1]
    first = await client.get("/api/v2/alerts/history", params={"org_id": str(organization.id), "limit": 2})
    rest = await client.get(
        "/api/v2/alerts/history",
        params={"org_id": str(organization.id), "limit": 2, "before": first.json()["next_before"]},
    )
    assert [entry["id"] for entry in first.json()["items"] + rest.json()["items"]] == [e["id"] for e in entries]
    assert rest.json()["next_before"] is None


async def test_a_problem_on_a_server_that_was_removed_is_closed_without_a_mail(client, factory: Factory) -> None:
    """The sweep only looks at registered servers, so what was open on one that was
    deleted used to stay open forever — a machine nobody has any more, reported down."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="rpa", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()
    await service(mailer).sweep()
    await agent.delete()

    sent = await service(mailer).sweep()

    assert sent == 0
    assert len(mailer.sent) == 1, "only the opening was mailed; a removed server did not recover"
    assert await AlertRepository().open_for_orgs([organization.id]) == []
    events = await AlertModel.filter(subject="rpa").order_by("occurred_at")
    assert [event.state for event in events] == ["opened", "resolved"]


async def test_a_removed_server_is_closed_once(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu", name="rpa", owner_org_id=organization.id, disk_used_gb=39.0, disk_total_gb=40.0
    )
    mailer = RecordingMailer()
    await service(mailer).sweep()
    await agent.delete()

    await service(mailer).sweep()
    await service(mailer).sweep()

    assert await AlertModel.filter(subject="rpa", state="resolved").count() == 1


async def test_a_server_below_the_minimum_is_mailed_once_and_again_when_updated(factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    await AgentModel.filter(id=agent.id).update(agent_version="1.84.0")
    mailer = RecordingMailer()
    alerts = service(mailer, releases=requiring("1.85.0"))

    assert await alerts.sweep() == 1
    assert await alerts.sweep() == 0
    opened = await AlertModel.get(kind=AlertKind.AGENT_OUTDATED)
    assert json.loads(opened.detail) == {"version": "1.84.0", "min_version": "1.85.0"}

    await AgentModel.filter(id=agent.id).update(agent_version="1.85.0")
    assert await alerts.sweep() == 1
    assert mailer.sent[-1][1].startswith("[RESUELTO]")


def test_a_server_that_never_reported_is_not_called_outdated() -> None:
    assert AlertDetector(requiring("1.85.0")).outdated(msgspec.structs.replace(offline_agent(), last_seen=None)) is None


def test_a_rolled_back_update_is_a_problem_until_the_server_moves_past_it() -> None:
    detector = AlertDetector(no_release())
    behind = msgspec.structs.replace(offline_agent(), agent_version="1.85.0", update_failed="1.86.0")
    past_it = msgspec.structs.replace(offline_agent(), agent_version="1.86.0", update_failed="1.86.0")
    assert detector.update_failed(behind) is not None
    assert detector.update_failed(past_it) is None
    assert detector.update_failed(msgspec.structs.replace(offline_agent(), agent_version="1.85.0")) is None


def test_a_disk_filling_within_a_month_is_warned_of_before_it_is_low() -> None:
    """60 GB used of 100, growing 2 GB a day: full in 20 days, long before 90 % is reached."""
    week_ago = datetime.now(UTC) - timedelta(days=7)
    points = [
        AgentMetric(week_ago + timedelta(days=day), None, None, None, disk_used_gb=46.0 + 2 * day) for day in range(8)
    ]
    detector = AlertDetector(no_release())

    alert = detector.disk_filling(offline_agent(disk_used_gb=60.0, disk_total_gb=100.0), points)

    assert alert is not None
    assert json.loads(alert.detail) == {"days": 20, "per_day_gb": 2.0}
    assert detector.disk_filling(offline_agent(disk_used_gb=60.0, disk_total_gb=100.0), points[-1:]) is None


def test_production_hurting_its_users_is_warned_of() -> None:
    """Errors, slowness and memory about to run out, from the last hour of the proxy and the container."""
    row = SimpleNamespace(
        environment_id=uuid.uuid4(),
        environment_name="production",
        project_id=uuid.uuid4(),
        requests=400,
        server_errors=40,
        p95_ms=4200,
        memory_bytes=950,
        memory_limit_bytes=1000,
    )

    kinds = {alert.kind: json.loads(alert.detail) for alert in AlertDetector(no_release()).load(offline_agent(), row)}

    assert kinds == {
        AlertKind.ENVIRONMENT_ERRORS: {"errors": 40, "requests": 400},
        AlertKind.ENVIRONMENT_SLOW: {"seconds": 4.2},
        AlertKind.MEMORY_AT_LIMIT: {"percent": 95},
    }
