"""What each project is storing, as the agents report it.

Three properties matter. Usage nobody owns is dropped rather than guessed at; only the
newest reading of an environment counts, since summing beats would report an instance
at hundreds of times its size within an hour; and however many beats arrive, they cost
a fixed number of rows.

That last one was learned the hard way. A row per beat reached 335,362 rows carrying
247 distinct measurements, because sizes are recomputed hourly and reported every
minute. Both tables are now keyed so a beat overwrites rather than appends.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from dooservice_transport.protocol.messages import AgentHeartbeat, EnvironmentUsage
import msgspec

from dooservice_orchestrator.modules.agents.fleet.heartbeat import HeartbeatListener
from dooservice_orchestrator.modules.projects.models import ProjectAgentModel
from dooservice_orchestrator.modules.projects.repository import ProjectRepository
from dooservice_orchestrator.modules.registry import OrchestratorModules
from dooservice_orchestrator.modules.resources.load import LoadDays
from dooservice_orchestrator.modules.resources.meter import UsageMeter
from dooservice_orchestrator.modules.resources.models import UsageCurrentModel, UsageDailyModel
from dooservice_orchestrator.modules.resources.repository import UsageRepository
from dooservice_orchestrator.testing.factories import Factory

GB = 1_000_000_000


def heartbeat(project_id: uuid.UUID, environment_id: uuid.UUID | None = None, **usage: int | str) -> AgentHeartbeat:
    measured = EnvironmentUsage(
        environment_id=str(environment_id or uuid.uuid4()),
        environment_name="production",
        project_id=str(project_id),
        mode="production",
        runtime_state="running",
    )
    return AgentHeartbeat(agent_id="vps-1", region="eu", usage=[msgspec.structs.replace(measured, **usage)])


def meter() -> UsageMeter:
    return UsageMeter(UsageRepository(), ProjectRepository())


async def test_usage_is_recorded_against_the_organization_that_owns_it(client, factory: Factory) -> None:
    """The agent knows the project; who owns it is our question, not its."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu")
    project = await factory.project(user, agent, name="shop", org_id=organization.id)

    await meter().record(heartbeat(project.project_id, db_bytes=GB, filestore_bytes=5 * GB), agent.id)

    current = await UsageCurrentModel.get(project_id=project.project_id)
    assert current.org_id == organization.id
    assert current.db_bytes == GB
    assert current.filestore_bytes == 5 * GB


async def test_beats_overwrite_rather_than_accumulate(client, factory: Factory) -> None:
    """Three readings of one environment on one day are two rows, not six.

    This is what keeps the measuring affordable. Agents beat several times a minute
    for as long as they are up, so anything that appends per beat is unbounded by
    construction — and the readings between hourly recomputes are identical anyway.
    """
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    environment = uuid.uuid4()

    for size in (GB, 2 * GB, 3 * GB):
        await meter().record(heartbeat(project.project_id, environment_id=environment, db_bytes=size), agent.id)

    assert await UsageCurrentModel.all().count() == 1
    assert await UsageDailyModel.all().count() == 1
    assert (await UsageCurrentModel.get(environment_id=environment)).db_bytes == 3 * GB
    assert (await UsageDailyModel.all().get()).db_bytes == 3 * GB


async def test_usage_nobody_owns_is_dropped(client, factory: Factory) -> None:
    """A project with no organization is one nothing can attribute. Dropping it is
    honest; attaching it to somebody is not."""
    user = await factory.signed_in_user("owner@example.com")
    agent = await factory.agent(region="eu")
    project = await factory.project(user, agent, name="orphan")
    await ProjectAgentModel.filter(project_id=project.project_id).update(org_id=None)

    await meter().record(heartbeat(project.project_id, db_bytes=GB), agent.id)

    assert await UsageCurrentModel.all().count() == 0


async def test_a_heartbeat_without_usage_records_nothing(client, factory: Factory) -> None:
    """Every agent older than the measuring sends one of these on every beat."""
    agent = await factory.agent(region="eu")

    await meter().record(AgentHeartbeat(agent_id="vps-1", region="eu"), agent.id)

    assert await UsageCurrentModel.all().count() == 0


async def test_the_history_is_one_point_per_environment_per_day(client, factory: Factory) -> None:
    """What the trend is for: how fast a database is growing, and whether a cleanup
    worked. A window in days rather than a row count, because "the last 500 rows"
    spans a different period depending on how many environments a project runs."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu")
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await meter().record(heartbeat(project.project_id, db_bytes=GB), agent.id)
    yesterday = (datetime.now(UTC) - timedelta(days=1)).date()
    row = await UsageDailyModel.all().get()
    await UsageDailyModel.create(
        id=f"{row.environment_id}:{yesterday.isoformat()}",
        day=yesterday,
        org_id=row.org_id,
        agent_id=row.agent_id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        db_bytes=GB // 2,
        recorded_at=datetime.now(UTC) - timedelta(days=1),
    )

    history = await UsageRepository().history(project.project_id)

    assert [point.db_bytes for point in history] == [GB // 2, GB], "oldest first, so a chart reads left to right"


async def test_the_history_does_not_reach_past_its_window(client, factory: Factory) -> None:
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu")
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await meter().record(heartbeat(project.project_id, db_bytes=GB), agent.id)
    long_ago = (datetime.now(UTC) - timedelta(days=200)).date()
    await UsageDailyModel.all().update(day=long_ago)

    assert await UsageRepository().history(project.project_id, days=90) == []


async def test_the_breakdown_names_each_project_and_mode(client, factory: Factory) -> None:
    """A total nobody can trace to an instance they can look at is a number to argue
    with, not one to act on."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await meter().record(
        heartbeat(
            project.project_id,
            db_bytes=1_090_000_000,
            filestore_bytes=5_280_000_000,
            backup_local_bytes=6_370_000_000,
        ),
        agent.id,
    )

    response = await client.get(
        f"/api/v2/resources/servers/{agent.id}/storage", params={"org_id": str(organization.id)}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["production_gb"] == 6.37, "the database plus its attachments, which is what an instance weighs"
    assert body["total_gb"] == 12.74, "one backup counts once"
    assert body["projects"][0]["project_name"] == "shop"
    assert body["projects"][0]["environments"][0]["mode"] == "production"


async def test_only_the_newest_reading_of_an_environment_counts(client, factory: Factory) -> None:
    """Heartbeats arrive every minute. Summing them would report an instance as
    hundreds of times its size within an hour."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    environment = uuid.uuid4()
    for size in (2 * GB, 3 * GB):
        await meter().record(heartbeat(project.project_id, environment_id=environment, db_bytes=size), agent.id)

    response = await client.get(
        f"/api/v2/resources/servers/{agent.id}/storage", params={"org_id": str(organization.id)}
    )

    assert response.json()["database_gb"] == 3.0
    assert len(response.json()["projects"][0]["environments"]) == 1


async def test_the_heartbeat_listener_gets_the_real_meter(app) -> None:
    """Resources publishes the port and agents consumes it, so the wiring depends on
    every startup hook having run before any listener is built. If that order ever
    slips, usage does not error — it silently goes to the null port and nothing is
    ever measured."""
    agents = next(module for module in OrchestratorModules.enabled_modules() if module.name == "agents")
    listener = next(listener for listener in agents.listeners(app) if isinstance(listener, HeartbeatListener))

    assert isinstance(listener.usage, UsageMeter), "usage is being dropped on the floor"


async def test_usage_for_a_project_this_orchestrator_never_heard_of(client, factory: Factory, caplog) -> None:
    """Worth saying out loud rather than filing under "no organization": it means a
    server is running something the platform has no record of."""
    agent = await factory.agent(region="eu")

    await meter().record(heartbeat(uuid.uuid4(), db_bytes=GB), agent.id)

    assert await UsageCurrentModel.all().count() == 0
    assert "not placed on it" in caplog.text


async def test_environments_are_named_and_grouped_under_their_project(client, factory: Factory) -> None:
    """A project running two development environments reported as "development"
    twice, side by side, with nothing to say which one held six gigabytes."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="acme", org_id=organization.id)
    # One heartbeat carrying all three environments, which is what an agent sends: the list
    # is the whole picture of what it has, not an addition to the last one.
    beat = heartbeat(project.project_id, environment_name="production", mode="production", db_bytes=14 * GB)
    for name, mode, size in (("qa", "development", 6 * GB), ("sandbox", "development", GB)):
        beat.usage.append(
            EnvironmentUsage(
                environment_id=str(uuid.uuid4()),
                environment_name=name,
                project_id=str(project.project_id),
                mode=mode,
                runtime_state="running",
                db_bytes=size,
            )
        )
    await meter().record(beat, agent.id)

    response = await client.get(
        f"/api/v2/resources/servers/{agent.id}/storage", params={"org_id": str(organization.id)}
    )

    projects = response.json()["projects"]
    assert len(projects) == 1, "one project, however many environments it runs"
    assert projects[0]["total_gb"] == 21.0
    assert [e["environment"] for e in projects[0]["environments"]] == ["production", "qa", "sandbox"]


async def test_a_copy_already_in_our_buckets_is_not_on_the_server_disk(client, factory: Factory) -> None:
    """The agent removes a backup from the server once it is safe off-site, so counting
    it here would put it on a disk it is not on."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    await meter().record(
        heartbeat(project.project_id, db_bytes=GB, backup_local_bytes=2 * GB, backup_remote_bytes=20 * GB),
        agent.id,
    )

    body = (
        await client.get(f"/api/v2/resources/servers/{agent.id}/storage", params={"org_id": str(organization.id)})
    ).json()

    assert body["backup_gb"] == 2.0, "only what is on this disk"
    assert body["total_gb"] == 3.0


async def test_each_server_shows_only_what_it_holds(client, factory: Factory) -> None:
    """A disk belongs to a machine. Adding two of them up answers nothing anybody asks."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    one = await factory.agent(region="eu", owner_org_id=organization.id, name="uno")
    two = await factory.agent(region="eu", owner_org_id=organization.id, name="dos", server_ip="203.0.113.11")
    shop = await factory.project(user, one, name="shop", org_id=organization.id)
    blog = await factory.project(user, two, name="blog", org_id=organization.id)
    await meter().record(heartbeat(shop.project_id, db_bytes=4 * GB), one.id)
    await meter().record(heartbeat(blog.project_id, db_bytes=GB), two.id)

    body = (
        await client.get(f"/api/v2/resources/servers/{one.id}/storage", params={"org_id": str(organization.id)})
    ).json()

    assert [project["project_name"] for project in body["projects"]] == ["shop"]
    assert body["database_gb"] == 4.0


async def test_a_server_of_another_organization_reads_as_missing(client, factory: Factory) -> None:
    """Membership of one organization is not a way to learn which servers another has."""
    user = await factory.signed_in_user("owner@example.com")
    mine = await factory.org(user)
    theirs = await factory.agent(region="eu")

    response = await client.get(f"/api/v2/resources/servers/{theirs.id}/storage", params={"org_id": str(mine.id)})

    assert response.status_code == 404


# A heartbeat lists every environment that agent has, so one that is missing has been
# deleted. Its last reading used to stay for ever: disk nobody uses counting towards what
# its organization is shown, and ghost environments in the inventory that backup adoption
# and the retention sweep both read.


async def dos_entornos(factory: Factory, meter: UsageMeter, agent, project):
    primero, segundo = uuid.uuid4(), uuid.uuid4()
    beat = heartbeat(project.project_id, environment_id=primero)
    beat.usage.append(
        EnvironmentUsage(
            environment_id=str(segundo),
            environment_name="development",
            project_id=str(project.project_id),
            mode="development",
            runtime_state="running",
        )
    )
    await meter.record(beat, agent.id)
    return primero, segundo


async def test_an_environment_the_agent_stopped_listing_is_forgotten(app, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="ventas", org_id=org.id)
    meter = UsageMeter(UsageRepository(), ProjectRepository())
    primero, segundo = await dos_entornos(factory, meter, agent, project)
    assert await UsageCurrentModel.all().count() == 2

    await meter.record(heartbeat(project.project_id, environment_id=primero), agent.id)

    filas = {row.environment_id for row in await UsageCurrentModel.all()}
    assert filas == {primero}
    assert segundo not in filas


async def test_an_agent_that_measured_nothing_is_not_taken_as_empty(app, factory: Factory) -> None:
    """The collector returns an empty list when measuring fails, which cannot be told from a
    server with no environments. Emptying the table over one slow minute of disk would
    cost far more than a few extra rows.
    """
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="ventas", org_id=org.id)
    meter = UsageMeter(UsageRepository(), ProjectRepository())
    await dos_entornos(factory, meter, agent, project)

    await meter.record(AgentHeartbeat(agent_id="vps-1", region="eu", usage=[]), agent.id)

    assert await UsageCurrentModel.all().count() == 2


async def test_one_agent_does_not_forget_another_agents_environments(app, factory: Factory) -> None:
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    primero = await factory.agent(region="eu", name="uno", owner_org_id=org.id)
    segundo = await factory.agent(region="eu", name="dos", owner_org_id=org.id)
    suyo = await factory.project(owner, primero, name="ventas", org_id=org.id)
    ajeno = await factory.project(owner, segundo, name="compras", org_id=org.id)
    meter = UsageMeter(UsageRepository(), ProjectRepository())
    await meter.record(heartbeat(suyo.project_id), primero.id)
    await meter.record(heartbeat(ajeno.project_id), segundo.id)

    await meter.record(heartbeat(suyo.project_id), primero.id)

    assert await UsageCurrentModel.filter(agent_id=segundo.id).count() == 1


async def test_the_history_keeps_what_the_current_reading_forgets(app, factory: Factory) -> None:
    """An environment that no longer exists ran last month, and that stays in the history."""
    owner = await factory.signed_in_user("owner@example.com")
    org = await factory.org(owner)
    agent = await factory.agent(region="eu", owner_org_id=org.id)
    project = await factory.project(owner, agent, name="ventas", org_id=org.id)
    meter = UsageMeter(UsageRepository(), ProjectRepository())
    primero, segundo = await dos_entornos(factory, meter, agent, project)

    await meter.record(heartbeat(project.project_id, environment_id=primero), agent.id)

    assert await UsageDailyModel.filter(environment_id=segundo).count() == 1


async def test_an_agent_speaks_only_for_its_own_projects_and_environments(client, factory: Factory) -> None:
    """An agent runs on a customer's machine: it cannot report another server's project, nor
    claim an environment another project holds, because these readings decide who may
    delete an environment and whether it is production."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    honest = await factory.agent(region="eu")
    rogue = await factory.agent(region="eu")
    victim = await factory.project(user, honest, name="victim", org_id=organization.id)
    own = await factory.project(user, rogue, name="own", org_id=organization.id)
    environment = uuid.uuid4()
    await meter().record(heartbeat(victim.project_id, environment_id=environment), honest.id)

    await meter().record(heartbeat(victim.project_id, environment_id=environment, mode="development"), rogue.id)
    await meter().record(heartbeat(own.project_id, environment_id=environment, mode="development"), rogue.id)

    current = await UsageCurrentModel.get(environment_id=environment)
    assert current.project_id == victim.project_id
    assert current.mode == "production"
    assert current.agent_id == honest.id


async def test_an_hour_folds_its_beats_and_the_day_takes_it_in(client, factory: Factory) -> None:
    """The proxy's hour of requests is the last beat's; memory and CPU are the hour's peak and
    mean; a restart the count grew by is the hour's, and the day adds them up."""
    user = await factory.signed_in_user("owner@example.com")
    organization = await factory.org(user)
    agent = await factory.agent(region="eu", owner_org_id=organization.id)
    project = await factory.project(user, agent, name="shop", org_id=organization.id)
    environment = uuid.uuid4()
    beats = (
        {"requests": 100, "memory_bytes": GB, "cpu_percent": 20.0, "restart_count": 0},
        {"requests": 160, "memory_bytes": 3 * GB, "cpu_percent": 60.0, "restart_count": 1, "oom_killed": True},
    )
    for beat in beats:
        await meter().record(heartbeat(project.project_id, environment_id=environment, **beat), agent.id)
    await LoadDays.roll_up(datetime.now(UTC))

    path = f"/api/v2/resources/projects/{project.project_id}/environments/{environment}/load?period=day"
    hour = (await client.get(path)).json()["points"]
    day = (await client.get(path.replace("day", "year"))).json()["points"]

    assert len(hour) == 1
    assert (hour[0]["requests"], hour[0]["memory_peak_bytes"], hour[0]["cpu_mean"]) == (160, 3 * GB, 40.0)
    assert (hour[0]["restarts"], hour[0]["out_of_memory"]) == (1, 1)
    assert (day[-1]["requests"], day[-1]["restarts"]) == (160, 1)
