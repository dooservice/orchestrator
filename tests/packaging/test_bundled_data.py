"""The binary carries every file the code reads besides Python: a folder left out of the
PyInstaller spec only shows when the released orchestrator fails to start."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src"
SPEC = ROOT / "dooservice-orchestrator.spec"
NOT_DATA = {".py", ".pyc", ".coverage"}


class BundledFolders:
    """The folders the spec's `datas` copy into the binary, read from the spec itself."""

    @classmethod
    def listed(cls) -> set[Path]:
        tree = ast.parse(SPEC.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "datas" and isinstance(node.value, ast.List):
                return {folder for pair in node.value.elts if (folder := cls.source_of(pair)) is not None}
        return set()

    @staticmethod
    def source_of(node: ast.expr) -> Path | None:
        if isinstance(node, ast.Tuple) and isinstance(first := node.elts[0], ast.Constant):
            return ROOT / str(first.value)
        return None


class DataFiles:
    """The files under `src` that are neither code nor a leftover of a test run."""

    @staticmethod
    def found() -> list[Path]:
        return [
            path
            for path in SOURCE.rglob("*")
            if path.is_file()
            and path.suffix not in NOT_DATA
            and path.name not in NOT_DATA
            and "__pycache__" not in path.parts
        ]


def test_every_data_file_travels_in_the_binary() -> None:
    folders = BundledFolders.listed()
    missing = [path for path in DataFiles.found() if not any(folder in path.parents for folder in folders)]
    assert folders, "the spec lists no data folders"
    assert not missing, f"add these to `datas` in {SPEC.name}: {[str(path.relative_to(ROOT)) for path in missing]}"
