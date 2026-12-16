from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import logging
import uuid

from dooservice_kernel.events import Events

from dooservice_orchestrator.modules.agents.api import AgentReleases, AgentRepository, MetricsHistory
from dooservice_orchestrator.modules.resources.api import AgentUsageRepository, UsageRepository
from dooservice_orchestrator.modules.storage.api import BackupHealth, EnvironmentBackups

from .backup_detector import BackupDetector
from .constants import (
    ALERT_QUIET_AFTER_RESOLVED_SECONDS,
    BUSY_FOR,
    CONTAINER_DOWN_SETTLED,
    DISK_TREND_FOR,
    DOWN_CONTAINER_STATUSES,
    MAIL_AFTER,
    QUIET_WHILE_DOWN,
    RECOVERY_SETTLED,
    UNSTABLE_WINDOW,
)
from .detector import AlertDetector
from .domain import AlertKind, AlertScope, AlertState
from .events import AlertChanged
from .gone_environments import GoneEnvironments
from .mail import AlertMails
from .mail_writer import AlertMailWriter
from .models import AlertDeliveryModel, AlertModel
from .ports import AlertRecipientPort
from .repository import AlertRepository

log = logging.getLogger(__name__)


class AlertService:
    def __init__(
        self,
        agents: AgentRepository,
        alerts: AlertRepository,
        recipients: AlertRecipientPort,
        mailer,
        templates,
        releases: AgentReleases,
        usage: AgentUsageRepository | None = None,
        backups: BackupHealth | None = None,
        panel_url: str = "",
        events: Events | None = None,
        recovery_settled: timedelta = RECOVERY_SETTLED,
        container_settled: timedelta = CONTAINER_DOWN_SETTLED,
        mail_after: timedelta = MAIL_AFTER,
    ) -> None:
        self.events = events
        self.recovery_settled = recovery_settled
        self.mail_after = mail_after
        self.announced: set[str] = set()
        self.well_since: dict[str, datetime] = {}
        self.container_settled = container_settled
        self.stopped_since: dict[uuid.UUID, dict[str, datetime]] = {}
        self.agents = agents
        self.alerts = alerts
        self.recipients = recipients
        self.mailer = mailer
        self.writer = AlertMailWriter(templates)
        self.mails = AlertMails(panel_url)
        self.usage = usage or AgentUsageRepository()
        self.detector = AlertDetector(releases)
        self.backups = backups
        self.backup_detector = BackupDetector()

    async def sweep(self) -> int:
        """Returns how many mails went out; one server's failure never stops the others."""
        sent = 0
        await GoneEnvironments(self.alerts).close()
        fleet = await self.agents.list_all()
        health = await self.backup_health()
        open_now = await self.alerts.open_per_server()
        for agent in fleet:
            try:
                sent += await self.check(agent, open_now.pop(agent.id, {}), health)
            except Exception:
                log.exception("alert sweep failed for agent %s", agent.agent_id)
        await self.close_for_removed_servers(open_now)
        return sent

    async def close_for_removed_servers(self, left: dict[uuid.UUID, dict[str, AlertModel]]) -> None:
        """Without this, alerts of a deleted server would stay open forever; nobody is mailed."""
        for opened in (event for server in left.values() for event in server.values()):
            await self.alerts.resolve(opened)
            log.info("closed the %s alert of %s, a server no longer registered", opened.kind, opened.subject)

    async def backup_health(self) -> dict[str, EnvironmentBackups]:
        if self.backups is None:
            return {}
        rows = await UsageRepository.production_readings()
        return await self.backups.of([(str(row.environment_id), row.org_id) for row in rows])

    async def check(
        self, agent, already_open: dict[str, AlertModel], health: dict[str, EnvironmentBackups] | None = None
    ) -> int:
        problems = self.detector.problems(agent)
        now = datetime.now(UTC)
        week = await MetricsHistory.since(agent.id, now - DISK_TREND_FOR)
        busy = self.detector.busy(agent, [point for point in week if point.at >= now - BUSY_FOR])
        filling = self.detector.disk_filling(agent, week)
        problems += [alert for alert in (busy, filling) if alert is not None]
        stopped: set[str] = set()

        if agent.online:
            running = await self.usage.running_environments(agent.id)
            restarts = await self.usage.restarts_since(agent.id, datetime.now(UTC) - UNSTABLE_WINDOW)
            problems += self.detector.environments(agent, running, restarts)
            stopped = self.detector.stopped_on_purpose(running)
            problems += self.backup_detector.problems(str(agent.id), running, health or {}, datetime.now(UTC))

        flapping = await self.alerts.settled_recently(agent.id, ALERT_QUIET_AFTER_RESOLVED_SECONDS)
        wrong_now = {problem.identity: problem for problem in problems}
        down = self.down(wrong_now, already_open)
        waiting = self.still_settling(agent.id, wrong_now, already_open)
        sent = 0

        for identity, problem in wrong_now.items():
            self.well_since.pop(identity, None)
            if identity in waiting or self.overshadowed(problem.kind, problem.subject_id, down):
                continue
            event = already_open.get(identity)
            if event is None:
                event = await self.alerts.record(problem, agent.owner_org_id, AlertState.OPENED)
                await self.changed(event)
            if identity not in flapping:
                sent += await self.announce_when_lasting(agent, event)

        for identity, opened in already_open.items():
            if identity in wrong_now or self.unknown_while_offline(agent, opened):
                continue
            if self.overshadowed(opened.kind, str(opened.subject_id), down) or not self.settled(identity, opened):
                continue
            event = await self.alerts.resolve(opened)
            await self.changed(event)
            self.announced.discard(opened.id)
            if opened.notified_at is not None and identity not in stopped:
                sent += await self.announce(agent, event, opened)

        return sent

    def still_settling(self, agent_id: uuid.UUID, wrong_now: dict, already_open: dict[str, AlertModel]) -> set[str]:
        """Containers found stopped too recently to say they are down. Kept in memory: after the
        orchestrator restarts, one waits the stretch again."""
        now = datetime.now(UTC)
        known = self.stopped_since.get(agent_id, {})
        stopped = {
            identity: known.get(identity, now)
            for identity, problem in wrong_now.items()
            if identity not in already_open and self.container_stopped(problem)
        }
        self.stopped_since[agent_id] = stopped
        return {identity for identity, since in stopped.items() if now - since < self.container_settled}

    @staticmethod
    def container_stopped(problem) -> bool:
        if problem.kind != AlertKind.ENVIRONMENT_DOWN:
            return False
        return json.loads(problem.detail or "{}").get("state") in DOWN_CONTAINER_STATUSES

    @staticmethod
    def down(wrong_now: dict, already_open: dict[str, AlertModel]) -> set[str]:
        """Instances down now or whose down alert is still open."""
        found = {problem.subject_id for problem in wrong_now.values() if problem.kind == AlertKind.ENVIRONMENT_DOWN}
        return found | {
            str(event.subject_id) for event in already_open.values() if event.kind == AlertKind.ENVIRONMENT_DOWN
        }

    @staticmethod
    def overshadowed(kind: str, subject_id: str, down: set[str]) -> bool:
        """Restarts, errors or memory of an instance that is down are not news: the down alert already says it.

        Its agent restarts it a few times before giving up, and those restarts would mail it
        again as unstable. One already open stays open until the instance is up again.
        """
        return kind in QUIET_WHILE_DOWN and subject_id in down

    async def announce_when_lasting(self, agent, opened: AlertModel) -> int:
        """Mailed once, when it has lasted long enough; tried again only after a restart."""
        if opened.notified_at is not None or opened.id in self.announced:
            return 0
        if datetime.now(UTC) - opened.occurred_at < self.mail_after:
            return 0
        self.announced.add(opened.id)
        return await self.announce(agent, opened)

    def settled(self, identity: str, opened: AlertModel) -> bool:
        """Whether a problem has been gone long enough to close.

        Kept in memory: after the orchestrator restarts, an alert waits the stretch again.
        """
        now = datetime.now(UTC)
        since = self.well_since.setdefault(identity, now)
        if now - since < self.recovery_settled:
            return False
        del self.well_since[identity]
        return True

    async def changed(self, record: AlertModel) -> None:
        if self.events is not None:
            await self.events.publish(
                AlertChanged(
                    record.id,
                    record.org_id,
                    record.agent_id,
                    record.project_id,
                    record.kind,
                    record.state == str(AlertState.OPENED),
                )
            )

    @staticmethod
    def unknown_while_offline(agent, opened: AlertModel) -> bool:
        """Environment alerts stay as they are while their server is silent, instead of closing and reopening."""
        return not agent.online and opened.scope == str(AlertScope.ENVIRONMENT)

    async def announce(self, agent, record: AlertModel, opened: AlertModel | None = None) -> int:
        """`opened` is the event a resolution closes, mailed only when its opening was: a recovery
        nobody heard of the fall of is noise. An unclaimed server's alert is recorded but mailed to nobody."""
        if agent.owner_org_id is None:
            return 0
        people = await self.recipients.recipients(agent.owner_org_id, AlertKind(record.kind).severity)
        if not people:
            return 0

        mail = await self.mails.of(agent, record, opened)
        delivered = 0
        for person in people:
            subject, html = self.writer.write(mail, person.language, self.mails.leave_link(person.leave_token))
            try:
                await self.mailer.send(person.address, subject, html)
                delivered += 1
            except Exception:
                log.exception("could not send alert %s for %s", record.kind, record.subject)
                await AlertDeliveryModel.create(alert_id=record.id, address=person.address, delivered=False)
                continue
            await AlertDeliveryModel.create(alert_id=record.id, address=person.address)

        if delivered:
            await self.alerts.mark_notified(record, delivered)
        return delivered
