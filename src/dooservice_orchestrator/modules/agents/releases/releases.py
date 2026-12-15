from __future__ import annotations

import logging
import uuid

from dooservice_kernel.periodic import Periodic
from dooservice_transport.errors import ReleaseSignatureError
from dooservice_transport.releases import MANIFEST_PATH, SIGNATURE_PATH, AgentVersion, ReleaseManifest, ReleaseSignature
import httpx

from dooservice_orchestrator.modules.cluster.domain import EveryReplica
from dooservice_protocol.jobs import JobKind

from ..config import AgentsConfig
from ..constants import REFRESH_INTERVAL_SECONDS
from ..errors import AgentUpdateRequiredError, OdooVersionUnsupportedError
from ..models import AgentModel

log = logging.getLogger(__name__)


class AgentReleases:
    """Read from the signed manifest the servers update from, so the panel's current
    version is the one they install. On a failed read the last good one is kept; before
    the first, only the configured floor applies. A manifest the server says is unchanged is
    neither downloaded nor verified again."""

    def __init__(self, config: AgentsConfig) -> None:
        self.releases_url = config.releases_url.rstrip("/")
        self.floor = config.min_version
        self.current: ReleaseManifest | None = None
        self.etag = ""

    @property
    def latest_version(self) -> str:
        return self.current.version if self.current else ""

    @property
    def latest_platform(self) -> str:
        return self.current.platform if self.current else ""

    @property
    def odoo_versions(self) -> list[str]:
        """Newest first."""
        return self.current.images.odoo_versions if self.current else []

    @property
    def odoo_preview(self) -> list[str]:
        return self.current.images.preview if self.current else []

    @property
    def latest_odoo(self) -> str:
        return self.current.images.latest_odoo if self.current else ""

    def ensure_odoo(self, version: str) -> None:
        """Refuses nothing before the first manifest is read."""
        if self.odoo_versions and version not in self.odoo_versions:
            raise OdooVersionUnsupportedError(version, self.odoo_versions)

    @property
    def min_version(self) -> str:
        published = self.current.min_version if self.current else ""
        return max(published, self.floor, key=AgentVersion.key) if published or self.floor else ""

    def requires_update(self, agent_version: str) -> bool:
        return AgentVersion.older(agent_version, self.min_version)

    async def ensure_supported(self, agent_pk: uuid.UUID, agent_id: str, kind: str) -> None:
        """Below the minimum version, updating is the only job an agent is sent."""
        if kind == JobKind.AGENT_UPDATE or not self.min_version:
            return
        agent = await AgentModel.get_or_none(id=agent_pk).only("id", "agent_version")
        if agent is not None and self.requires_update(agent.agent_version):
            raise AgentUpdateRequiredError(agent_id, agent.agent_version, self.min_version)

    def outdated(self, agent_version: str) -> bool:
        return AgentVersion.older(agent_version, self.latest_version)

    async def refresh(self) -> None:
        if not self.releases_url:
            return
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                unchanged = {"If-None-Match": self.etag} if self.etag and self.current else {}
                document = await client.get(f"{self.releases_url}/{MANIFEST_PATH}", headers=unchanged)
                if document.status_code == httpx.codes.NOT_MODIFIED:
                    return
                document.raise_for_status()
                signature = await client.get(f"{self.releases_url}/{SIGNATURE_PATH}")
                signature.raise_for_status()
            self.current = ReleaseSignature.verify(document.content, signature.text)
            self.etag = document.headers.get("ETag", "")
        except (httpx.HTTPError, ReleaseSignatureError):
            log.warning("could not read the agent release manifest; keeping %s", self.latest_version or "none")


class ReleaseWatcher(EveryReplica, Periodic):
    """Every replica keeps its own copy of the manifest, so every replica refreshes it."""

    def __init__(self, releases: AgentReleases) -> None:
        self.releases = releases
        super().__init__("release watcher", self.releases.refresh, every=REFRESH_INTERVAL_SECONDS)
