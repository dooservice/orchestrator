from __future__ import annotations

from collections.abc import Mapping, Sequence

from dooservice_kernel.config import Config
from dooservice_kernel.events import Handler
from dooservice_kernel.ports import Ports
from dooservice_kernel.registry import Listener, Module
from fastapi import FastAPI

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.agents.api import AgentRepository
from dooservice_orchestrator.modules.audit.ports import AuditAnchorStore
from dooservice_orchestrator.modules.bus.ports import JobTransport
from dooservice_orchestrator.modules.environments.events import EnvironmentRemoved, EnvironmentsGone
from dooservice_orchestrator.modules.orgs.events import OrgDeleted

from .agent_router import AgentBackupStorageController
from .backups.figures import StorageFigures
from .backups.health import BackupHealth
from .backups.keeper import StorageKeeper
from .backups.released_copies import ReleasedCopies
from .backups.restore_tests import RestoreTests
from .backups.sweep import UploadSweep
from .config import PlatformStorageConfig
from .destinations import StorageDestinations
from .environment_departure import EnvironmentDeparture
from .exports.exports_router import AgentExportsController
from .exports.filestore_router import AgentFilestoreController
from .exports.unsealed_downloads import UnsealedDownloads, UnsealedDownloadsController
from .org_departure import OrgDeparture
from .ports import BackupLocationsPort, EveryLocation
from .presign import PresignService
from .repository import BackupCopyRepository, OrgStorageRepository
from .router import BackupStorageController
from .service import BackupStorage
from .vault.audit_anchors import RemoteAnchors
from .vault.rules import VaultRules
from .vault.sealing import BackupSealing


class StorageModule(Module):
    name = "storage"
    provides = (
        BackupStorage,
        BackupLocationsPort,
        BackupHealth,
        UnsealedDownloads,
        AuditAnchorStore,
    )
    requires = (BackupLocationsPort,)
    config_sections = (PlatformStorageConfig,)
    orm_model_modules = ("dooservice_orchestrator.modules.storage.models",)

    def __init__(self) -> None:
        self.routers = (
            BackupStorageController().router,
            AgentBackupStorageController().router,
            AgentFilestoreController().router,
            AgentExportsController().router,
            UnsealedDownloadsController().router,
        )
        self.departure = OrgDeparture()

    def subscriptions(self) -> Mapping[type, Handler]:
        return {
            OrgDeleted: self.departure.org_deleted,
            EnvironmentRemoved: self.environment_removed,
            EnvironmentsGone: self.environments_gone,
        }

    async def environment_removed(self, event: EnvironmentRemoved) -> None:
        await EnvironmentDeparture.forget(frozenset({event.environment_id}))

    async def environments_gone(self, event: EnvironmentsGone) -> None:
        await EnvironmentDeparture.forget(event.environment_ids)

    async def on_startup(self, app: FastAPI) -> None:
        """Copies go everywhere unless another module limits where."""
        ports = Ports.of(app)
        ports.provide(BackupLocationsPort, EveryLocation(), default=True)
        config = ports.get(Config)
        customer_storage = OrgStorageRepository(TokenCipher.of(config))
        ports.provide(
            BackupStorage,
            BackupStorage(
                StorageDestinations(
                    config.section(PlatformStorageConfig),
                    customer_storage,
                    ports.get(BackupLocationsPort),
                ),
                PresignService(),
                customer_storage,
                BackupCopyRepository(),
                BackupSealing(config.section(PlatformStorageConfig).seal_key),
            ),
        )
        self.departure.storage = ports.get(BackupStorage)
        ports.provide(BackupHealth, BackupHealth(ports.get(BackupStorage).destinations))
        ports.provide(UnsealedDownloads, UnsealedDownloads(TokenCipher.of(config), config.server.public_url))
        ports.provide(AuditAnchorStore, RemoteAnchors.of(config.section(PlatformStorageConfig)))

    def listeners(self, app: FastAPI) -> Sequence[Listener]:
        ports = Ports.of(app)
        config = ports.get(Config)
        if not config.section(PlatformStorageConfig).enabled:
            return ()
        destinations = ports.get(BackupStorage).destinations
        return (
            StorageKeeper(
                UploadSweep(config.section(PlatformStorageConfig), BackupCopyRepository()),
                StorageFigures(destinations),
                RestoreTests(ports.get(JobTransport), AgentRepository()),
                ReleasedCopies(ports.get(BackupStorage)),
                VaultRules(destinations),
            ),
        )
