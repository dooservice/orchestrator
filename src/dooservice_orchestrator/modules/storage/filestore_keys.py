"""Filestore object keys of an environment.

One object per file, named after its content, in a folder under the environment's
prefix, so a file is uploaded only once. In a vault, in the folder of its generation.
"""

from __future__ import annotations

import uuid

from dooservice_orchestrator.modules.audit.constants import ANCHOR_PREFIX
from dooservice_protocol import ARCHIVE_SUFFIX, EXPORT_SUFFIX, FILESTORE_FOLDER

from .constants import DIGEST_LENGTH, HEX_DIGITS
from .vault.generations import VaultFolders


class FilestoreKeys:
    def __init__(self, org_id: uuid.UUID, project_name: str, environment_name: str, generation: str = "") -> None:
        self.prefix = (
            VaultFolders.files_prefix(org_id, project_name, environment_name, generation)
            if generation
            else f"{org_id}/{project_name}/{environment_name}/{FILESTORE_FOLDER}/"
        )

    def key(self, digest: str) -> str:
        return f"{self.prefix}{digest[:2]}/{digest}"

    def keys(self, digests: list[str]) -> list[str]:
        return [self.key(digest) for digest in digests]

    def holds(self, object_key: str) -> bool:
        name = self.digest_of(object_key)
        return self.is_digest(name) and object_key == self.key(name)

    @staticmethod
    def digest_of(object_key: str) -> str:
        return object_key.rsplit("/", 1)[-1]

    @staticmethod
    def is_digest(value: str) -> bool:
        return len(value) == DIGEST_LENGTH and set(value) <= HEX_DIGITS

    @classmethod
    def digest(cls, value: str) -> str:
        if not cls.is_digest(value):
            raise ValueError("not the name of a filestore file")
        return value

    @staticmethod
    def export_of(object_key: str) -> str:
        return f"{object_key.removesuffix(ARCHIVE_SUFFIX)}{EXPORT_SUFFIX}"

    @staticmethod
    def kept_apart(object_key: str) -> bool:
        """Objects that are not a backup's copy and are never on file as one: filestore
        files, exports, and the audit trail's anchors."""
        return (
            f"/{FILESTORE_FOLDER}/" in object_key
            or object_key.endswith(EXPORT_SUFFIX)
            or object_key.startswith(ANCHOR_PREFIX)
        )
