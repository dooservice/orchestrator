"""The orchestrator may only dispatch subjects the agent implements.

`dooservice_protocol.JobKind` used to lag the agent SDK's job registry by five
subjects, which a local `ExtraJobKind` carried. Core 1.12.0 folded them in, so the
gap is gone and `JobKind` is now the single catalog. These tests keep it that way:
a bare literal cannot creep into a router unnoticed, and a subject that only one
side knows about shows up here rather than as a job that silently never runs.
"""

from __future__ import annotations

from pathlib import Path
import re

from dooservice_protocol.jobs import JobKind

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src" / "dooservice_orchestrator"
KNOWN_SUBJECTS = {kind.value for kind in JobKind}

LITERAL_SUBJECT = re.compile(r"""(?:request_agent|dispatch)\(\s*[^)]*?["']([a-z_]+\.[a-z_.]+)["']""", re.S)


def test_no_router_dispatches_a_bare_subject_literal() -> None:
    """Subjects must come from JobKind, never an inline string."""
    offenders: list[str] = []
    for path in SOURCE_ROOT.rglob("*.py"):
        for subject in LITERAL_SUBJECT.findall(path.read_text()):
            offenders.append(f"{path.relative_to(SOURCE_ROOT)}: {subject!r}")
    assert offenders == []


def test_there_is_no_second_catalog() -> None:
    """`ExtraJobKind` existed only while JobKind lagged. Reintroducing one hides drift."""
    sources = "\n".join(path.read_text() for path in SOURCE_ROOT.rglob("*.py"))
    assert "ExtraJobKind" not in sources


def test_the_subjects_the_orchestrator_dispatches_are_all_declared() -> None:
    """Every `JobKind.X` referenced in the source resolves to a real subject."""
    sources = "\n".join(path.read_text() for path in SOURCE_ROOT.rglob("*.py"))
    referenced = set(re.findall(r"JobKind\.([A-Z_]+)", sources))
    assert referenced <= {kind.name for kind in JobKind}


def test_the_subjects_this_migration_added_are_present() -> None:
    """The five that used to live in ExtraJobKind, plus credential delivery."""
    assert {
        "env.logs",
        "git.pull",
        "domain.set",
        "domain.remove",
        "domain.verify",
        "nats_credentials.set",
        "proxy.configure",
    } <= KNOWN_SUBJECTS
