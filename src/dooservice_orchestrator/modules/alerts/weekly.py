"""Each Monday, how every production environment of an organization did over the seven days before."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
import logging
import uuid

import msgspec

from dooservice_orchestrator.modules.notifications.api import EmailTemplates
from dooservice_orchestrator.modules.projects.api import ProjectRepository
from dooservice_orchestrator.modules.resources.api import LoadSummaries, UsageRepository, WorkerAdvice, WorkerAdvisor
from dooservice_orchestrator.modules.resources.domain import LoadSummary
from dooservice_protocol import EnvironmentMode

from .constants import WEEKLY_REPORT_HOUR
from .domain import AlertScope, AlertSeverity, AlertState
from .mail import AlertMails
from .models import AlertModel, WeeklyReportModel
from .ports import AlertRecipientPort

log = logging.getLogger(__name__)


class WeeklyEnvironment(msgspec.Struct):
    project_id: uuid.UUID
    environment_id: uuid.UUID
    project: str
    environment: str
    memory_limit_bytes: int
    alerts: int
    load: LoadSummary | None = None
    advice: WorkerAdvice | None = None


class WeeklyReport(msgspec.Struct):
    org_id: uuid.UUID
    first: date
    last: date
    environments: list[WeeklyEnvironment]
    server_alerts: int


class WeeklyReports:
    @staticmethod
    def week_before(today: date) -> tuple[date, date]:
        """The Monday to Sunday that ended before `today`'s week began."""
        monday = today - timedelta(days=today.weekday())
        return monday - timedelta(days=7), monday - timedelta(days=1)

    async def of(self, org_id: uuid.UUID, first: date, last: date) -> WeeklyReport:
        readings = [
            reading
            for reading in await UsageRepository().current_for_org(org_id)
            if reading.mode == EnvironmentMode.PRODUCTION
        ]
        loads = await LoadSummaries.of([reading.environment_id for reading in readings], first, last)
        start = datetime.combine(first, time(), UTC)
        opened = await AlertModel.filter(
            org_id=org_id,
            state=str(AlertState.OPENED),
            occurred_at__gte=start,
            occurred_at__lt=start + timedelta(days=(last - first).days + 1),
        ).only("scope", "environment_id")
        per_environment = Counter(alert.environment_id for alert in opened if alert.scope == AlertScope.ENVIRONMENT)
        projects = {reading.project_id: await ProjectRepository().find(reading.project_id) for reading in readings}
        environments = [
            WeeklyEnvironment(
                project_id=reading.project_id,
                environment_id=reading.environment_id,
                project=project.project_name if (project := projects[reading.project_id]) else "",
                environment=reading.environment_name,
                memory_limit_bytes=reading.memory_limit_bytes,
                alerts=per_environment[reading.environment_id],
                load=loads.get(reading.environment_id),
                advice=await WorkerAdvisor().of(reading.project_id, reading.workers),
            )
            for reading in readings
        ]
        environments.sort(key=lambda environment: (environment.project, environment.environment))
        server_alerts = sum(1 for alert in opened if alert.scope == AlertScope.SERVER)
        return WeeklyReport(org_id, first, last, environments, server_alerts)


class WeeklyMailWriter:
    def __init__(self, templates: EmailTemplates, panel_url: str) -> None:
        self.templates = templates
        self.panel_url = panel_url.rstrip("/")

    def write(self, report: WeeklyReport, language: str, leave: str = "") -> tuple[str, str]:
        def text(key: str, **values: object) -> str:
            return self.templates.text(language, key, **values)

        first, last = (
            self.templates.date(language, self.moment(report.first)),
            self.templates.date(language, self.moment(report.last)),
        )
        sections = [
            {
                "title": f"{environment.project} / {environment.environment}"
                if environment.project
                else environment.environment,
                "link": f"{self.panel_url}/projects/{environment.project_id}?env={environment.environment_id}",
                "rows": self.rows(language, environment),
            }
            for environment in report.environments
        ]
        html = self.templates.render(
            "weekly.html",
            language,
            label=text("weekly.label"),
            headline=text("weekly.headline"),
            period=text("weekly.period", first=first, last=last),
            sections=sections,
            server_alerts=text("weekly.server_alerts", count=report.server_alerts) if report.server_alerts else "",
            link=self.panel_url,
            leave=leave,
        )
        return self.templates.tagged(language, "report", text("weekly.subject", first=first, last=last)), html

    def rows(self, language: str, environment: WeeklyEnvironment) -> list[tuple[str, str]]:
        def text(key: str, **values: object) -> str:
            return self.templates.text(language, key, **values)

        load = environment.load
        if load is None:
            return [(text("weekly.rows.load"), text("weekly.quiet"))]
        memory = self.size(language, load.memory_peak_bytes)
        if environment.memory_limit_bytes:
            memory = text("weekly.of", value=memory, limit=self.size(language, environment.memory_limit_bytes))
        rows = [
            (text("weekly.rows.requests"), self.number(language, load.requests)),
            (text("weekly.rows.errors"), self.number(language, load.server_errors)),
            (text("weekly.rows.slowest"), text("weekly.seconds", seconds=self.number(language, load.p95_ms / 1000, 1))),
            (text("weekly.rows.memory"), memory),
            (text("weekly.rows.cpu"), f"{self.number(language, load.cpu_mean)} %"),
            (text("weekly.rows.database"), self.grown(language, load.database_bytes, load.database_growth_bytes)),
            (text("weekly.rows.files"), self.grown(language, load.filestore_bytes, load.filestore_growth_bytes)),
        ]
        if load.restarts or load.out_of_memory:
            restarts = text("weekly.restarts", restarts=load.restarts, oom=load.out_of_memory)
            rows.append((text("weekly.rows.restarts"), restarts))
        if environment.alerts:
            rows.append((text("weekly.rows.alerts"), str(environment.alerts)))
        advice = environment.advice
        if advice is not None and advice.changes:
            words = text(
                f"weekly.advice.{advice.reason}", current=advice.current, suggested=advice.suggested, **advice.figures
            )
            rows.append((text("weekly.rows.workers"), words))
        return rows

    def grown(self, language: str, size: int, growth: int) -> str:
        if not growth:
            return self.size(language, size)
        sign = "+" if growth > 0 else "-"
        return f"{self.size(language, size)} ({sign}{self.size(language, abs(growth))})"

    def size(self, language: str, size: int) -> str:
        for unit, bytes_in in (("GB", 1024**3), ("MB", 1024**2)):
            if size >= bytes_in:
                return f"{self.number(language, size / bytes_in, 1)} {unit}"
        return f"{self.number(language, size / 1024, 0)} KB"

    def number(self, language: str, value: float, digits: int = 0) -> str:
        """Grouped and with the decimal mark the reader writes."""
        written = f"{value:,.{digits}f}"
        marks = self.templates.text(language, "weekly.marks")
        return written.translate(str.maketrans(",.", marks)) if len(marks) == 2 else written

    @staticmethod
    def moment(day: date) -> datetime:
        return datetime.combine(day, time(), UTC)


class WeeklyMail:
    """Due on Mondays from `WEEKLY_REPORT_HOUR`; an organization without production gets none."""

    def __init__(self, recipients: AlertRecipientPort, mailer, templates: EmailTemplates, panel_url: str) -> None:
        self.recipients = recipients
        self.mailer = mailer
        self.writer = WeeklyMailWriter(templates, panel_url)
        self.mails = AlertMails(panel_url)

    async def run(self) -> int:
        now = datetime.now(UTC)
        if now.weekday() != 0 or now.hour < WEEKLY_REPORT_HOUR:
            return 0
        first, last = WeeklyReports.week_before(now.date())
        sent = 0
        for org_id in {reading.org_id for reading in await UsageRepository.production_readings()}:
            try:
                sent += await self.send(org_id, first, last)
            except Exception:
                log.exception("weekly report failed for organization %s", org_id)
        return sent

    async def send(self, org_id: uuid.UUID, first: date, last: date) -> int:
        """Recorded before mailing: a report lost to a failed mail is better than one mailed every hour."""
        key = f"{org_id}:{first}"
        _, created = await WeeklyReportModel.get_or_create(id=key, defaults={"org_id": org_id, "week": first})
        if not created:
            return 0
        report = await WeeklyReports().of(org_id, first, last)
        delivered = 0
        for person in await self.recipients.recipients(org_id, AlertSeverity.WARNING):
            subject, html = self.writer.write(report, person.language, self.mails.leave_link(person.leave_token))
            try:
                await self.mailer.send(person.address, subject, html)
                delivered += 1
            except Exception:
                log.exception("could not send the weekly report of %s", org_id)
        await WeeklyReportModel.filter(id=key).update(delivered=delivered)
        return delivered
