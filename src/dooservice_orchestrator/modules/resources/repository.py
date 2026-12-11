from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_kernel.uow import UnitOfWork

from dooservice_protocol import EnvironmentMode, EnvironmentState

from .constants import BYTES_PER_GB, DAILY_USAGE_KEPT_DAYS, RESTARTS_KEPT_DAYS
from .domain import StorageBreakdown, StorageLine, StorageProject, UsageReading
from .models import ContainerRestartModel, UsageCurrentModel, UsageDailyModel


class UsageRepository:
    @staticmethod
    async def reading(environment_id: uuid.UUID) -> UsageReading | None:
        row = await UsageCurrentModel.get_or_none(environment_id=environment_id)
        return row.to_struct() if row else None

    @staticmethod
    async def readings(org_id: uuid.UUID | str | None = None) -> list[UsageReading]:
        """Every environment's last reading, or one organization's."""
        rows = UsageCurrentModel.filter(org_id=org_id) if org_id else UsageCurrentModel.all()
        return [row.to_struct() for row in await rows]

    @staticmethod
    async def production_readings(
        agent_pk: uuid.UUID | None = None, environment_id: str | None = None
    ) -> list[UsageReading]:
        """Production environments' last readings, by name; on one server or of one environment when asked."""
        rows = UsageCurrentModel.filter(mode=str(EnvironmentMode.PRODUCTION))
        if agent_pk is not None:
            rows = rows.filter(agent_id=agent_pk)
        if environment_id:
            rows = rows.filter(environment_id=environment_id)
        return [row.to_struct() for row in await rows.order_by("environment_name")]

    @staticmethod
    async def reported_environment_ids() -> list[uuid.UUID]:
        return [row.environment_id for row in await UsageCurrentModel.all().only("environment_id")]

    @staticmethod
    async def first_project_of(environment_id: str) -> uuid.UUID | None:
        """The project the environment's earliest day was measured under, else its current reading's."""
        try:
            wanted = uuid.UUID(environment_id)
        except ValueError:
            return None
        first = await UsageDailyModel.filter(environment_id=wanted).order_by("day").first()
        if first is not None:
            return first.project_id
        current = await UsageCurrentModel.get_or_none(environment_id=wanted)
        return None if current is None else current.project_id

    @staticmethod
    async def reported_as(environment_id: str) -> tuple[uuid.UUID, str] | None:
        """The project and the name its last reading came under."""
        try:
            wanted = uuid.UUID(environment_id)
        except ValueError:
            return None
        current = await UsageCurrentModel.get_or_none(environment_id=wanted)
        return None if current is None else (current.project_id, current.environment_name)

    async def project_of(self, environment_id: str) -> uuid.UUID | None:
        """As this orchestrator last recorded it: the current reading, else the last day's."""
        try:
            wanted = uuid.UUID(environment_id)
        except ValueError:
            return None
        current = await UsageCurrentModel.get_or_none(environment_id=wanted)
        if current is not None:
            return current.project_id
        daily = await UsageDailyModel.filter(environment_id=wanted).order_by("-day").first()
        return daily.project_id if daily is not None else None

    async def prune(self) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=DAILY_USAGE_KEPT_DAYS)).date()
        return await UsageDailyModel.filter(day__lt=cutoff).delete()

    async def record(self, samples: list[dict]) -> None:
        """Upserts on deterministic keys in one transaction: the day's last beat stands, so a drop shows
        the same day.
        """
        if not samples:
            return

        now = datetime.now(UTC)
        before = await self.restart_counts([sample["environment_id"] for sample in samples])
        async with UnitOfWork.atomic():
            await self.record_restarts(samples, before, now)
            for sample in samples:
                current = dict(sample)
                environment_id = current.pop("environment_id")
                await UsageCurrentModel.update_or_create(
                    environment_id=environment_id, defaults={**current, "received_at": now}
                )
                await self.record_day(uuid.UUID(str(environment_id)), current, now)

    @staticmethod
    async def projects_holding(environment_ids: set[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
        """The project each of these environments was last recorded under, for those that have a reading."""
        if not environment_ids:
            return {}
        rows = await UsageCurrentModel.filter(environment_id__in=environment_ids).values("environment_id", "project_id")
        return {row["environment_id"]: row["project_id"] for row in rows}

    @staticmethod
    async def restart_counts(environment_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        rows = await UsageCurrentModel.filter(environment_id__in=environment_ids).values(
            "environment_id", "restart_count"
        )
        return {row["environment_id"]: row["restart_count"] for row in rows}

    @staticmethod
    async def record_restarts(samples: list[dict], before: dict[uuid.UUID, int], now: datetime) -> None:
        """A count that grew is a container Docker restarted by itself; one that fell is a new
        container, made by a deployment or a rebuild, and says nothing."""
        for sample in samples:
            previous = before.get(sample["environment_id"])
            grown = sample.get("restart_count", 0) - (previous or 0)
            if previous is None or grown <= 0:
                continue
            await ContainerRestartModel.create(
                id=uuid.uuid4(),
                environment_id=sample["environment_id"],
                agent_id=sample["agent_id"],
                restarts=grown,
                oom_killed=sample.get("oom_killed", False),
                occurred_at=now,
            )

    async def prune_restarts(self) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=RESTARTS_KEPT_DAYS)
        return await ContainerRestartModel.filter(occurred_at__lt=cutoff).delete()

    @staticmethod
    async def record_day(environment_id: uuid.UUID, sample: dict, now: datetime) -> None:
        day = now.date()
        await UsageDailyModel.update_or_create(
            id=f"{environment_id}:{day.isoformat()}",
            defaults={
                "day": day,
                "environment_id": environment_id,
                "org_id": sample["org_id"],
                "agent_id": sample["agent_id"],
                "project_id": sample["project_id"],
                "environment_name": sample["environment_name"],
                "mode": sample["mode"],
                "workers": sample["workers"],
                "db_bytes": sample["db_bytes"],
                "filestore_bytes": sample["filestore_bytes"],
                "backup_local_bytes": sample["backup_local_bytes"],
                "backup_remote_bytes": sample["backup_remote_bytes"],
                "recorded_at": now,
            },
        )

    async def history(self, project_id: uuid.UUID, days: int = 90) -> list[UsageDailyModel]:
        """What this project has been storing, a point per environment per day.

        Bounded by days rather than by row count: a window is what a chart draws, and
        "the last 500 rows" means a different span depending on how many environments
        the project runs.
        """
        since = (datetime.now(UTC) - timedelta(days=days)).date()
        return await UsageDailyModel.filter(project_id=project_id, day__gte=since).order_by("day")

    async def forget_environments_gone_from(self, agent_pk: uuid.UUID, still_there: set[uuid.UUID]) -> int:
        """Drops the readings of environments missing from a heartbeat.

        Only call with a non-empty list: an agent that failed to measure reports nothing, which looks
        like an empty server, and wiping usage over one slow disk is worse than a few stale rows.
        `usage_daily` is untouched.
        """
        return await UsageCurrentModel.filter(agent_id=agent_pk).exclude(environment_id__in=still_there).delete()

    async def forget_environment(self, environment_id: str) -> None:
        """Not left to the heartbeat: an empty list never prunes, so the reading would keep holding the
        environment's memory against later requests.
        """
        try:
            key = uuid.UUID(environment_id)
        except ValueError:
            return
        await UsageCurrentModel.filter(environment_id=key).delete()
        await UsageDailyModel.filter(environment_id=key).delete()

    async def forget_history(self, environment_ids: frozenset[str]) -> None:
        await UsageDailyModel.filter(environment_id__in=list(environment_ids)).delete()

    async def forget_project(self, project_id: uuid.UUID) -> None:
        await UsageCurrentModel.filter(project_id=project_id).delete()
        await UsageDailyModel.filter(project_id=project_id).delete()

    async def forget_projects_except(self, existing: frozenset[uuid.UUID]) -> None:
        await UsageCurrentModel.exclude(project_id__in=list(existing)).delete()
        await UsageDailyModel.exclude(project_id__in=list(existing)).delete()

    async def forget_org(self, org_id: uuid.UUID) -> None:
        await UsageCurrentModel.filter(org_id=org_id).delete()
        await UsageDailyModel.filter(org_id=org_id).delete()

    async def environment_name(self, environment_id: str) -> str:
        """The only place this side records an environment's name; empty until one is reported."""
        row = await UsageCurrentModel.get_or_none(environment_id=environment_id)
        return row.environment_name if row else ""

    async def current_for_org(self, org_id: uuid.UUID) -> list[UsageReading]:
        return [row.to_struct() for row in await UsageCurrentModel.filter(org_id=org_id)]

    async def current_for_project(self, project_id: uuid.UUID) -> list[UsageReading]:
        return [row.to_struct() for row in await UsageCurrentModel.filter(project_id=project_id)]

    async def environments_per_project(self, org_id: uuid.UUID) -> dict[uuid.UUID, int]:
        counts: dict[uuid.UUID, int] = {}
        for row in await UsageCurrentModel.filter(org_id=org_id):
            counts[row.project_id] = counts.get(row.project_id, 0) + 1
        return counts

    async def storage_gb(self, project_id: uuid.UUID) -> float:
        """Databases, files and backups on that disk; backups already in the buckets are not there."""
        rows = await self.current_for_project(project_id)
        return round(sum(self.total_bytes(row) for row in rows) / BYTES_PER_GB, 2)

    async def breakdown(self, agent_pk: uuid.UUID, names: dict[uuid.UUID, str]) -> StorageBreakdown:
        """Per server, because a disk belongs to a machine.

        Backups count only while on this disk; remote ones are not on it.
        Names come from the caller so this module does not import projects.
        """
        rows = await UsageCurrentModel.filter(agent_id=agent_pk)
        return StorageBreakdown(
            database_gb=sum(row.db_bytes for row in rows) / BYTES_PER_GB,
            filestore_gb=sum(row.filestore_bytes for row in rows) / BYTES_PER_GB,
            backup_gb=sum(row.backup_local_bytes for row in rows) / BYTES_PER_GB,
            projects=self.by_project(rows, names),
        )

    @staticmethod
    def by_project(rows: list[UsageCurrentModel], names: dict[uuid.UUID, str]) -> list[StorageProject]:
        grouped: dict[uuid.UUID, StorageProject] = {}
        for row in rows:
            project = grouped.setdefault(
                row.project_id,
                StorageProject(
                    project_id=str(row.project_id),
                    project_name=names.get(row.project_id, ""),
                    lines=[],
                ),
            )
            project.lines.append(
                StorageLine(
                    project_id=str(row.project_id),
                    project_name=names.get(row.project_id, ""),
                    environment=row.environment_name,
                    mode=row.mode,
                    database_gb=row.db_bytes / BYTES_PER_GB,
                    filestore_gb=row.filestore_bytes / BYTES_PER_GB,
                    backup_gb=row.backup_local_bytes / BYTES_PER_GB,
                )
            )

        for project in grouped.values():
            project.lines.sort(key=lambda line: (line.mode != EnvironmentMode.PRODUCTION, -line.total_gb))
        return sorted(grouped.values(), key=lambda project: -project.total_gb)

    @staticmethod
    def total_bytes(row: UsageReading) -> float:
        """Remote copies are not on this disk."""
        return row.db_bytes + row.filestore_bytes + row.backup_local_bytes


class AgentUsageRepository:
    async def running_environments(self, agent_pk: uuid.UUID) -> list[UsageReading]:
        """Running or not: a caller asking what is down needs the stopped ones."""
        return [row.to_struct() for row in await UsageCurrentModel.filter(agent_id=agent_pk)]

    async def reported_environments(self, agent_pk: uuid.UUID) -> set[uuid.UUID]:
        readings = await UsageCurrentModel.filter(agent_id=agent_pk).only("environment_id")
        return {reading.environment_id for reading in readings}

    async def restarts_since(self, agent_pk: uuid.UUID, since: datetime) -> dict[uuid.UUID, tuple[int, bool]]:
        """Each environment's restarts since then, and whether any was a kill for memory."""
        found: dict[uuid.UUID, tuple[int, bool]] = {}
        for row in await ContainerRestartModel.filter(agent_id=agent_pk, occurred_at__gte=since):
            count, oom = found.get(row.environment_id, (0, False))
            found[row.environment_id] = (count + row.restarts, oom or row.oom_killed)
        return found

    async def running_workers(self, agent_pk: uuid.UUID) -> list[int]:
        """Stopped instances hold no memory, so they are left out."""
        rows = await UsageCurrentModel.filter(agent_id=agent_pk, runtime_state=str(EnvironmentState.RUNNING))
        return [row.workers for row in rows]
