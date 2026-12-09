"""The Odoo versions on offer are the ones the published platform has an image for."""

from __future__ import annotations

import uuid

from dooservice_kernel.ports import Ports
from dooservice_transport.releases import AgentBinary, PinnedImage, PlatformImages, ReleaseManifest
from httpx import AsyncClient

from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.testing.factories import Factory

IMAGE = PinnedImage(repository="ghcr.io/dooservice/dooservice-odoo", tag="20.0", digest="sha256:" + "0" * 64)


def publish(app, versions: tuple[str, ...], preview: tuple[str, ...] = ()) -> None:
    binary = AgentBinary(path="agent/x/dooservice-agent", sha256="0" * 64)
    images = PlatformImages(odoo=dict.fromkeys(versions, IMAGE), preview=list(preview))
    manifest = ReleaseManifest(version="1.107.0", binaries={"linux-amd64": binary}, images=images)
    Ports.of(app).get(AgentReleases).current = manifest


async def test_the_versions_are_the_platforms_newest_first(app, client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("owner@example.com")
    publish(app, ("19.0", "21.0", "20.0"), preview=("21.0",))

    listed = (await client.get("/api/v2/odoo-versions")).json()

    offered = [(one["version"], one["preview"]) for one in listed["versions"]]
    assert offered == [("21.0", True), ("20.0", False), ("19.0", False)]
    assert listed["latest"] == "20.0"


async def test_a_version_the_platform_has_no_image_for_is_refused(app, client: AsyncClient, factory: Factory) -> None:
    await factory.signed_in_user("owner@example.com")
    publish(app, ("19.0", "20.0"))

    body = {"name": "shop", "odoo_version": "15.0", "agent_pk": str(uuid.uuid4()), "admin_password": "a-long-password"}
    refused = await client.post("/api/v2/projects", json=body)

    assert (refused.status_code, refused.json()["code"]) == (400, "odoo_version_unsupported")
