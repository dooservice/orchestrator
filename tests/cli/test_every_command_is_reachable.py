"""A command that is written but never registered does not exist.

`platform-domain` shipped that way: the method was there, the release notes said to
run it, and the binary answered "unknown command". Registration is a second, separate
line in `__init__`, and nothing connected the two — the same shape as a service method
with no caller, which is how the capture hostname went unpublished for a release.

So the list is derived rather than repeated: every public method that takes a command
shape has to appear in the app, and adding one without wiring it fails here.
"""

from __future__ import annotations

import inspect

from dooservice_orchestrator.cli import OrchestratorCli

HELPERS = {"migration_runner", "prune_backups", "sweep_uploads", "clear_orphans", "clear_leftovers"}


def public_methods() -> set[str]:
    cli = OrchestratorCli()
    return {
        name
        for name, member in inspect.getmembers(cli, inspect.ismethod)
        if not name.startswith("_") and name not in HELPERS
    }


def registered_commands() -> set[str]:
    """What the binary actually answers to, with cyclopts' dashes undone."""
    return {name.replace("-", "_") for name in OrchestratorCli().app if not name.startswith("-")}


def test_every_command_is_registered() -> None:
    missing = public_methods() - registered_commands()
    assert missing == set(), f"written but unreachable from the binary: {sorted(missing)}"


def test_platform_domain_is_reachable() -> None:
    """Named on its own because this is the one that shipped broken."""
    assert "platform-domain" in list(OrchestratorCli().app)
