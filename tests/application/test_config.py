from __future__ import annotations

from pathlib import Path

from dooservice_kernel.config import UnknownSectionsError
import msgspec
import pytest

from dooservice_orchestrator.application import OrchestratorSettings
from dooservice_orchestrator.modules.github.config import GitHubConfig
from dooservice_orchestrator.modules.identity.config import AuthConfig
from dooservice_orchestrator.modules.notifications.config import EmailConfig


def write_config(path: Path, content: str) -> Path:
    file_path = path / "config.toml"
    file_path.write_text(content)
    return file_path


async def test_loads_minimal_config_with_defaults(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, '[session]\nsecret = "s3cret"\n')
    config = OrchestratorSettings.from_toml(config_path)
    assert config.session.secret == "s3cret"
    assert config.server.port == 3000
    assert config.database.url == "sqlite:///data/app.db"
    assert config.session.ttl_seconds == 86400 * 30
    assert config.section(EmailConfig).configured is False
    assert config.section(GitHubConfig).configured is False


async def test_rejects_unknown_keys(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, '[session]\nsecret = "x"\ntypo_key = true\n')
    with pytest.raises(msgspec.ValidationError):
        OrchestratorSettings.from_toml(config_path)


async def test_requires_session_secret(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, "[server]\nport = 3000\n")
    with pytest.raises(msgspec.ValidationError):
        OrchestratorSettings.from_toml(config_path)


async def test_full_sections_decode(tmp_path: Path) -> None:
    config_path = write_config(
        tmp_path,
        """
[session]
secret = "s"
[auth.google]
client_id = "gid"
client_secret = "gsecret"
[github]
client_id = "rid"
client_secret = "rsecret"
webhook_secret = "whsecret"
[email]
host = "smtp.example.com"
from_address = "no-reply@example.com"
""",
    )
    config = OrchestratorSettings.from_toml(config_path)
    google = config.section(AuthConfig).google
    assert google is not None
    assert google.client_id == "gid"
    assert config.section(AuthConfig).github is None
    assert config.section(GitHubConfig).configured is True
    assert config.section(EmailConfig).configured is True


async def test_a_section_no_module_reads_is_refused(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, '[session]\nsecret = "x"\n[storag]\nbucket = "x"\n')
    with pytest.raises(UnknownSectionsError, match="storag"):
        OrchestratorSettings.from_toml(config_path)


async def test_every_section_is_declared_by_one_module_under_its_own_name() -> None:
    names = [kind.section for kind in OrchestratorSettings.sections()]
    assert len(names) == len(set(names))
    assert {"nats", "platform_storage"} <= set(names)
