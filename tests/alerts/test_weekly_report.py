"""The Monday mail: each production environment's last seven days, sent once per organization."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import uuid

from dooservice_orchestrator.modules.alerts.weekly import WeeklyMail, WeeklyReports
from dooservice_orchestrator.modules.notifications.config import BrandConfig
from dooservice_orchestrator.modules.notifications.templates import EmailTemplates
from dooservice_orchestrator.modules.resources.models import UsageDailyModel
from dooservice_orchestrator.testing.factories import Factory

from ..resources.test_usage import heartbeat, meter
from .test_alerts import FixedRecipient, RecordingMailer

GB = 1024**3


class CapturingMailer(RecordingMailer):
    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[str] = []

    async def send(self, to: str, subject: str, html: str) -> None:
        await super().send(to, subject, html)
        self.bodies.append(html)


def test_the_week_is_the_monday_to_sunday_before() -> None:
    assert WeeklyReports.week_before(date(2026, 12, 21)) == (date(2026, 12, 14), date(2026, 12, 20))


async def test_the_report_adds_up_the_week_and_goes_out_once(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    environment = uuid.uuid4()
    await meter().record(heartbeat(project.project_id, environment_id=environment, db_bytes=2 * GB), agent.id)
    first, last = WeeklyReports.week_before(datetime.now(UTC).date())
    for offset, requests in enumerate((1200, 3400)):
        day = first + timedelta(days=offset)
        await UsageDailyModel.create(
            id=f"{environment}:{day.isoformat()}",
            day=day,
            environment_id=environment,
            project_id=project.project_id,
            org_id=organization.id,
            agent_id=agent.id,
            recorded_at=datetime.now(UTC),
            db_bytes=GB + offset * GB,
            requests=requests,
            p95_ms=900 + offset * 600,
        )
    mailer = CapturingMailer()
    weekly = WeeklyMail(FixedRecipient(language="en"), mailer, EmailTemplates(BrandConfig()), "https://panel")

    assert await weekly.send(organization.id, first, last) == 1
    assert await weekly.send(organization.id, first, last) == 0, "a second replica or a restart mails nothing"

    assert mailer.sent[0][1].startswith("[REPORT] Your week from")
    assert "4,600" in mailer.bodies[0]
    assert "1.5 s" in mailer.bodies[0]
    assert "2.0 GB (+1.0 GB)" in mailer.bodies[0]
