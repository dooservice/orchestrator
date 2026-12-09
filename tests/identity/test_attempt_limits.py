"""Attempts at what is limited are rows: every replica counts the ones the others admitted."""

from __future__ import annotations

from dooservice_kernel.throttle import TooManyAttemptsError
import pytest

from dooservice_orchestrator.modules.identity.models import AttemptModel
from dooservice_orchestrator.modules.identity.repository import AttemptRepository


async def test_attempts_admitted_by_one_replica_count_on_another(client) -> None:
    await AttemptRepository().admit("send:address:203.0.113.9", 2, 900)
    await AttemptRepository().admit("send:address:203.0.113.9", 2, 900)

    with pytest.raises(TooManyAttemptsError):
        await AttemptRepository().admit("send:address:203.0.113.9", 2, 900)
    await AttemptRepository().admit("send:address:203.0.113.10", 2, 900)


async def test_the_key_is_kept_only_as_its_hash_and_pruned_when_it_stops_counting(client) -> None:
    await AttemptRepository().admit("send:account:ana@example.com", 5, 0)

    assert [row.key_hash for row in await AttemptModel.all()] == [
        AttemptRepository.hashed("send:account:ana@example.com")
    ]
    assert await AttemptRepository().prune() == 1
