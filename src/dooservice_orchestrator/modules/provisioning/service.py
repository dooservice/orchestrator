"""Orders a server in the customer's own cloud account so it comes up already enrolled.

The credential, the machine and the invoice are the customer's.
"""

from __future__ import annotations

from datetime import UTC, datetime
import uuid

from dooservice_orchestrator.modules.agents.api import AgentRepository, EnrollmentService, EnrollmentTokenRepository

from .cloud_init import CloudInit
from .clouds import Cloud, Clouds
from .domain import CloudCatalog, CloudCredential, CloudName, CloudServer, MachineState, ProvisionedServer
from .errors import CloudNotConfiguredError, CloudRejectedError
from .repository import CloudCredentialRepository, ProvisionedServerRepository


class ServerProvisioning:
    def __init__(
        self,
        credentials: CloudCredentialRepository,
        servers: ProvisionedServerRepository,
        enrollment: EnrollmentService,
        tokens: EnrollmentTokenRepository,
        agents: AgentRepository,
        cloud_init: CloudInit,
    ) -> None:
        self.credentials = credentials
        self.servers = servers
        self.enrollment = enrollment
        self.tokens = tokens
        self.agents = agents
        self.cloud_init = cloud_init

    async def api_for(self, org_id: uuid.UUID, cloud: CloudName) -> Cloud:
        token = await self.credentials.token_for(org_id, cloud)
        if token is None:
            raise CloudNotConfiguredError(str(cloud))
        return Clouds.api(cloud, token)

    async def save_credential(
        self, org_id: uuid.UUID, cloud: CloudName, token: str, label: str, updated_by: uuid.UUID
    ) -> CloudCredential:
        """Proves the key by listing the catalogue before storing it."""
        await Clouds.api(cloud, token).catalog()
        return await self.credentials.save(org_id, cloud, token, label, updated_by)

    async def catalog(self, org_id: uuid.UUID, cloud: CloudName) -> CloudCatalog:
        return await (await self.api_for(org_id, cloud)).catalog()

    async def inventory(self, org_id: uuid.UUID, cloud: CloudName) -> list[CloudServer]:
        """Prices come from the catalogue: not every provider reports one on an existing server."""
        api = await self.api_for(org_id, cloud)
        machines = await api.servers()
        prices = {size.id: size for size in (await api.catalog()).sizes}
        ours = await self.agents.addresses_in_use(org_id)
        for machine in machines:
            size = prices.get(machine.size)
            if size is not None:
                machine.monthly_price = size.monthly_price
                machine.currency = size.currency
            machine.enrolled = machine.ip in ours
        return machines

    async def launch(
        self,
        org_id: uuid.UUID,
        cloud: CloudName,
        name: str,
        region: str,
        size: str,
        created_by: uuid.UUID,
        timezone: str = "",
    ) -> ProvisionedServer:
        """The token is issued first: it travels in the boot script and is the only
        thing that ties the server to this organization."""
        hostname = self.cloud_init.hostname(name)
        api = await self.api_for(org_id, cloud)
        issued = await self.enrollment.issue(org_id, created_by, f"server {hostname}", timezone)
        machine = await api.create(hostname, region, size, self.cloud_init.script(issued.plaintext, region))
        return await self.servers.record(
            org_id=org_id,
            cloud=cloud,
            provider_id=machine.provider_id,
            name=hostname,
            region=region,
            size=size,
            ip=machine.ip,
            token_id=issued.record.id,
            created_by=created_by,
        )

    async def track(self, org_id: uuid.UUID) -> list[ProvisionedServer]:
        return [await self.refresh(server) for server in await self.servers.list_for_org(org_id)]

    async def refresh(self, server: ProvisionedServer) -> ProvisionedServer:
        """The agent claiming its token is what makes a server ready, not the provider
        reporting it running. An unreachable provider leaves the row unchanged."""
        if server.state in (MachineState.READY, MachineState.FAILED):
            return server
        token = await self.tokens.find(server.token_id) if server.token_id else None
        if token is not None and token.used_at is not None:
            return await self.settled(server, MachineState.READY)
        try:
            machine = await (await self.api_for(server.org_id, server.cloud)).fetch(server.provider_id)
        except (CloudRejectedError, CloudNotConfiguredError):
            return server
        if machine is None:
            return await self.settled(server, MachineState.FAILED, detail="the provider no longer has this server")
        if token is not None and token.expires_at <= datetime.now(UTC):
            return await self.settled(
                server, MachineState.FAILED, machine.ip, "the installer never claimed this server"
            )
        state = MachineState.INSTALLING if machine.running else MachineState.CREATING
        return await self.settled(server, state, machine.ip)

    async def settled(
        self, server: ProvisionedServer, state: MachineState, ip: str = "", detail: str = ""
    ) -> ProvisionedServer:
        await self.servers.settle(server.id, state, ip, detail)
        return await self.servers.get(server.org_id, server.id)

    async def discard(self, org_id: uuid.UUID, server_id: uuid.UUID) -> None:
        """Drops only the record; the machine is never deleted, that is the customer's call."""
        await self.servers.get(org_id, server_id)
        await self.servers.forget(server_id)

    @staticmethod
    def clouds() -> tuple[CloudName, ...]:
        return tuple(Clouds.BY_NAME)
