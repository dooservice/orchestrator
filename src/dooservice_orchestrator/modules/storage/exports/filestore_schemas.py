from __future__ import annotations

from typing import Annotated

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import ByteCount, Identifier, TextLine
from pydantic import AfterValidator, Field

from dooservice_orchestrator.modules.nats_identity.api import AgentCredential
from dooservice_protocol import FILES_PER_REQUEST

from ..constants import DIGEST_LENGTH
from ..filestore_keys import FilestoreKeys
from ..vault.generations import VaultGenerations

FileDigest = Annotated[
    str, Field(min_length=DIGEST_LENGTH, max_length=DIGEST_LENGTH), AfterValidator(FilestoreKeys.digest)
]


Generation = Annotated[str, Field(max_length=8), AfterValidator(VaultGenerations.valid)]


class AgentFilestoreRequest(Schema):
    """`filename` names the backup being made, so the answer can say what the vault wants of it.

    `destination` is where to read or delete, and in a vault that keeps files, `generation`
    the folder; with both, uploads are signed only there.
    """

    credential: AgentCredential
    environment_id: Identifier
    project_name: TextLine
    environment_name: TextLine
    digests: list[FileDigest] = Field(default_factory=list, max_length=FILES_PER_REQUEST)
    filename: TextLine = ""
    destination: TextLine = ""
    generation: Generation = ""


class VaultFilesPlace(Schema):
    destination: str
    generation: str


class AgentFilestoreUploadsResponse(Schema):
    """`incremental` false: backups here are zips (no destination, or one that seals).

    `vault_files` is where the vault wants this backup's files, when it wants the backup with
    them rather than a zip.
    """

    incremental: bool
    destinations: list[dict]
    vault_due: bool = False
    vault_files: VaultFilesPlace | None = None


class AgentFilestoreLinksResponse(Schema):
    urls: list[str]


class AgentFilestoreListingResponse(Schema):
    files: dict[str, int]


class AgentFilestoreRemovedResponse(Schema):
    removed: list[str]


class AgentExportRequest(Schema):
    credential: AgentCredential
    backup_id: Identifier
    environment_id: Identifier
    project_name: TextLine
    environment_name: TextLine
    file_size: ByteCount
