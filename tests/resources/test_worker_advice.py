"""How many workers production needs, read from its hours: up when slow and busy or short of
memory, down when the busiest hour would fit half of the tier below, and nothing on little data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_orchestrator.modules.resources.advice import AdviceReason, WorkerAdvisor
from dooservice_orchestrator.modules.resources.models import UsageHourlyModel

GB = 1024**3


def hours(days: int, **load: float) -> list[UsageHourlyModel]:
    start = datetime.now(UTC) - timedelta(days=days)
    values = {"samples": 60, "requests": 10, "p95_ms": 200, "cpu_sum": 60 * 5.0, "memory_peak_bytes": GB // 4}
    values["memory_limit_bytes"] = 4 * GB
    values.update(load)
    return [UsageHourlyModel(hour=start + timedelta(hours=index), **values) for index in range(days * 24)]


def test_little_data_says_nothing() -> None:
    assert WorkerAdvisor().judged(2, hours(3)).reason is AdviceReason.LITTLE_DATA


def test_slow_and_busy_hours_on_several_days_go_a_tier_up() -> None:
    advice = WorkerAdvisor().judged(2, hours(10, requests=300, p95_ms=2400, cpu_sum=60 * 160.0))

    assert (advice.suggested, advice.reason) == (4, AdviceReason.SLOW_AND_BUSY)


def test_a_kill_for_memory_goes_a_tier_up() -> None:
    advice = WorkerAdvisor().judged(2, [*hours(8)[:-1], *hours(1, out_of_memory=1)[-1:]])

    assert (advice.suggested, advice.reason) == (4, AdviceReason.MEMORY)


def test_an_idle_instance_goes_a_tier_down() -> None:
    advice = WorkerAdvisor().judged(4, hours(10))

    assert (advice.suggested, advice.reason, advice.figures) == (2, AdviceReason.IDLE, {"cpu": 5})


def test_an_instance_that_works_stays() -> None:
    assert WorkerAdvisor().judged(2, hours(10, cpu_sum=60 * 80.0)).reason is AdviceReason.FINE
