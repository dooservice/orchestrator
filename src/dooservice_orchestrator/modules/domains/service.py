from __future__ import annotations

from collections.abc import Container
import logging
import string
from typing import ClassVar
import uuid

from dooservice_dns import DnsManager, DnsManagerFactory
from dooservice_models import AnyDnsProvider, CloudflareGlobalKey, CloudflareToken
from dooservice_orchestrator.modules.domains.constants import RESERVED_LABELS
from dooservice_protocol import EnvironmentMode

from .config import PlatformDnsConfig, PlatformDomainConfig
from .domain import HostnameOwner, Reconciliation
from .errors import (
    DnsCredentialMissingError,
    DnsProviderNotSupportedError,
    HostnameTakenError,
    InstanceNameInvalidError,
)
from .repository import PublishedHostnameRepository

log = logging.getLogger(__name__)


class DnsProviderFactory:
    """Only providers the DNS package can write with are accepted, so a bad one fails at boot."""

    @staticmethod
    def build(config: PlatformDnsConfig) -> AnyDnsProvider | None:
        match config.provider:
            case "":
                return None
            case "cloudflare_token":
                if not config.cloudflare_api_token:
                    raise DnsCredentialMissingError(config.provider, "cloudflare_api_token")
                return CloudflareToken(api_token=config.cloudflare_api_token)
            case "cloudflare_global_key":
                if not config.cloudflare_email:
                    raise DnsCredentialMissingError(config.provider, "cloudflare_email")
                if not config.cloudflare_global_key:
                    raise DnsCredentialMissingError(config.provider, "cloudflare_global_key")
                return CloudflareGlobalKey(email=config.cloudflare_email, api_key=config.cloudflare_global_key)
            case unsupported:
                raise DnsProviderNotSupportedError(unsupported)


class PlatformDomains:
    """Hostnames, the records behind them, and the memory of having published them.

    Kept together so a name is derived once: the certificate and the record must be for the
    same hostname the agent is told to serve.
    """

    def __init__(self, config: PlatformDomainConfig, dns_manager: DnsManager) -> None:
        self.config = config
        self.dns_manager = dns_manager
        self.published = PublishedHostnameRepository()

    @classmethod
    def from_config(cls, config: PlatformDomainConfig) -> PlatformDomains:
        return cls(config, DnsManagerFactory.create_dns_manager(DnsProviderFactory.build(config.dns)))

    @property
    def base_domain(self) -> str:
        return self.config.base_domain

    ALLOWED_IN_A_NAME: ClassVar[set[str]] = set(string.ascii_lowercase + string.digits + "-")

    def instance_domain(self, name: str) -> str:
        """One label under the platform's domain; a dot is refused rather than trimmed.

        Outside our domain there is no record we can write and no ACME challenge we can answer.
        An empty name, or an install with no platform domain, returns the input as is.
        """
        name = name.strip().lower()
        if not name or not self.config.base_domain:
            return name
        if set(name) - self.ALLOWED_IN_A_NAME or name.startswith("-") or name.endswith("-"):
            raise InstanceNameInvalidError(name)
        if name in RESERVED_LABELS:
            raise InstanceNameInvalidError(name)
        return f"{name}.{self.config.base_domain}"

    def domain_for_server(self, agent_id: str, taken: Container[str] = ()) -> str:
        """A domain derived from the server's name, for a private server that was never asked for one.

        A name already in `taken` gets a numeric suffix so a second server never takes over
        the first one's records.
        """
        label = "".join(character if character in self.ALLOWED_IN_A_NAME else "-" for character in agent_id.lower())
        label = label.strip("-")[:48].strip("-")
        if not label or not self.config.base_domain:
            return ""
        candidate = f"{label}.{self.config.base_domain}"
        attempt = 2
        while candidate in taken:
            candidate = f"{label}-{attempt}.{self.config.base_domain}"
            attempt += 1
        return candidate

    def environment_name(self, project_name: str, mode: EnvironmentMode, environment_id: uuid.UUID) -> str:
        """Must stay in step with `EnvironmentService.build_environment` in the SDK."""
        if mode == EnvironmentMode.PRODUCTION:
            return project_name
        return f"{project_name}-{mode}-{environment_id.hex[:4]}"

    async def publish(
        self,
        label: str,
        target: str,
        owner_kind: HostnameOwner,
        owner_id: str,
        project_id: uuid.UUID | None = None,
        agent_pk: uuid.UUID | None = None,
        suffix: str = "",
    ) -> str:
        """Write the record and remember it; `suffix` replaces the platform domain for a private server.

        Idempotent against the row, not the provider, so the heartbeat can call it freely.
        An empty target still writes the row; the next reconcile or heartbeat completes it.
        """
        root = suffix or self.config.base_domain
        if not label or not root:
            return ""

        fqdn = f"{label}.{root}"
        holder = await self.published.by_fqdn(fqdn)
        if holder is not None and (holder.owner_kind, holder.owner_id) != (str(owner_kind), owner_id):
            raise HostnameTakenError(fqdn)
        existing = await self.published.find(owner_kind, owner_id)

        if existing is not None and existing.fqdn == fqdn and existing.target == target:
            return fqdn

        if target:
            await self.dns_manager.ensure_record(fqdn, target)
            log.info("Published %s → %s", fqdn, target)
        if existing is not None and existing.fqdn != fqdn:
            await self.retire_record(existing.fqdn)

        await self.published.save(owner_kind, owner_id, label, fqdn, target, project_id, agent_pk)
        return fqdn

    async def is_taken(self, label: str) -> bool:
        return (
            bool(self.config.base_domain)
            and await self.published.by_fqdn(f"{label}.{self.config.base_domain}") is not None
        )

    async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str:
        row = await self.published.take(owner_kind, owner_id)
        if row is None:
            return ""
        await self.retire_record(row.fqdn)
        return row.fqdn

    async def retract_project(self, project_id: uuid.UUID) -> list[str]:
        return [await self.withdraw(row.fqdn) for row in await self.published.take_for_project(project_id)]

    async def retract_agent(self, agent_pk: uuid.UUID) -> list[str]:
        return [await self.withdraw(row.fqdn) for row in await self.published.take_for_agent(agent_pk)]

    async def withdraw(self, fqdn: str) -> str:
        await self.retire_record(fqdn)
        return fqdn

    async def retire_record(self, fqdn: str) -> None:
        """Never fatal: the row is already gone, so failing would only break a half-done delete."""
        if not fqdn:
            return
        try:
            await self.dns_manager.remove_record(fqdn)
            log.info("Withdrew %s", fqdn)
        except Exception:
            log.exception("could not withdraw %s; the record may be left behind", fqdn)

    async def republish_for_agent(self, agent_pk: uuid.UUID, target: str, suffix: str = "") -> list[str]:
        """Point this server's names at its new address."""
        moved: list[str] = []
        root = suffix or self.config.base_domain
        for row in await self.published.list_for_agent(agent_pk):
            if row.target == target and row.fqdn == f"{row.label}.{root}":
                continue
            moved.append(
                await self.publish(
                    row.label,
                    target,
                    HostnameOwner(row.owner_kind),
                    row.owner_id,
                    row.project_id,
                    row.agent_pk,
                    suffix=suffix,
                )
            )
        return moved

    async def reconcile(
        self, addresses: dict[uuid.UUID, str], suffixes: dict[uuid.UUID, str] | None = None
    ) -> Reconciliation:
        """Repair drift from a base-domain change or a server address change missed by the heartbeat.

        `addresses` maps agent pk to current IP; a row whose agent is missing keeps its target.
        """
        outcome = Reconciliation()
        suffixes = suffixes or {}
        for row in await self.published.list_all():
            outcome.checked += 1
            target = str(row.target)
            if row.agent_pk:
                target = addresses.get(row.agent_pk, target)
            root = suffixes.get(row.agent_pk) or self.config.base_domain if row.agent_pk else self.config.base_domain
            wanted = f"{row.label}.{root}" if root else ""
            if wanted == row.fqdn and target == row.target:
                continue
            try:
                await self.publish(
                    row.label,
                    target,
                    HostnameOwner(row.owner_kind),
                    row.owner_id,
                    row.project_id,
                    row.agent_pk,
                )
            except Exception as error:
                outcome.failed[row.fqdn] = str(error)
                log.error("could not republish %s: %s", row.fqdn, error)
                continue
            outcome.republished.append(wanted or row.fqdn)
        log.info("Hostname reconciliation: %s", outcome.summary())
        return outcome

    async def close(self) -> None:
        await self.dns_manager.close()


class NullPlatformDomains:
    """Used when no platform domain is configured, so callers stay unconditional."""

    base_domain = ""

    def instance_domain(self, name: str) -> str:
        return name.strip().lower()

    def domain_for_server(self, agent_id: str, taken: Container[str] = ()) -> str:
        return ""

    def environment_name(self, project_name: str, mode: EnvironmentMode, environment_id: uuid.UUID) -> str:
        if mode == EnvironmentMode.PRODUCTION:
            return project_name
        return f"{project_name}-{mode}-{environment_id.hex[:4]}"

    async def publish(
        self,
        label: str,
        target: str,
        owner_kind: HostnameOwner,
        owner_id: str,
        project_id: uuid.UUID | None = None,
        agent_pk: uuid.UUID | None = None,
        suffix: str = "",
    ) -> str:
        return f"{label}.{suffix}" if label and suffix else ""

    async def is_taken(self, label: str) -> bool:
        return False

    async def retract(self, owner_kind: HostnameOwner, owner_id: str) -> str:
        return ""

    async def withdraw(self, fqdn: str) -> str:
        return ""

    async def retract_project(self, project_id: uuid.UUID) -> list[str]:
        return []

    async def retract_agent(self, agent_pk: uuid.UUID) -> list[str]:
        return []

    async def republish_for_agent(self, agent_pk: uuid.UUID, target: str, suffix: str = "") -> list[str]:
        return []

    async def reconcile(
        self, addresses: dict[uuid.UUID, str], suffixes: dict[uuid.UUID, str] | None = None
    ) -> Reconciliation:
        return Reconciliation()

    async def close(self) -> None:
        return None


__all__ = [
    "DnsProviderFactory",
    "HostnameOwner",
    "NullPlatformDomains",
    "PlatformDomains",
    "Reconciliation",
]
