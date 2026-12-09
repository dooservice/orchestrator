"""Downloading a sealed backup from the panel, as the zip it was.

Handing a browser the key would put every backup of the organization one copied link
away from anybody. So the link carries a token this server sealed (which backup, whose,
until when) and this server fetches, opens and streams the zip.
"""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
import json
import time
import uuid

from dooservice_kernel.ports import Ports
from dooservice_transport.sealed_backup import BackupOpener
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
import httpx

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.storage.service import BackupStorage

from ..constants import FETCH_TIMEOUT_SECONDS, LINK_SECONDS
from ..domain import StoredDownload
from ..errors import StorageNotConfiguredError


class UnsealedDownloads:
    def __init__(self, cipher: TokenCipher, public_url: str) -> None:
        self.cipher = cipher
        self.public_url = public_url.rstrip("/")

    def link(self, org_id: uuid.UUID, backup_id: str) -> str:
        claim = {"org": str(org_id), "backup": backup_id, "until": time.time() + LINK_SECONDS}
        token = self.cipher.encrypt(json.dumps(claim))
        return f"{self.public_url}/api/v2/backup-downloads/{token}"

    def opened(self, token: str) -> tuple[uuid.UUID, str]:
        """Only a token this server sealed: the cipher passes unsealed text through, which would
        let anybody forge a claim to another organization's backup.
        """
        if not token.startswith(self.cipher.PREFIX):
            raise StorageNotConfiguredError()
        try:
            claim = json.loads(self.cipher.decrypt(token))
        except Exception as error:
            raise StorageNotConfiguredError() from error
        if claim["until"] < time.time():
            raise StorageNotConfiguredError()
        return uuid.UUID(claim["org"]), claim["backup"]

    @staticmethod
    async def unsealed(found: StoredDownload) -> AsyncIterator[bytes]:
        opener = BackupOpener(base64.b64decode(found.seal_key))
        async with (
            httpx.AsyncClient(timeout=FETCH_TIMEOUT_SECONDS) as client,
            client.stream("GET", found.url) as reply,
        ):
            reply.raise_for_status()
            async for chunk in reply.aiter_bytes():
                if opened := opener.feed(chunk):
                    yield opened
        yield opener.finish()


class UnsealedDownloadsController:
    def __init__(self) -> None:
        self.router = APIRouter(tags=["storage"])
        self.router.add_api_route("/backup-downloads/{token}", self.download, methods=["GET"])

    async def download(self, token: str, request: Request) -> StreamingResponse:
        downloads: UnsealedDownloads = Ports.of(request.app).get(UnsealedDownloads)
        org_id, backup_id = downloads.opened(token)
        found = await Ports.of(request.app).get(BackupStorage).download(org_id, backup_id)
        filename = found.object_key.rsplit("/", 1)[-1]
        return StreamingResponse(
            downloads.unsealed(found),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
