from __future__ import annotations


class LeaseTakenError(Exception):
    """The lease is held by another replica, or changed since this one last wrote it."""


class LeaseUnreachableError(RuntimeError):
    def __init__(self, holder: str) -> None:
        super().__init__(
            f"{holder} cannot write the leader lease in NATS KV: run `dooservice-orchestrator nats-self` with"
            " [cluster] enabled, write its output over data/nats/orchestrator.creds and restart"
        )


class InvalidBucketNameError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"[cluster] {name!r} is not a NATS KV bucket name: letters, digits, '-' and '_' only")
