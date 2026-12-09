"""What a backup's file name says about it.

The agent names files `{when}-{source}-{kind}` with `.zip` or `.tar`, e.g.
`20261010T030000Z-scheduled-full.zip`. Without asking the server, that is all this side
knows of a backup.
"""

from __future__ import annotations

from dooservice_protocol import ARCHIVE_SUFFIX, ODOO_ZIP_SUFFIX


class BackupName:
    def __init__(self, key: str) -> None:
        name = key.rsplit("/", 1)[-1]
        self.stem = name.removesuffix(ODOO_ZIP_SUFFIX).removesuffix(ARCHIVE_SUFFIX)
        self.ending = name.removeprefix(self.stem)
        self.parts = self.stem.split("-")

    @property
    def source(self) -> str:
        return self.parts[1] if len(self.parts) == 3 else ""

    @property
    def kind(self) -> str:
        return self.parts[2] if len(self.parts) == 3 else ""

    @property
    def family(self) -> str:
        """The kind with its ending: a dump with a file list is never weighed against a zip."""
        return f"{self.kind}{self.ending}"

    @property
    def nightly(self) -> bool:
        return self.source == "scheduled"
