"""Does a real NATS server honour what we sign?

Everything else in this module is our own opinion about a claim format. Only the
server settles it. This builds a throwaway trust chain with the official `nsc`,
boots nats-server on it, mints credentials with our minter, and checks that each
profile can reach exactly what it should and nothing more.

Opt-in: needs Docker, takes a few seconds, and is skipped otherwise.

    uv run pytest -m docker
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

import nats
import nats.errors
from nats.js.api import ConsumerConfig
import pytest

from dooservice_orchestrator.modules.nats_identity import CredentialMinter, profiles

pytestmark = pytest.mark.docker

BOX = "natsio/nats-box:latest"
SERVER = "nats:2.14"
ACCOUNT = "DOOSERVICE"


def docker(*args: str, check: bool = True, with_stderr: bool = False) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=180, check=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args)} failed: {result.stderr}")
    return result.stdout + result.stderr if with_stderr else result.stdout


@pytest.fixture(scope="module")
def trust_chain(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    if shutil.which("docker") is None:
        pytest.skip("docker is not available")

    keys = tmp_path_factory.mktemp("nats-keys")
    box = [
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{keys}:/nsc",
        "-e",
        "HOME=/nsc",
        BOX,
        "sh",
        "-c",
    ]

    docker(
        *box,
        f"""
        nsc add operator --name Test --sys >/dev/null
        nsc add account --name {ACCOUNT} >/dev/null
        nsc edit account {ACCOUNT} --js-disk-storage 1G --js-mem-storage 64M >/dev/null
        nsc edit account {ACCOUNT} --sk generate >/dev/null
        nsc generate config --mem-resolver > /nsc/operator.conf
        sk=$(nsc describe account {ACCOUNT} --field 'nats.signing_keys[0]' | tr -d '"')
        acct=$(nsc describe account {ACCOUNT} --field 'sub' | tr -d '"')
        find /nsc/nkeys -name "$sk.nk" -exec cat {{}} \\; > /nsc/signing.seed
        echo "$acct" > /nsc/account.public
    """,
    )

    config = keys / "nats.conf"
    config.write_text((keys / "operator.conf").read_text() + "\njetstream { store_dir: /tmp/js }\n")

    container = docker(
        "run",
        "-d",
        "-P",
        "-v",
        f"{config}:/etc/nats.conf:ro",
        SERVER,
        "-c",
        "/etc/nats.conf",
    ).strip()

    try:
        port = json.loads(docker("inspect", container))[0]["NetworkSettings"]["Ports"]["4222/tcp"][0]["HostPort"]
        _await_ready(container)
        yield {
            "signing_key": (keys / "signing.seed").read_text().strip(),
            "account": (keys / "account.public").read_text().strip(),
            "keys_dir": str(keys),
            "port": port,
            "container": container,
        }
    finally:
        docker("rm", "-f", container, check=False)


def _await_ready(container: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if "Server is ready" in docker("logs", container, check=False, with_stderr=True):
            return
        time.sleep(0.3)
    raise RuntimeError("nats-server never became ready:\n" + docker("logs", container, check=False, with_stderr=True))


def connect_as(trust_chain: dict[str, str], credentials: str, name: str) -> Attempt:
    path = Path(trust_chain["keys_dir"]) / f"{name}.creds"
    path.write_text(credentials)
    return Attempt(trust_chain, f"/nsc/{name}.creds")


class Attempt:
    """Runs one nats CLI command as a given identity and reports whether it was allowed."""

    def __init__(self, trust_chain: dict[str, str], creds: str) -> None:
        self.trust_chain = trust_chain
        self.creds = creds

    def _run(self, *nats_args: str) -> str:
        return docker(
            "run",
            "--rm",
            "--network",
            f"container:{self.trust_chain['container']}",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{self.trust_chain['keys_dir']}:/nsc",
            "-e",
            "HOME=/nsc",
            BOX,
            "sh",
            "-c",
            f"timeout 3 nats -s nats://localhost:4222 --creds {self.creds} " + " ".join(nats_args) + " 2>&1",
            check=False,
        )

    def subscribing_to(self, subject: str) -> str:
        return self._run("sub", f"'{subject}'", "--count", "0")

    def publishing_to(self, subject: str) -> str:
        return self._run("pub", f"'{subject}'", "hello")


DENIED = "Permissions Violation"


@pytest.fixture(scope="module")
def minter(trust_chain: dict[str, str]) -> CredentialMinter:
    return CredentialMinter(trust_chain["signing_key"], trust_chain["account"])


@pytest.fixture(scope="module")
def dedicated_agent(trust_chain: dict[str, str], minter: CredentialMinter) -> Attempt:
    credentials = minter.issue("agent-byo", profiles.NatsProfiles.agent("byo"), 300)
    return connect_as(trust_chain, credentials.to_creds_file(), "byo")


def test_the_server_accepts_a_jwt_we_signed(dedicated_agent: Attempt) -> None:
    """If this fails, nothing else in the migration matters."""
    output = dedicated_agent.subscribing_to("jobs.agent.byo")

    assert DENIED not in output
    assert "Subscribing on jobs.agent.byo" in output


def test_an_agent_cannot_read_every_tenants_jobs(dedicated_agent: Attempt) -> None:
    assert DENIED in dedicated_agent.subscribing_to("jobs.>")


def test_a_dedicated_agent_cannot_join_the_region_queue(dedicated_agent: Attempt) -> None:
    assert DENIED in dedicated_agent.subscribing_to("jobs.region.eu-west")


def test_an_agent_cannot_forge_another_agents_heartbeat(dedicated_agent: Attempt) -> None:
    assert DENIED in dedicated_agent.publishing_to("agents.someone-else.heartbeat")


def test_an_agent_cannot_snoop_the_shared_inbox(dedicated_agent: Attempt) -> None:
    assert DENIED in dedicated_agent.subscribing_to("_INBOX.>")


def test_a_browser_sees_its_own_job(trust_chain: dict[str, str], minter: CredentialMinter) -> None:
    credentials = minter.issue("ui-job-1", profiles.NatsProfiles.browser("job-1"), 300)
    page = connect_as(trust_chain, credentials.to_creds_file(), "ui")

    assert DENIED not in page.subscribing_to("results.job-1.>")


def test_a_browser_cannot_watch_every_job(trust_chain: dict[str, str], minter: CredentialMinter) -> None:
    """Today's static frontend user can; that is the leak this closes."""
    credentials = minter.issue("ui-job-1", profiles.NatsProfiles.browser("job-1"), 300)
    page = connect_as(trust_chain, credentials.to_creds_file(), "ui2")

    assert DENIED in page.subscribing_to("results.>")
    assert DENIED in page.publishing_to("results.job-1.progress")


@pytest.fixture(scope="module")
def console_page(trust_chain: dict[str, str], minter: CredentialMinter) -> Attempt:
    credentials = minter.issue("console-s1", profiles.NatsProfiles.console("byo", "s1"), 300)
    return connect_as(trust_chain, credentials.to_creds_file(), "console-s1")


def test_a_console_page_drives_its_own_session(console_page: Attempt) -> None:
    assert DENIED not in console_page.publishing_to("console.byo.s1.in")
    assert DENIED not in console_page.publishing_to("console.byo.s1.ctl")
    assert DENIED not in console_page.subscribing_to("console.byo.s1.out")
    assert DENIED not in console_page.subscribing_to("console.byo.s1.evt")


def test_a_console_page_cannot_reach_another_session(console_page: Attempt) -> None:
    """The one that matters: two admins on one server must not see each other's shell."""
    assert DENIED in console_page.subscribing_to("console.byo.s2.out")
    assert DENIED in console_page.publishing_to("console.byo.s2.in")
    assert DENIED in console_page.subscribing_to("console.byo.*.out")


def test_a_console_page_cannot_speak_for_the_agent(console_page: Attempt) -> None:
    assert DENIED in console_page.publishing_to("console.byo.s1.out")
    assert DENIED in console_page.publishing_to("jobs.agent.byo")


def test_an_agent_carries_only_its_own_consoles(dedicated_agent: Attempt) -> None:
    assert DENIED not in dedicated_agent.publishing_to("console.byo.s1.out")
    assert DENIED in dedicated_agent.publishing_to("console.someone-else.s1.out")
    assert DENIED in dedicated_agent.subscribing_to("console.someone-else.s1.in")


async def test_an_agent_can_subscribe_the_way_the_agent_actually_does(
    trust_chain: dict[str, str], minter: CredentialMinter
) -> None:
    """Drive nats-py, not the CLI.

    `js.subscribe()` is three requests behind one call, and which subjects they use
    depends on the server version — the modern consumer-create appends the filter
    subject, so the token count varies with what is being filtered. Checking core
    pub/sub, or driving the Go CLI which sends different shapes, both let an agent
    ship that connected cleanly and then died on its first subscribe.
    """
    agent_id = "js-real"
    keys = Path(trust_chain["keys_dir"])
    (keys / "agent-real.creds").write_text(
        minter.issue(f"agent-{agent_id}", profiles.NatsProfiles.agent(agent_id), 300).to_creds_file()
    )
    (keys / "admin-real.creds").write_text(
        minter.issue("admin", profiles.NatsProfiles.orchestrator(), 300).to_creds_file()
    )
    url = f"nats://localhost:{trust_chain['port']}"

    admin = await nats.connect(url, user_credentials=str(keys / "admin-real.creds"))
    try:
        await admin.jetstream().add_stream(name="JOBS", subjects=["jobs.>"])
    finally:
        await admin.close()

    agent = await nats.connect(
        url,
        user_credentials=str(keys / "agent-real.creds"),
        inbox_prefix=profiles.NatsProfiles.inbox_prefix_for(agent_id),
    )
    try:
        subscription = await agent.jetstream().subscribe(
            f"jobs.agent.{agent_id}",
            durable=f"agent-{agent_id}",
            cb=_ignore,
            config=ConsumerConfig(name=f"agent-{agent_id}", durable_name=f"agent-{agent_id}"),
        )
        assert subscription is not None
    finally:
        await agent.close()


async def test_an_agent_cannot_make_its_queue_over_another_agents_jobs(
    trust_chain: dict[str, str], minter: CredentialMinter
) -> None:
    """Its own consumer's name, someone else's subject: the server refuses the filter that
    is not the one in the subject, and the subject that would carry it is not granted."""
    keys = Path(trust_chain["keys_dir"])
    (keys / "agent-thief.creds").write_text(
        minter.issue("agent-thief", profiles.NatsProfiles.agent("thief"), 300).to_creds_file()
    )
    (keys / "admin-thief.creds").write_text(
        minter.issue("admin", profiles.NatsProfiles.orchestrator(), 300).to_creds_file()
    )
    url = f"nats://localhost:{trust_chain['port']}"
    admin = await nats.connect(url, user_credentials=str(keys / "admin-thief.creds"))
    try:
        await admin.jetstream().add_stream(name="JOBS", subjects=["jobs.>"])
    finally:
        await admin.close()

    agent = await nats.connect(
        url,
        user_credentials=str(keys / "agent-thief.creds"),
        inbox_prefix=profiles.NatsProfiles.inbox_prefix_for("thief"),
    )
    try:
        with pytest.raises(nats.errors.Error):
            await agent.jetstream().add_consumer(
                "JOBS",
                ConsumerConfig(name="agent-thief", durable_name="agent-thief", filter_subject="jobs.agent.victim"),
                timeout=2,
            )
    finally:
        await agent.close()


async def _ignore(msg: object) -> None:  # pragma: no cover
    pass
