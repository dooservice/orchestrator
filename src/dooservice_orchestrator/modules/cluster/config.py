from __future__ import annotations

import socket
from typing import ClassVar

import msgspec

from .constants import BUCKET_NAME_EXTRA_CHARACTERS, LEADER_BUCKET, LEASE_SECONDS
from .errors import InvalidBucketNameError


class ClusterConfig(msgspec.Struct, forbid_unknown_fields=True):
    """Off, the orchestrator is the only replica and leads alone, as it always did, and needs
    nothing of NATS KV. On, the replicas elect a leader for the periodic work through a lease
    in `leader_bucket`; the orchestrator's NATS identity must be allowed to write it, which
    `dooservice-orchestrator nats-self` grants. `replica` names this one in the lease and in
    the logs; empty, it is the host name, which differs per container."""

    section: ClassVar[str] = "cluster"

    enabled: bool = False
    replica: str = ""
    leader_bucket: str = LEADER_BUCKET
    lease_seconds: int = LEASE_SECONDS

    def __post_init__(self) -> None:
        if not self.leader_bucket or not all(map(self.bucket_character, self.leader_bucket)):
            raise InvalidBucketNameError(self.leader_bucket)

    @staticmethod
    def bucket_character(character: str) -> bool:
        return (character.isascii() and character.isalnum()) or character in BUCKET_NAME_EXTRA_CHARACTERS

    def replica_name(self) -> str:
        return self.replica or socket.gethostname()

    def buckets(self) -> list[str]:
        """The KV buckets the orchestrator writes while the cluster is on."""
        return [self.leader_bucket] if self.enabled else []
