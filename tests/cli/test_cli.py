from __future__ import annotations

from importlib.metadata import version as distribution_version
from pathlib import Path

from cyclopts import CycloptsError
import pytest

from dooservice_orchestrator.cli import OrchestratorCli
from dooservice_orchestrator.commands.database import DatabaseCommands

CONFIG = """
[session]
secret = "test-secret"

[server]
host = "127.0.0.1"
port = 3000

[nats]
account_signing_key = "SAACB5T6VE6GBSWXN2JZFIHDRJHO4MDZXOLZ4C2URYZGK7GNHQ6DXXCJ7E"
account_public_key = "ACHTTAHOBRQZ5LKUPZMTIG2LPZGJGZBSHGAUFXQJKX7HPODZYTUAYQ7I"
"""


class Invocation:
    """Runs the command line and hands back what it returned instead of exiting."""

    def __init__(self, cli: OrchestratorCli) -> None:
        self.cli = cli

    def run(self, *argv: str) -> None:
        self.cli.app(list(argv), result_action="return_value")

    def refused(self, *argv: str) -> None:
        self.cli.app(list(argv), result_action="return_value", exit_on_error=False, print_error=False)


class RecordedServe:
    """Stands in for `uvicorn.run`: records the bind arguments, starts nothing."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, application, **kwargs) -> None:
        self.calls.append(kwargs)


class RecordedRunner:
    """Stands in for `MigrationRunner`: records which migration path ran."""

    def __init__(self) -> None:
        self.upgraded = False
        self.stamped = False

    async def ensure_schema(self) -> None:
        self.upgraded = True

    async def stamp_baseline(self) -> None:
        self.stamped = True


@pytest.fixture
def cli() -> OrchestratorCli:
    return OrchestratorCli()


@pytest.fixture
def configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG)
    monkeypatch.setenv("DOOSERVICE_CONFIG", str(config_path))
    return config_path


@pytest.fixture
def unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOOSERVICE_CONFIG", str(tmp_path / "missing.toml"))


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> RecordedServe:
    recorder = RecordedServe()
    monkeypatch.setattr("dooservice_orchestrator.cli.uvicorn.run", recorder)
    return recorder


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> RecordedRunner:
    recorded = RecordedRunner()
    monkeypatch.setattr(DatabaseCommands, "migration_runner", lambda self: recorded)
    return recorded


def test_no_arguments_serves_with_config_defaults(
    cli: OrchestratorCli, configured: Path, served: RecordedServe
) -> None:
    """The container runs `CMD ["dooservice-orchestrator"]` with no arguments;
    bare invocation must keep starting the server, not print help."""
    Invocation(cli).run()
    assert served.calls == [{"host": "127.0.0.1", "port": 3000}]


def test_serve_command_matches_bare_invocation(cli: OrchestratorCli, configured: Path, served: RecordedServe) -> None:
    Invocation(cli).run("serve")
    assert served.calls == [{"host": "127.0.0.1", "port": 3000}]


def test_serve_flags_override_the_config_file(cli: OrchestratorCli, configured: Path, served: RecordedServe) -> None:
    Invocation(cli).run("serve", "--host", "0.0.0.0", "--port", "8080")
    assert served.calls == [{"host": "0.0.0.0", "port": 8080}]


def test_migrate_applies_pending_migrations(cli: OrchestratorCli, runner: RecordedRunner) -> None:
    Invocation(cli).run("migrate")
    assert runner.upgraded
    assert not runner.stamped


def test_baseline_stamps_the_initial_migration(cli: OrchestratorCli, runner: RecordedRunner) -> None:
    Invocation(cli).run("baseline")
    assert runner.stamped
    assert not runner.upgraded


def test_help_works_without_a_config_file(
    cli: OrchestratorCli, unconfigured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """Config is loaded per command, so `--help` works on a host that has none."""
    Invocation(cli).run("--help")
    help_text = capsys.readouterr().out
    for command in ("serve", "migrate", "baseline"):
        assert command in help_text


def test_version_reports_the_distribution_version(
    cli: OrchestratorCli, unconfigured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    Invocation(cli).run("--version")
    assert capsys.readouterr().out.strip() == distribution_version("dooservice-orchestrator")


def test_unknown_command_fails_before_loading_config(cli: OrchestratorCli, unconfigured: None) -> None:
    """An unparseable invocation must surface as a CLI error, never as the
    FileNotFoundError of a config load that should not have been attempted."""
    with pytest.raises(CycloptsError):
        Invocation(cli).refused("bogus")


def test_invalid_port_is_rejected(cli: OrchestratorCli, unconfigured: None) -> None:
    with pytest.raises(CycloptsError):
        Invocation(cli).refused("serve", "--port", "not-a-number")
