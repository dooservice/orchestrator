"""The hash chain over the audit trail.

Each entry's hash is SHA-256 over its canonical JSON (keys sorted, no spaces): its
sequence, the previous entry's hash, its time to the second, who, what, on what, and the
details. The same function hashes an entry when it is written and when the trail is
checked, so the two cannot disagree about what is covered.
"""

from __future__ import annotations

from datetime import datetime
import hashlib

import msgspec

from .constants import GENESIS_HASH, PROBLEM_ENTRY_ALTERED, PROBLEM_LINK_MISMATCH, PROBLEM_MISSING_ENTRY
from .domain import Actor, AuditEntry, AuditScope, AuditValue, ChainCheck, Subject


class AuditLink:
    @staticmethod
    def digest(entry: AuditEntry) -> str:
        covered = {
            "sequence": entry.sequence,
            "prev_hash": entry.prev_hash,
            "created_at": AuditEntry.instant(entry.created_at),
            "actor_kind": entry.actor_kind,
            "actor_id": entry.actor_id,
            "actor_email": entry.actor_email,
            "action": entry.action,
            "org_id": str(entry.org_id) if entry.org_id else None,
            "project_id": str(entry.project_id) if entry.project_id else None,
            "subject_kind": entry.subject_kind,
            "subject_id": entry.subject_id,
            "data": entry.data,
        }
        return hashlib.sha256(msgspec.json.encode(covered, order="sorted")).hexdigest()

    @classmethod
    def after(
        cls,
        previous: AuditEntry | None,
        at: datetime,
        actor: Actor,
        actor_email: str,
        action: str,
        scope: AuditScope,
        subject: Subject,
        data: dict[str, AuditValue],
    ) -> AuditEntry:
        """The entry that comes next in the chain, its hash already set."""
        unsealed = AuditEntry(
            sequence=previous.sequence + 1 if previous else 1,
            created_at=at,
            actor_kind=str(actor.kind),
            actor_id=actor.id,
            actor_email=actor_email,
            action=str(action),
            org_id=scope.org_id,
            project_id=scope.project_id,
            subject_kind=str(subject.kind),
            subject_id=subject.id,
            data=data,
            prev_hash=previous.hash if previous else GENESIS_HASH,
            hash="",
        )
        return msgspec.structs.replace(unsealed, hash=cls.digest(unsealed))


class ChainWalk:
    """Follows the trail in order and stops at the first link that does not hold."""

    def __init__(self) -> None:
        self.entries = 0
        self.head_hash = GENESIS_HASH
        self.hashes: dict[int, str] = {}

    def step(self, entry: AuditEntry) -> ChainCheck | None:
        expected = self.entries + 1
        if entry.sequence != expected:
            return self.broken(expected, PROBLEM_MISSING_ENTRY)
        if entry.prev_hash != self.head_hash:
            return self.broken(entry.sequence, PROBLEM_LINK_MISMATCH)
        if AuditLink.digest(entry) != entry.hash:
            return self.broken(entry.sequence, PROBLEM_ENTRY_ALTERED)
        self.entries, self.head_hash = entry.sequence, entry.hash
        self.hashes[entry.sequence] = entry.hash
        return None

    def broken(self, sequence: int, problem: str) -> ChainCheck:
        return ChainCheck(entries=self.entries, head_hash=self.head_hash, broken_at=sequence, problem=problem)

    def intact(self) -> ChainCheck:
        return ChainCheck(entries=self.entries, head_hash=self.head_hash)
