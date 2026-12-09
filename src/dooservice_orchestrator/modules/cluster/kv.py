from __future__ import annotations

from nats.js.errors import BucketNotFoundError, KeyWrongLastSequenceError

from dooservice_orchestrator.modules.bus.ports import Bucket, JobTransport

from .constants import LEADER_KEY
from .errors import LeaseTakenError


class NatsLeaseStore:
    """The lease is one key of a KV bucket whose entries expire after the lease: a leader that
    stops renewing loses it without anyone deleting it. Taking it is a create, which fails
    while the key exists; renewing is an update naming the last revision, which fails once
    anybody else wrote it."""

    def __init__(self, transport: JobTransport, bucket: str, lease_seconds: int) -> None:
        self.transport = transport
        self.bucket_name = bucket
        self.lease_seconds = lease_seconds
        self.found: Bucket | None = None

    async def bucket(self) -> Bucket:
        if self.found is None:
            stream = self.transport.jetstream()
            try:
                self.found = await stream.key_value(self.bucket_name)
            except BucketNotFoundError:
                self.found = await stream.create_key_value(
                    bucket=self.bucket_name, ttl=float(self.lease_seconds), history=1
                )
        return self.found

    async def prepare(self) -> None:
        await self.bucket()

    async def take(self, holder: str) -> int:
        try:
            return await (await self.bucket()).create(LEADER_KEY, holder.encode())
        except KeyWrongLastSequenceError as held:
            raise LeaseTakenError() from held

    async def renew(self, holder: str, revision: int) -> int:
        try:
            return await (await self.bucket()).update(LEADER_KEY, holder.encode(), last=revision)
        except KeyWrongLastSequenceError as lost:
            raise LeaseTakenError() from lost

    async def release(self, revision: int) -> None:
        """Only the lease this replica still holds: a stale revision deletes nothing."""
        try:
            await (await self.bucket()).delete(LEADER_KEY, last=revision)
        except KeyWrongLastSequenceError:
            return
