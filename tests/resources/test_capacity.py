"""A server promises its environments what they need at work, not their ceilings.

Two bounds: the guarantees of what runs must fit in the machine less the system and
PostgreSQL, and the memory really free must cover the newcomer. Both come from the
heartbeat and from the constants the agent sizes containers with, since a screen promising
room the machine then refuses is worse than no screen.
"""

from __future__ import annotations

from datetime import timedelta
import uuid

import pytest

from dooservice_orchestrator.modules.resources.capacity import AgentCapacity, Capacity, OdooMemory, Reservations
from dooservice_orchestrator.modules.resources.errors import InsufficientCapacityError, InsufficientFreeMemoryError
from dooservice_orchestrator.testing.factories import Factory


def server(total: float, used: float, guaranteed: float = 0) -> Capacity:
    return Capacity(
        agent_name="geo-1",
        memory_total_gb=total,
        memory_used_gb=used,
        memory_guaranteed_gb=guaranteed,
        disk_total_gb=200,
        disk_used_gb=10,
    )


def test_the_ceiling_is_what_docker_enforces() -> None:
    """Every worker and the cron at the 640 MB Odoo recycles them at, one of them up to
    1280 MB, and 512 MB for the master and the websocket process. Zero workers is a
    threaded Odoo of 1280 MB."""
    assert OdooMemory.ceiling_gb(0) == 1.25
    assert OdooMemory.ceiling_gb(1) == 2.375
    assert OdooMemory.ceiling_gb(2) == 3.0
    assert OdooMemory.ceiling_gb(4) == 4.25
    assert OdooMemory.ceiling_gb(8) == 6.75


def test_the_guarantee_is_what_an_instance_needs_at_work() -> None:
    """The master and the websocket process whole, each worker and the cron at half the size
    they are recycled at. Two workers measure 0.3 to 1.1 GB at work."""
    assert OdooMemory.guaranteed_gb(0) == 0.625
    assert OdooMemory.guaranteed_gb(1) == 1.125
    assert OdooMemory.guaranteed_gb(2) == 1.4375
    assert OdooMemory.guaranteed_gb(4) == 2.0625
    assert OdooMemory.guaranteed_gb(8) == 3.3125


def test_the_system_and_postgresql_are_kept_out_of_what_is_promised() -> None:
    """5 % for the system, at least 1 GB; a quarter for PostgreSQL, at most 16 GB."""
    assert server(total=62.7, used=0).memory_allocatable_gb == pytest.approx(62.7 - 3.135 - 15.675)
    assert server(total=100, used=0).memory_allocatable_gb == 79
    assert server(total=16, used=0).memory_allocatable_gb == 11


def test_a_server_full_of_ceilings_still_takes_a_production() -> None:
    """The case that was refused: twelve productions of two workers and six developments
    on 62.7 GB, using 16.8 GB, promised every gigabyte of their ceilings."""
    guaranteed = 12 * OdooMemory.guaranteed_gb(2) + 6 * OdooMemory.guaranteed_gb(0)
    machine = server(total=62.7, used=16.8, guaranteed=guaranteed)

    assert machine.fits(2)
    assert machine.room_gb == pytest.approx(43.89 - 21.0)


def test_a_development_environment_fits_next_to_production_on_a_4_gb_server() -> None:
    small = server(total=3.73, used=1.18, guaranteed=OdooMemory.guaranteed_gb(1))

    assert small.fits(0)
    assert not small.fits(1)


def test_room_is_the_smaller_of_free_and_unpromised() -> None:
    """Promises miss a host busy with something other than Odoo; measurement misses what
    instances will need. Either alone promises room that is not there."""
    busy_host = server(total=16, used=14, guaranteed=4)
    promised = server(total=16, used=2, guaranteed=10)

    assert busy_host.room_gb == 2, "measured free is the binding one here"
    assert promised.room_gb == 1, "what has not been promised is the binding one here"


def test_an_oversubscribed_machine_is_said_to_be_one() -> None:
    machine = server(total=4, used=3.5, guaranteed=3)

    assert machine.oversubscribed
    assert machine.memory_unpromised_gb == 0
    assert not machine.fits(1)


def test_a_bigger_instance_only_asks_for_the_difference() -> None:
    machine = server(total=16, used=15, guaranteed=3)

    assert machine.needed_for(4, replacing=2) == 0.625
    assert machine.fits(4, replacing=2)
    assert not machine.fits(8, replacing=2)


def test_an_instance_that_does_not_exist_yet_gives_nothing_back() -> None:
    """`replacing=None` is nothing running; `replacing=0` is a threaded Odoo running."""
    assert Capacity.needed_for(1, replacing=None) == 1.125
    assert Capacity.needed_for(1, replacing=0) == 0.5


def test_a_server_that_never_reported_is_not_treated_as_full() -> None:
    unknown = Capacity(
        agent_name="fresh",
        memory_total_gb=0,
        memory_used_gb=0,
        memory_guaranteed_gb=0,
        disk_total_gb=0,
        disk_used_gb=0,
        known=False,
    )

    assert unknown.fits(8)
    unknown.check(8)


def test_refusing_says_which_limit_and_by_how_much() -> None:
    with pytest.raises(InsufficientCapacityError) as promised:
        server(total=4, used=3.5, guaranteed=1).check(8)
    with pytest.raises(InsufficientFreeMemoryError) as busy:
        server(total=16, used=15.5).check(1)

    assert promised.value.free_gb == 1
    assert promised.value.needed_gb == 3.3125
    assert "geo-1" in str(promised.value)
    assert busy.value.params == {"agent": "geo-1", "needed": "1.2", "free": "0.5"}


async def test_capacity_reads_the_last_heartbeat(client, factory: Factory) -> None:
    agent = await factory.agent(
        region="eu", name="geo-1", mem_total_gb=16, mem_used_gb=4, disk_total_gb=200, disk_used_gb=10
    )

    capacity = await AgentCapacity().of(agent.id)

    assert capacity.agent_name == "geo-1"
    assert capacity.memory_free_gb == 12
    assert capacity.known


async def test_what_the_machine_promised_is_summed_from_what_it_reports(client, factory: Factory) -> None:
    """The orchestrator does not keep a tally of what runs where — the agent reports
    it every minute, and a second copy here would drift the first time an instance
    appeared by a path that did not update it.

    A stopped instance holds no memory, so counting it would refuse work the machine
    has room for.
    """
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu",
        mem_total_gb=32,
        mem_used_gb=6,
        disk_total_gb=200,
        disk_used_gb=10,
        owner_org_id=organization.id,
    )
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await factory.usage(agent, project, organization, workers=2)
    await factory.usage(agent, project, organization, workers=4)
    await factory.usage(agent, project, organization, workers=8, runtime_state="stopped")

    capacity = await AgentCapacity().of(agent.id)

    assert capacity.memory_guaranteed_gb == 3.5, "the two running instances; not the stopped one"
    assert capacity.room_gb == pytest.approx(22.4 - 3.5)


async def test_a_new_environment_is_counted_before_the_server_reports_it(client, factory: Factory) -> None:
    """The heartbeat that shows a new instance comes a minute or two after it is asked
    for. A second request in that gap must not see the memory as still free."""
    agent = await factory.agent(region="eu", mem_total_gb=6, mem_used_gb=1.0, disk_total_gb=40, disk_used_gb=10)
    capacity = AgentCapacity(reservations=Reservations())

    await capacity.claim(agent.id, uuid.uuid4(), workers=4)

    with pytest.raises(InsufficientCapacityError):
        await capacity.claim(agent.id, uuid.uuid4(), workers=4)
    await capacity.claim(agent.id, uuid.uuid4(), workers=0)


async def test_a_reservation_ends_when_the_server_reports_the_environment(client, factory: Factory) -> None:
    """Counted once, not twice: from then on the heartbeat carries it."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(
        region="eu",
        mem_total_gb=16,
        mem_used_gb=2,
        disk_total_gb=200,
        disk_used_gb=10,
        owner_org_id=organization.id,
    )
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    reservations = Reservations()
    capacity = AgentCapacity(reservations=reservations)
    usage = await factory.usage(agent, project, organization, workers=1)

    await capacity.claim(agent.id, usage.environment_id, workers=1)

    assert (await capacity.of(agent.id)).memory_guaranteed_gb == 1.125, "the one instance, once"
    assert await reservations.pending(agent.id, set()) == []


async def test_a_reservation_that_is_released_or_expires_frees_its_memory(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    reservations = Reservations()
    agent, kept, dropped = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await reservations.hold(agent, kept, 1)
    await reservations.hold(agent, dropped, 2)

    await reservations.release(agent, dropped)
    assert await reservations.pending(agent, set()) == [1]

    monkeypatch.setattr("dooservice_orchestrator.modules.resources.capacity.RESERVATION_TTL", timedelta(0))
    await reservations.hold(agent, kept, 1)
    assert await reservations.pending(agent, set()) == []


async def test_room_held_by_one_replica_is_counted_by_another(client, factory: Factory) -> None:
    """Each replica builds its own capacity; the reservation is a row they all read."""
    agent = await factory.agent(region="eu", mem_total_gb=6, mem_used_gb=1.0, disk_total_gb=40, disk_used_gb=10)

    await AgentCapacity().claim(agent.id, uuid.uuid4(), workers=4)

    with pytest.raises(InsufficientCapacityError):
        await AgentCapacity().claim(agent.id, uuid.uuid4(), workers=4)
