"""docs/MODULES.md and the generated part of docs/ARCHITECTURE.md say what the code does."""

from __future__ import annotations

from tools.architecture.docs import ArchitectureDocs


def test_the_architecture_documents_match_the_code() -> None:
    stale = ArchitectureDocs().stale()
    assert stale == [], f"{stale} out of date: run `uv run python -m tools.architecture`"
