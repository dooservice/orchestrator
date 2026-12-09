"""Signing the URLs that agents upload and download backups with.

The agent holds the bytes and no credentials; this holds the credentials and no bytes.
"""

from __future__ import annotations

import logging
import math
from typing import ClassVar

from dooservice_s3 import S3Error, StorageClient

from .constants import DOWNLOAD_EXPIRY_SECONDS, PART_SIZE, UPLOAD_EXPIRY_SECONDS
from .domain import Destination
from .errors import StorageUnreachableError

log = logging.getLogger(__name__)


class PresignService:
    """One client per destination, built once and kept.

    boto3's constructor loads the service model on the event loop, too slow to repeat per signature.
    """

    clients: ClassVar[dict[tuple[str, str, str, str, str], StorageClient]] = {}

    @classmethod
    def client_for(cls, destination: Destination) -> StorageClient:
        key = (
            destination.endpoint,
            destination.access_key,
            destination.secret_key,
            destination.bucket,
            destination.region,
        )
        client = cls.clients.get(key)
        if client is None:
            client = cls.clients[key] = StorageClient(
                endpoint=destination.endpoint,
                access_key=destination.access_key,
                secret_key=destination.secret_key,
                bucket=destination.bucket,
                region=destination.region,
            )
        return client

    @staticmethod
    def part_count(file_size: int) -> int:
        return max(1, math.ceil(file_size / PART_SIZE))

    async def sign_upload(self, destination: Destination, object_key: str, file_size: int) -> dict:
        """Every part URL is signed up front with a generous expiry, so a long upload never
        fails partway as early signatures age out.
        """
        client = self.client_for(destination)
        upload_id = await client.create_multipart_upload(object_key)
        urls = [
            await client.presign_upload_part(object_key, upload_id, number, UPLOAD_EXPIRY_SECONDS)
            for number in range(1, self.part_count(file_size) + 1)
        ]
        return {
            "destination": destination.name,
            "object_key": object_key,
            "upload_id": upload_id,
            "part_urls": urls,
            "part_size": PART_SIZE,
        }

    async def complete_upload(
        self, destination: Destination, object_key: str, upload_id: str, parts: list[dict]
    ) -> None:
        await self.client_for(destination).complete_multipart_upload(object_key, upload_id, parts)

    async def abort_upload(self, destination: Destination, object_key: str, upload_id: str) -> None:
        await self.client_for(destination).abort_multipart_upload(object_key, upload_id)

    async def sign_download(
        self, destination: Destination, object_key: str, expires_in: int = DOWNLOAD_EXPIRY_SECONDS
    ) -> str:
        return await self.client_for(destination).presign_download(object_key, expires_in)

    async def remove(self, destination: Destination, object_key: str) -> bool:
        """True once the object is gone. Never raises: the caller decides what a failed delete means."""
        try:
            await self.client_for(destination).delete(object_key)
        except S3Error:
            log.exception("could not delete %s from %s", object_key, destination.name)
            return False
        return True

    async def holds(self, destination: Destination, object_key: str, size_bytes: int) -> int:
        """What the bucket says the object weighs, or -1 when it cannot say."""
        try:
            return await self.client_for(destination).size(object_key)
        except S3Error:
            log.exception("could not read the size of %s in %s", object_key, destination.name)
            return -1

    async def check(self, destination: Destination) -> None:
        """Called when a customer saves a bucket, so a failure shows under the field they filled."""
        try:
            await self.client_for(destination).exists("dooservice-connectivity-check")
        except S3Error as error:
            raise StorageUnreachableError(str(error)) from error
