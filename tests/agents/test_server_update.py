"""Where a server stands with the published release: one state, for every screen."""

from __future__ import annotations

from dooservice_transport.platform import PinnedImage, PlatformImages
from dooservice_transport.releases import AgentBinary, ReleaseManifest

from dooservice_orchestrator.modules.agents.config import AgentsConfig
from dooservice_orchestrator.modules.agents.domain import AgentPlatform, ComponentReport
from dooservice_orchestrator.modules.agents.releases.releases import AgentReleases
from dooservice_orchestrator.modules.agents.releases.server_update import UpdateState
from dooservice_orchestrator.modules.agents.schemas import AgentResponse
from dooservice_orchestrator.testing.factories import Factory

TRAEFIK = PinnedImage(repository="traefik", tag="v3.7.14", digest="sha256:abc")


def published(canary: list[str] | None = None) -> AgentReleases:
    releases = AgentReleases(AgentsConfig(releases_url=""))
    releases.current = ReleaseManifest(
        version="1.104.0",
        binaries={"linux-amd64": AgentBinary(path="agent/x", sha256="0" * 64)},
        platform="2026.10.1",
        images=PlatformImages(infrastructure={"traefik": TRAEFIK}),
        canary=canary or [],
    )
    return releases


def server(**platform) -> AgentResponse:
    agent = Factory.fake_agent()
    agent.agent_version = "1.104.0"
    agent.platform = AgentPlatform(**platform)
    return AgentResponse.of(agent, published())


def test_a_server_that_never_adopted_a_platform_is_measured_against_the_published_images() -> None:
    response = server(components={"traefik": ComponentReport(revision="latest", current=True)})

    traefik = response.platform.components["traefik"]
    assert traefik.pinned == "v3.7.14"
    assert traefik.current is False
    assert response.update_state is UpdateState.AVAILABLE


def test_a_platform_taken_by_hand_counts_as_reached_whatever_the_ring() -> None:
    response = server(target="2026.10.1")

    assert response.release_reached is True


def test_what_is_left_for_the_window_is_waiting_not_available() -> None:
    response = server(
        adopted="2026.10.1",
        components={"traefik": ComponentReport(revision="v3.7.13", pinned="v3.7.14", current=False)},
    )

    assert response.update_state is UpdateState.WAITING_WINDOW


def test_a_server_with_everything_is_up_to_date() -> None:
    response = server(
        adopted="2026.10.1",
        applied="2026.10.1",
        components={"traefik": ComponentReport(revision="v3.7.14", pinned="v3.7.14")},
    )

    assert response.update_state is UpdateState.UP_TO_DATE


def test_downloading_is_installing_and_a_rolled_back_piece_is_failed() -> None:
    assert server(state="downloading").update_state is UpdateState.INSTALLING
    assert server(adopted="2026.10.1", failed_step="postgres").update_state is UpdateState.FAILED
