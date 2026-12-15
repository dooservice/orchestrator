"""Copies of the hourly anchors in the platform's buckets, off this server.

One small object per anchor, `audit-anchors/<sequence>.json`, in every configured
destination. A vault bucket locks it for its locked days; the others keep it, since no
retention or orphan sweep looks under that prefix. Someone who rewrites the database
cannot rewrite these.
"""

from __future__ import annotations

import asyncio
import logging

import msgspec

from dooservice_orchestrator.modules.audit.constants import (
    ANCHOR_KEY_DIGITS,
    ANCHOR_PREFIX,
    ANCHOR_SUFFIX,
    PROBLEM_UNREADABLE,
)
from dooservice_orchestrator.modules.audit.domain import AnchorProblem, AuditAnchor

from ..config import PlatformStorageConfig
from ..destinations import StorageDestinations
from ..domain import Destination
from ..presign import PresignService
from ..repository import OrgStorageRepository

log = logging.getLogger(__name__)


class RemoteAnchors:
    """The audit module's `AuditAnchorStore`: storage owns the buckets the copies go to."""

    def __init__(self, destinations: list[Destination]) -> None:
        self.destinations = destinations

    @classmethod
    def of(cls, config: PlatformStorageConfig) -> RemoteAnchors:
        configured = StorageDestinations(config, OrgStorageRepository()).configured()
        return cls([destination for destination in configured if destination.writing])

    @property
    def enabled(self) -> bool:
        return bool(self.destinations)

    @staticmethod
    def key(sequence: int) -> str:
        return f"{ANCHOR_PREFIX}{sequence:0{ANCHOR_KEY_DIGITS}d}{ANCHOR_SUFFIX}"

    @staticmethod
    def sequence_of(key: str) -> int:
        number = key.removeprefix(ANCHOR_PREFIX).removesuffix(ANCHOR_SUFFIX)
        return int(number) if number.isdigit() else 0

    async def put(self, anchor: AuditAnchor) -> list[str]:
        """The destinations that took a copy; one that fails is logged and left out."""
        body = msgspec.json.encode(anchor)
        kept: list[str] = []
        for destination in self.destinations:
            client = PresignService.client_for(destination)
            try:
                await asyncio.to_thread(
                    client.client.put_object, Bucket=client.bucket, Key=self.key(anchor.sequence), Body=body
                )
            except Exception:
                log.exception("could not copy audit anchor %d to %s", anchor.sequence, destination.name)
                continue
            kept.append(destination.name)
        return kept

    async def copies_in(self, destination: Destination) -> tuple[list[AuditAnchor], list[AnchorProblem]]:
        client = PresignService.client_for(destination)
        anchors: list[AuditAnchor] = []
        problems: list[AnchorProblem] = []
        for listed in await client.objects(prefix=ANCHOR_PREFIX):
            try:
                response = await asyncio.to_thread(client.client.get_object, Bucket=client.bucket, Key=listed.key)
                body = await asyncio.to_thread(response["Body"].read)
                anchors.append(msgspec.json.decode(body, type=AuditAnchor))
            except Exception:
                log.exception("could not read audit anchor %s in %s", listed.key, destination.name)
                problems.append(AnchorProblem(destination.name, self.sequence_of(listed.key), PROBLEM_UNREADABLE))
        return anchors, problems
