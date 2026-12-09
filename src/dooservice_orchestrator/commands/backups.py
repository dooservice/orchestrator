"""Backups across the fleet: where they are kept, retention, sweeps, and taking them now."""

from __future__ import annotations

import logging

from dooservice_kernel.config import Config

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.database.engine import OrchestratorDatabase
from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.repository import AgentRepository
from dooservice_orchestrator.modules.bus.api import NatsJobTransport
from dooservice_orchestrator.modules.jobs.repository import JobRepository
from dooservice_orchestrator.modules.jobs.service import JobDispatcher
from dooservice_orchestrator.modules.nats_identity.config import NatsConfig
from dooservice_orchestrator.modules.storage.backups.adoption import BackupAdoption
from dooservice_orchestrator.modules.storage.backups.fleet_backups import FleetBackups
from dooservice_orchestrator.modules.storage.backups.leftover_copies import LeftoverCopies
from dooservice_orchestrator.modules.storage.backups.orphans import OrphanScan
from dooservice_orchestrator.modules.storage.backups.pruning import FleetPruning
from dooservice_orchestrator.modules.storage.backups.sweep import UploadSweep
from dooservice_orchestrator.modules.storage.config import PlatformStorageConfig
from dooservice_orchestrator.modules.storage.destinations import StorageDestinations
from dooservice_orchestrator.modules.storage.presign import PresignService
from dooservice_orchestrator.modules.storage.repository import BackupCopyRepository, OrgStorageRepository
from dooservice_orchestrator.modules.storage.service import BackupStorage

log = logging.getLogger(__name__)


class BackupsCommands:
    async def backup_storage(
        self,
        *,
        adopt: str = "",
        rebuild: bool = False,
        prune: bool = False,
        org: str = "",
        forget_history: bool = False,
        sweep: bool = False,
        orphans: bool = False,
        leftovers: bool = False,
        apply: bool = False,
    ) -> None:
        """Show where backups are kept, and bring existing ones into the record.

        Args:
            adopt: Name of the destination that already holds today's backups. Asks
                every server what it has and records each object against it.
            rebuild: Clear that destination's rows before adopting again. Deletes rows,
                never objects.
            prune: Run the retention policy over every environment. Reports unless
                --apply is given too.
            org: The organization id --prune acts on. Required with --apply.
            forget_history: With --prune, delete the records of backups that no longer
                have a file, on agents that support it.
            sweep: Run the daily storage sweep now: unfinished uploads, stale and
                failed copies, expired vault copies. Reports unless --apply is given.
            orphans: List the objects in the platform's buckets that nothing on file
                points at, a week old or more. With --apply, delete them.
            leftovers: List the copies of projects that no longer exist, a month after the
                last of them. With --apply, delete them; vault copies expire by themselves.
            apply: Turn --prune, --sweep, --orphans or --leftovers from a report into an action.
                There is no undo.
        """
        config = OrchestratorSettings.load()
        platform = config.section(PlatformStorageConfig)
        if not platform.enabled:
            print("No platform storage configured: add [[platform_storage.destinations]] to config.toml.")
            return

        print("Destinations:")
        for entry in platform.destinations:
            print(f"  {entry.name:<16} {entry.endpoint}  bucket={entry.bucket}")

        if sweep:
            await self.sweep_uploads(config, apply)
            return

        if orphans:
            await self.clear_orphans(config, apply)
            return

        if leftovers:
            await self.clear_leftovers(config, platform, apply)
            return

        if prune:
            if apply and not org:
                print("\n--prune --apply needs --org <organization id>. Nothing was deleted.")
                return
            await self.prune_backups(config, apply, org, forget_history)
            return

        if not adopt:
            print("\nPass --adopt <destination> to record the backups that already exist there,")
            print("or --prune to see what the retention policy would let go.")
            return

        if adopt not in {entry.name for entry in platform.destinations}:
            print(f"\nNo destination named {adopt!r}. Nothing was adopted.")
            return

        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        cipher = TokenCipher.of(config)
        customer_storage = OrgStorageRepository(cipher)
        storage = BackupStorage(
            StorageDestinations(platform, customer_storage),
            PresignService(),
            customer_storage,
            BackupCopyRepository(),
        )
        await engine.init()
        await transport.connect()
        try:
            outcome = await BackupAdoption(storage, transport, AgentRepository(), adopt).run(rebuild=rebuild)
        finally:
            await transport.close()
            await engine.close()

        print(f"\n{outcome.summary()}")
        for environment_id in outcome.unreachable:
            print(f"  unreachable: {environment_id}")
        for subject, error in outcome.refused.items():
            print(f"  refused:     {subject} — {error}")
        if outcome.unreachable:
            print("\nThose servers were off. Running this again finishes the job — it is idempotent.")
        if outcome.refused:
            print("\nThe refusals above will not fix themselves; they need looking at.")

    async def prune_backups(self, config: Config, apply: bool, org: str = "", forget_history: bool = False) -> None:
        if apply:
            log.warning("operator applied retention by hand for organization %s", org)
        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        await engine.init()
        await transport.connect()
        try:
            outcome = await FleetPruning(transport, AgentRepository()).run(
                dry_run=not apply, org_id=org, forget_history=forget_history
            )
        finally:
            await transport.close()
            await engine.close()

        print(f"\n{outcome.summary()}")
        for environment_id in outcome.unreachable:
            print(f"  unreachable: {environment_id}")
        for environment_id, error in outcome.refused.items():
            print(f"  refused:     {environment_id} — {error}")
        if outcome.too_old:
            print(f"\n{len(outcome.too_old)} environments are on agents that cannot purge yet; update them first.")
        if outcome.dry_run and outcome.retired:
            print("\nNothing was deleted. Pass --apply to carry that out; there is no undo.")

    async def sweep_uploads(self, config: Config, apply: bool) -> None:
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            storage = config.section(PlatformStorageConfig)
            outcome = await UploadSweep(storage, BackupCopyRepository()).run(dry_run=not apply)
        finally:
            await engine.close()
        print(f"\n{outcome.summary()}")
        if outcome.dry_run and (outcome.aborted or outcome.settled or outcome.forgotten or outcome.expired):
            print("\nNothing was changed. Pass --apply to carry that out.")

    async def clear_orphans(self, config: Config, apply: bool) -> None:
        engine = OrchestratorDatabase.engine(config.database.url)
        await engine.init()
        try:
            storage = config.section(PlatformStorageConfig)
            platform = StorageDestinations(storage, OrgStorageRepository()).platform_destinations()
            for destination in platform:
                scan = OrphanScan(destination)
                found = await scan.found()
                print(f"\n{destination.name}: {len(found)} objects with nothing on file")
                for entry in found[:50]:
                    print(f"  {entry.key}  {entry.size / 1024**2:.1f} MB  {entry.modified:%Y-%m-%d}")
                if apply and found:
                    log.warning("operator deleted the orphans of %s", destination.name)
                    removed, freed = await scan.remove()
                    print(f"  deleted {removed} objects, {freed / 1024**3:.2f} GB")
        finally:
            await engine.close()
        if not apply:
            print("\nNothing was deleted. Pass --apply to delete them; there is no undo.")

    async def clear_leftovers(self, config: Config, platform: PlatformStorageConfig, apply: bool) -> None:
        engine = OrchestratorDatabase.engine(config.database.url)
        customer_storage = OrgStorageRepository(TokenCipher.of(config))
        storage = BackupStorage(
            StorageDestinations(platform, customer_storage),
            PresignService(),
            customer_storage,
            BackupCopyRepository(),
        )
        await engine.init()
        try:
            leftovers = LeftoverCopies(storage)
            found = await leftovers.found()
            print(f"\n{len(found)} environments of projects that no longer exist:")
            for entry in sorted(found, key=lambda item: item.size, reverse=True):
                outcome = f"  {await leftovers.remove(entry)} copies deleted" if apply else ""
                print(
                    f"  {entry.name:<34} {len(entry.backups):>3} backups  {entry.size / 1024**2:8.1f} MB"
                    f"  newest {entry.newest:%Y-%m-%d}{outcome}"
                )
        finally:
            await engine.close()
        if not apply:
            print("\nNothing was deleted. Pass --apply to delete them; there is no undo.")

    async def backup_now(self, *, environment: str = "", apply: bool = False) -> None:
        """Back up every production environment now, one after another, as the panel would.

        Args:
            environment: Only this environment id.
            apply: Ask for the backups. Without it, lists which ones it would take.
        """
        config = OrchestratorSettings.load()
        releases = AgentReleases(config.section(AgentsConfig))
        await releases.refresh()
        engine = OrchestratorDatabase.engine(config.database.url)
        transport = NatsJobTransport(config.section(NatsConfig))
        await engine.init()
        await transport.connect()
        try:
            backups = FleetBackups(JobDispatcher(transport, JobRepository(), releases), AgentRepository())
            outcome = await backups.run(dry_run=not apply, environment_id=environment)
        finally:
            await transport.close()
            await engine.close()

        if outcome.dry_run:
            for label in outcome.done:
                print(f"  {label}")
        for label, problem in outcome.failed.items():
            print(f"  failed: {label} — {problem}")
        print(f"\n{outcome.summary()}")
        if outcome.dry_run and outcome.done:
            print("Nothing was asked. Pass --apply to take them.")
