from __future__ import annotations

import sys

from .docs import ArchitectureDocs


class ArchitectureCommand:
    """`uv run python -m tools.architecture` rewrites the documents; with `--check` it only
    says which ones are out of date, and fails."""

    @staticmethod
    def main(arguments: list[str]) -> int:
        docs = ArchitectureDocs()
        if "--check" not in arguments:
            docs.write()
            return 0
        stale = docs.stale()
        for path in stale:
            print(f"{path} is out of date: run `uv run python -m tools.architecture`")
        return 1 if stale else 0


raise SystemExit(ArchitectureCommand.main(sys.argv[1:]))
