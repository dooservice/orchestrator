"""The only wiring point: every module of this package is named here and nowhere else, and
those other installed packages offer under the `dooservice_kernel.modules` entry points join them.

Kept out of `modules/__init__.py`, which runs before every submodule, so importing one
feature does not build the whole application.
"""

from __future__ import annotations

from dooservice_kernel.discovery import ModuleDiscovery
from dooservice_kernel.registry import Module

from dooservice_orchestrator.modules.access.module import AccessModule
from dooservice_orchestrator.modules.addons.module import AddonsModule
from dooservice_orchestrator.modules.agents.module import AgentsModule
from dooservice_orchestrator.modules.alerts.module import AlertsModule
from dooservice_orchestrator.modules.audience.module import AudienceModule
from dooservice_orchestrator.modules.audit.module import AuditModule
from dooservice_orchestrator.modules.bus.module import BusModule
from dooservice_orchestrator.modules.certificates.module import CertificatesModule
from dooservice_orchestrator.modules.cluster.module import ClusterModule
from dooservice_orchestrator.modules.collector.module import CollectorModule
from dooservice_orchestrator.modules.connect.module import ConnectModule
from dooservice_orchestrator.modules.console.module import ConsoleModule
from dooservice_orchestrator.modules.domains.module import DomainsModule
from dooservice_orchestrator.modules.environments.module import EnvironmentsModule
from dooservice_orchestrator.modules.github.module import GitHubModule
from dooservice_orchestrator.modules.identity.module import IdentityModule
from dooservice_orchestrator.modules.jobs.module import JobsModule
from dooservice_orchestrator.modules.live.module import LiveModule
from dooservice_orchestrator.modules.mcp.module import McpModule
from dooservice_orchestrator.modules.nats_identity.module import NatsIdentityModule
from dooservice_orchestrator.modules.notifications.module import NotificationsModule
from dooservice_orchestrator.modules.orgs.module import OrgsModule
from dooservice_orchestrator.modules.projects.module import ProjectsModule
from dooservice_orchestrator.modules.provisioning.module import ProvisioningModule
from dooservice_orchestrator.modules.resources.module import ResourcesModule
from dooservice_orchestrator.modules.status_pages.module import StatusPagesModule
from dooservice_orchestrator.modules.storage.module import StorageModule


class OrchestratorModules:
    @staticmethod
    def enabled_modules() -> tuple[Module, ...]:
        """A fresh set each call, since a module owns its routers.

        Order is boot order, except that a module boots after those providing the ports it requires.
        """
        return (
            ClusterModule(),
            AuditModule(),
            NotificationsModule(),
            IdentityModule(),
            OrgsModule(),
            AccessModule(),
            DomainsModule(),
            AgentsModule(),
            ProvisioningModule(),
            NatsIdentityModule(),
            BusModule(),
            JobsModule(),
            ProjectsModule(),
            ResourcesModule(),
            StorageModule(),
            AudienceModule(),
            AlertsModule(),
            EnvironmentsModule(),
            ConsoleModule(),
            CertificatesModule(),
            GitHubModule(),
            AddonsModule(),
            ConnectModule(),
            StatusPagesModule(),
            LiveModule(),
            CollectorModule(),
            McpModule(),
            *ModuleDiscovery().installed(),
        )
