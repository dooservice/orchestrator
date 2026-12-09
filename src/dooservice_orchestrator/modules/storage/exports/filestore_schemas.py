from __future__ import annotations

from typing import Annotated

from dooservice_kernel.http import Schema
from dooservice_kernel.validated import ByteCount, Identifier, TextLine
from pydantic import AfterValidator, Field

from dooservice_orchestrator.modules.nats_identity.api import AgentCredential
from dooservice_protocol import FILES_PER_REQUEST

from ..constants import DIGEST_LENGTH
from ..filestore_keys import FilestoreKeys

FileDigest = Annotated[
    str, Field(min_length=DIGEST_LENGTH, max_length=DIGEST_LENGTH), AfterValidator(FilestoreKeys.digest)
]


class AgentFilestoreRequest(Schema):
    """`filename` names the backup being made, so the answer can say whether the vault wants its zip.

    `destination` is where to read or delete.
    """

    credential: AgentCredential
    environment_id: Identifier
    project_name: TextLine
    environment_name: TextLine
    digests: list[FileDigest] = Field(default_factory=list, max_length=FILES_PER_REQUEST)
    filename: TextLine = ""
    destination: TextLine = ""


class AgentFilestoreUploadsResponse(Schema):
    """`incremental` false: backups here are zips (no destination, or one that seals)."""

    incremental: bool
    destinations: list[dict]
    vault_due: bool = False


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
