from __future__ import annotations

from .chain import ChainWalk
from .constants import PROBLEM_BEYOND_HEAD, PROBLEM_HEAD_MISMATCH, SOURCE_DATABASE
from .domain import AnchorProblem, AuditAnchor, AuditVerification, ChainCheck
from .ports import AuditAnchorStore
from .repository import AuditAnchorRepository, AuditRepository


class AuditVerifier:
    """Checks the trail without trusting what the database says about itself.

    The chain is recomputed from the entries and stops at the first link that does not
    hold. Every anchor, the database's and each bucket's copy, must name the hash the chain
    has at its sequence: a rewritten trail fails against the buckets' copies, and one cut
    short leaves anchors past its end.
    """

    def __init__(self, trail: AuditRepository, anchors: AuditAnchorRepository, remote: AuditAnchorStore) -> None:
        self.trail = trail
        self.anchors = anchors
        self.remote = remote

    async def verify(self) -> AuditVerification:
        chain, hashes = await self.recompute()
        checked = 0
        problems: list[AnchorProblem] = []
        for stored in await self.anchors.every():
            checked += 1
            problems += self.problems(SOURCE_DATABASE, [stored.anchor], hashes, chain)
        for destination in self.remote.destinations:
            copies, unreadable = await self.remote.copies_in(destination)
            checked += len(copies) + len(unreadable)
            problems += unreadable
            problems += self.problems(destination.name, copies, hashes, chain)
        return AuditVerification(
            chain=chain,
            anchors_checked=checked,
            problems=sorted(problems, key=lambda problem: (problem.sequence, problem.source)),
        )

    async def recompute(self) -> tuple[ChainCheck, dict[int, str]]:
        walk = ChainWalk()
        async for entry in self.trail.walk():
            broken = walk.step(entry)
            if broken:
                return broken, walk.hashes
        return walk.intact(), walk.hashes

    @staticmethod
    def problems(
        source: str, anchors: list[AuditAnchor], hashes: dict[int, str], chain: ChainCheck
    ) -> list[AnchorProblem]:
        """An anchor past a broken link is not judged: the chain already failed there."""
        found: list[AnchorProblem] = []
        for anchor in anchors:
            if anchor.sequence in hashes:
                if hashes[anchor.sequence] != anchor.head_hash:
                    found.append(AnchorProblem(source, anchor.sequence, PROBLEM_HEAD_MISMATCH))
            elif chain.intact:
                found.append(AnchorProblem(source, anchor.sequence, PROBLEM_BEYOND_HEAD))
        return found
