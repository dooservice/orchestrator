from __future__ import annotations

from datetime import UTC, datetime
import json
import uuid

from dooservice_transport.protocol.update_schedule import UpdateSchedule
from spica.database.unit_of_work import UnitOfWork
from tortoise.exceptions import IntegrityError

from dooservice_orchestrator.modules.jobs.api import JobRepository

from .constants import INFRASTRUCTURE_UP
from .domain import Agent, AgentOwnership, AgentPk, EnrollmentToken
from .errors import AgentHasProjectsError, AgentNotFoundError, EnrollmentTokenNotFoundError
from .models import AgentEnrollmentTokenModel, AgentModel, RetiredAgentIdModel


class AgentRepository:
    @staticmethod
    async def addresses_in_use(org_id: uuid.UUID) -> set[str]:
        """Used to recognise this organization's servers among a cloud account's machines."""
        rows = await AgentModel.filter(owner_org_id=org_id).values("server_ip")
        return {row["server_ip"] for row in rows if row["server_ip"]}

    async def update_from_heartbeat(self, agent_id: str, telemetry: dict) -> Agent | None:
        """None for an agent nobody enrolled: a heartbeat never creates a row or sets ownership."""
        model = await AgentModel.get_or_none(agent_id=agent_id)
        if model is None:
            return None
        now = datetime.now(UTC)
        changes = {
            **telemetry,
            "last_seen": now,
            "backup_failing_since": self.backup_failing_since(
                model.backup_failing_since, telemetry["last_backup_ok"], telemetry["last_backup_at"], now
            ),
            "infrastructure_down_since": self.infrastructure_down_since(
                model.infrastructure_down_since, telemetry["infrastructure"], now
            ),
        }
        await AgentModel.filter(id=model.id).update(**changes)
        model.update_from_dict(changes)
        return model.to_struct()

    @staticmethod
    def backup_failing_since(
        since: datetime | None, ok: bool | None, started_at: datetime | None, now: datetime
    ) -> datetime | None:
        """Set once, at the start of the first failed backup, so a backup in progress
        (reported not ok) does not move it. Cleared by a success or by no backup."""
        if ok is not False:
            return None
        return since or started_at or now

    @staticmethod
    def infrastructure_down_since(since: datetime | None, reported: str, now: datetime) -> datetime | None:
        """Set when a shared container is first seen down, cleared once all are up again, so a
        container swapped in a maintenance window is not mistaken for one that is down."""
        states = json.loads(reported) if reported else {}
        if all(state in INFRASTRUCTURE_UP for state in states.values()):
            return None
        return since or now

    async def set_early_updates(self, agent_pk: AgentPk, early: bool) -> Agent:
        updated = await AgentModel.filter(id=agent_pk).update(early_updates=early)
        if updated == 0:
            raise AgentNotFoundError(str(agent_pk))
        return await self.get(agent_pk)

    async def set_update_schedule(self, agent_pk: AgentPk, schedule: UpdateSchedule) -> Agent:
        updated = await AgentModel.filter(id=agent_pk).update(
            update_timezone=schedule.timezone,
            update_automatic=schedule.automatic,
            maintenance_start=schedule.maintenance_window.start_hour,
            maintenance_end=schedule.maintenance_window.end_hour,
        )
        if updated == 0:
            raise AgentNotFoundError(str(agent_pk))
        return await self.get(agent_pk)

    async def record_credentials(self, agent_pk: AgentPk, issued_at: datetime, public_key: str | None = None) -> None:
        """Once recorded, `public_key` is the only key the agent's HTTP requests are trusted from."""
        changes: dict[str, object] = {"nats_issued_at": issued_at}
        if public_key is not None:
            changes["nats_public_key"] = public_key
        await AgentModel.filter(id=agent_pk).update(**changes)

    @staticmethod
    async def retired_since(agent_id: str) -> datetime | None:
        retired = await RetiredAgentIdModel.get_or_none(agent_id=agent_id)
        return retired.retired_at if retired else None

    async def find_by_agent_id(self, agent_id: str) -> Agent | None:
        model = await AgentModel.get_or_none(agent_id=agent_id)
        return model.to_struct() if model else None

    async def ensure_registered(self, agent_id: str) -> Agent:
        result = await AgentModel.get_or_create(agent_id=agent_id, defaults={"name": agent_id})
        return result[0].to_struct()

    async def set_ownership(
        self, agent_pk: AgentPk, ownership: AgentOwnership, owner_org_id: uuid.UUID | None
    ) -> Agent:
        updated = await AgentModel.filter(id=agent_pk).update(ownership=str(ownership), owner_org_id=owner_org_id)
        if updated == 0:
            raise AgentNotFoundError(str(agent_pk))
        return await self.get(agent_pk)

    async def find(self, agent_pk: AgentPk) -> Agent | None:
        model = await AgentModel.get_or_none(id=agent_pk)
        return model.to_struct() if model else None

    async def get(self, agent_pk: AgentPk) -> Agent:
        model = await AgentModel.get_or_none(id=agent_pk)
        if model is None:
            raise AgentNotFoundError(str(agent_pk))
        return model.to_struct()

    async def set_network(self, agent_pk: AgentPk, network: str, local_domain: str) -> Agent:
        await AgentModel.filter(id=agent_pk).update(
            network=network,
            local_domain=local_domain.strip().lower().rstrip("."),
        )
        return await self.get(agent_pk)

    async def domain_taken_by_another(self, local_domain: str, agent_pk: AgentPk) -> bool:
        """The unique index enforces this; checking first gives a readable error instead
        of a constraint violation."""
        domain = local_domain.strip().lower().rstrip(".")
        if not domain:
            return False
        return await AgentModel.filter(local_domain=domain).exclude(id=agent_pk).exists()

    async def domains_in_use(self) -> set[str]:
        return {agent.local_domain for agent in await AgentModel.exclude(local_domain="").only("id", "local_domain")}

    async def list_all(self) -> list[Agent]:
        models = await AgentModel.all().order_by("region", "name")
        return [model.to_struct() for model in models]

    async def list_dedicated_for_org(self, org_id: uuid.UUID) -> list[Agent]:
        models = await AgentModel.filter(owner_org_id=org_id, ownership=str(AgentOwnership.DEDICATED)).order_by(
            "region", "name"
        )
        return [model.to_struct() for model in models]

    async def list_owned_by(self, org_id: uuid.UUID) -> list[Agent]:
        """Every server the organization owns, shared or dedicated."""
        return [model.to_struct() for model in await AgentModel.filter(owner_org_id=org_id)]

    async def count_for_org(self, org_id: uuid.UUID) -> int:
        return await AgentModel.filter(owner_org_id=org_id).count()

    async def names_of(self, agent_pks: set[AgentPk]) -> dict[AgentPk, str]:
        """The name each server is shown by: the one given to it, else its id."""
        rows = await AgentModel.filter(id__in=agent_pks).values("id", "name", "agent_id")
        return {row["id"]: row["name"] or row["agent_id"] for row in rows}

    async def agent_ids_of(self, agent_pks: set[AgentPk]) -> dict[AgentPk, str]:
        if not agent_pks:
            return {}
        rows = await AgentModel.filter(id__in=agent_pks).values("id", "agent_id")
        return {row["id"]: row["agent_id"] for row in rows}

    async def delete(self, agent_pk: AgentPk) -> None:
        """Job history goes with the server; projects still block the removal.

        Its id is kept as retired: a NATS identity cannot be revoked before it expires, so
        a new server under the same id would share subjects with the old credentials.
        """
        async with UnitOfWork.atomic():
            await JobRepository().forget_server(agent_pk)
            removed = await AgentModel.get_or_none(id=agent_pk)
            try:
                deleted = await AgentModel.filter(id=agent_pk).delete()
            except IntegrityError as error:
                raise AgentHasProjectsError(str(agent_pk)) from error
            if removed is not None:
                await RetiredAgentIdModel.update_or_create(
                    defaults={"retired_at": datetime.now(UTC)}, agent_id=removed.agent_id
                )
        if deleted == 0:
            raise AgentNotFoundError(str(agent_pk))


class EnrollmentTokenRepository:
    async def create(
        self,
        org_id: uuid.UUID,
        token_hash: str,
        label: str,
        created_by: uuid.UUID,
        expires_at: datetime,
        timezone: str = "",
    ) -> EnrollmentToken:
        model = await AgentEnrollmentTokenModel.create(
            org_id=org_id,
            token_hash=token_hash,
            label=label,
            created_by=created_by,
            expires_at=expires_at,
            timezone=timezone,
        )
        return model.to_struct()

    async def find(self, token_id: uuid.UUID) -> EnrollmentToken | None:
        model = await AgentEnrollmentTokenModel.get_or_none(id=token_id)
        return model.to_struct() if model else None

    async def find_by_hash(self, token_hash: str) -> EnrollmentToken | None:
        model = await AgentEnrollmentTokenModel.get_or_none(token_hash=token_hash)
        return model.to_struct() if model else None

    async def list_for_org(self, org_id: uuid.UUID) -> list[EnrollmentToken]:
        models = await AgentEnrollmentTokenModel.filter(org_id=org_id).order_by("-created_at").all()
        return [model.to_struct() for model in models]

    async def claim(self, token_id: uuid.UUID, agent_pk: AgentPk) -> bool:
        """False when another enrolment spent it first."""
        claimed = await AgentEnrollmentTokenModel.filter(id=token_id, used_at=None).update(
            used_at=datetime.now(UTC), agent_pk=agent_pk
        )
        return claimed == 1

    async def revoke(self, org_id: uuid.UUID, token_id: uuid.UUID) -> None:
        deleted = await AgentEnrollmentTokenModel.filter(id=token_id, org_id=org_id, used_at=None).delete()
        if deleted == 0:
            raise EnrollmentTokenNotFoundError(str(token_id))
