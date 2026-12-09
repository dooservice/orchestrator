from __future__ import annotations

import uuid

from dooservice_orchestrator.credentials.tokens import TokenCipher

from .constants import HINT_LENGTH
from .domain import CloudCredential, CloudName, MachineState, ProvisionedServer
from .errors import ProvisionedServerNotFoundError
from .models import CloudCredentialModel, ProvisionedServerModel


class CloudCredentialRepository:
    """The only place a customer's cloud key is sealed or opened; routes never hold one."""

    def __init__(self, cipher: TokenCipher) -> None:
        self.cipher = cipher

    async def save(
        self, org_id: uuid.UUID, cloud: CloudName, token: str, label: str, updated_by: uuid.UUID
    ) -> CloudCredential:
        result = await CloudCredentialModel.update_or_create(
            org_id=org_id,
            cloud=str(cloud),
            defaults={
                "token": self.cipher.encrypt(token),
                "token_hint": token[-HINT_LENGTH:],
                "label": label,
                "updated_by": updated_by,
            },
        )
        return self.as_shown(result[0])

    async def list_for_org(self, org_id: uuid.UUID) -> list[CloudCredential]:
        models = await CloudCredentialModel.filter(org_id=org_id).order_by("cloud")
        return [self.as_shown(model) for model in models]

    async def token_for(self, org_id: uuid.UUID, cloud: CloudName) -> str | None:
        model = await CloudCredentialModel.get_or_none(org_id=org_id, cloud=str(cloud))
        return self.cipher.decrypt(model.token) if model else None

    async def forget(self, org_id: uuid.UUID, cloud: CloudName) -> None:
        await CloudCredentialModel.filter(org_id=org_id, cloud=str(cloud)).delete()

    @staticmethod
    def as_shown(model: CloudCredentialModel) -> CloudCredential:
        return CloudCredential(
            org_id=model.org_id,
            cloud=CloudName(model.cloud),
            label=model.label,
            token_hint=model.token_hint,
            updated_at=model.updated_at,
        )


class ProvisionedServerRepository:
    async def record(
        self,
        org_id: uuid.UUID,
        cloud: CloudName,
        provider_id: str,
        name: str,
        region: str,
        size: str,
        ip: str,
        token_id: uuid.UUID,
        created_by: uuid.UUID,
    ) -> ProvisionedServer:
        model = await ProvisionedServerModel.create(
            org_id=org_id,
            cloud=str(cloud),
            provider_id=provider_id,
            name=name,
            region=region,
            size=size,
            ip=ip,
            token_id=token_id,
            created_by=created_by,
            state=str(MachineState.CREATING),
        )
        return self.as_struct(model)

    async def list_for_org(self, org_id: uuid.UUID) -> list[ProvisionedServer]:
        models = await ProvisionedServerModel.filter(org_id=org_id).order_by("-created_at")
        return [self.as_struct(model) for model in models]

    async def get(self, org_id: uuid.UUID, server_id: uuid.UUID) -> ProvisionedServer:
        model = await ProvisionedServerModel.get_or_none(id=server_id, org_id=org_id)
        if model is None:
            raise ProvisionedServerNotFoundError(str(server_id))
        return self.as_struct(model)

    async def settle(self, server_id: uuid.UUID, state: MachineState, ip: str | None = None, detail: str = "") -> None:
        """An empty `ip` keeps the stored one: a machine reports none while it is being built."""
        changes: dict[str, str] = {"state": str(state), "detail": detail}
        if ip:
            changes["ip"] = ip
        await ProvisionedServerModel.filter(id=server_id).update(**changes)

    async def forget(self, server_id: uuid.UUID) -> None:
        await ProvisionedServerModel.filter(id=server_id).delete()

    @staticmethod
    def as_struct(model: ProvisionedServerModel) -> ProvisionedServer:
        return ProvisionedServer(
            id=model.id,
            org_id=model.org_id,
            cloud=CloudName(model.cloud),
            provider_id=model.provider_id,
            name=model.name,
            region=model.region,
            size=model.size,
            ip=model.ip,
            state=MachineState(model.state),
            detail=model.detail,
            token_id=model.token_id,
            created_at=model.created_at,
        )
