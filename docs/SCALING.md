# Scaling: more than one replica, and Postgres

Production runs **one replica on SQLite**, and with `[cluster] enabled = false` (the default)
it behaves exactly as it always did. The code is ready for **N replicas on Postgres**: the
switch is configuration plus a data copy, described in the [runbook](#runbook-postgres-and-two-replicas)
below. Nothing here needs a new build: the release binary carries the Postgres driver.

## What a second replica would have broken, and what now holds it

| Concern | Before | Now |
|---|---|---|
| Periodic tasks (alerts, renewals, pruning…) | Ran in every process: two replicas mailed twice | Run on the **leader** only (lease in NATS KV), and each run holds a database lock named after the task, so a handover never overlaps two runs |
| Work done one organization at a time | An in-memory lock | A **database lock** per organization (Postgres advisory lock across replicas) |
| Heartbeats, console events (core NATS) | A plain subscription: every replica would handle every message | **Queue group** `orchestrator`: each message goes to one replica |
| Job results (JetStream) | A push durable consumer, which only one subscriber may bind | With the cluster on, a **pull consumer shared** by the replicas (`orchestrator-results-shared`); switching hands over at the old consumer's acknowledged floor |
| Rate limits (codes, sign-ups, invitations) | In memory, per process | **`attempts` table** (migration 0130), keyed by a hash |
| Wrong passwords and codes | Database since 24.84 | Unchanged |
| Room reserved on a server for a new environment | In memory (`RESERVATIONS`) | **`capacity_reservations` table** (migration 0129); fit check and hold under a database lock per server |
| Audit chain | In-process `asyncio.Lock` plus the unique sequence | A **database lock** (advisory on Postgres) plus the unique sequence and retry |

## Inventory

### Periodic tasks

Every `Periodic` is held to the leader unless it is marked `EveryReplica`.

| Task | Module | Every | Where it runs | Why it is safe to run again |
|---|---|---|---|---|
| alert sweep (`AlertSweeper`) | alerts | 60 s | leader | a problem already open is skipped; runs never overlap (run lock) |
| certificate sweep (`CertificateSweeper`) | certificates | 1 day | leader | renews only what is due |
| collector rounds (`CollectorRounds`) | collector | 1 h | leader | the server decides what is due |
| projects reconcile (`ProjectsReconciler`) | projects | 1 day | leader | publishes the list of existing projects; handlers delete orphans |
| temporary copies sweep | environments | 5 min | leader | ends only expired copies |
| credential renewal (`CredentialRenewal`) | nats_identity | 1 h | leader | issue time kept on the agent's row |
| stale enrollment sweep | agents | 1 day | leader | deletes only stale rows |
| audit anchoring | audit | 1 h | leader | nothing written while the chain has not grown |
| console backup sweeper | console | 10 s | leader | idempotent per session |
| storage keeper (sweep, figures, restore tests) | storage | wakes hourly; daily / weekly work | leader | sweeps are idempotent; restore tests are tracked in rows |
| table pruning (sessions, failures, attempts, jobs, alerts, usage) | several | 1 day | leader | deletes by age |
| **release watcher** (`ReleaseWatcher`) | agents | 2 min | **every replica** | refreshes the release manifest each process keeps in memory |
| **leader lease** (`LeaseLeadership`) | cluster | lease / 3 | **every replica** | it is the election |

### NATS subscriptions and consumers

| Subject | Kind | Shared how |
|---|---|---|
| `agents.*.heartbeat` | core NATS | queue group `orchestrator` |
| `console.*.*.evt` | core NATS | queue group `orchestrator` |
| `results.>` (stream `RESULTS`) | JetStream durable | alone: push consumer `orchestrator-results`; cluster on: pull consumer `orchestrator-results-shared` |
| `ui.>` notices | publish only | any replica publishes; browsers subscribe to NATS directly |
| `jobs.agent.*`, `query.agent.*` | publish / request | any replica |

### State inside the process

Moved out of the process: the rate limits (`attempts`), the capacity reservations
(`capacity_reservations`), the per-organization locks, the audit chain lock and the
capacity lock (`DatabaseLock`).

Left in the process on purpose, because losing or not sharing it costs at most a repeated
call or an extra notice:

| State | Where | Effect of not sharing it |
|---|---|---|
| Last seen write throttle (`SessionService._seen`) | identity | each replica writes `last_seen` once per 15 min |
| Which servers were heard from (`AgentChanges.heard`) | agents | a heartbeat landing on the other replica may announce "back online" once more: the panel refetches |
| Heartbeat follow-ups (`HeartbeatListener.following`) | agents | DNS and settings follow-ups are idempotent; two replicas may both do one |
| Settings delivery retry pacing (`AgentSettingsDelivery.tried`) | agents | a retry may come a little sooner |
| Release manifest (`AgentReleases.current`) | agents | refreshed on every replica (`EveryReplica`) |
| GitHub "not found" answers (`GitHubAnswers.unanswered`) | github | GitHub asked once per replica |
| Repository candidates (`RepositoryCandidates.listed`) | addons | 5-minute cache per replica |
| Project summaries (`ProjectSummaries.kept`) | environments | cache per replica |
| S3 clients (`PresignService.clients`), ACME directory | storage, certificates | connection caches |
| Background certificate issuing tasks | certificates | started by the replica that served the request |
| Restore test tasks (`RestoreTests.running`) | storage | started only by the leader |
| In-process event bus (`Events`) | kernel | handlers write the database, notices to panels go over NATS; an event is handled by the replica that raised it, which is all it needs |
| OAuth state, sessions | kernel, identity | signed cookie with the shared session secret; sessions are rows |

### SQL that only SQLite understands

- **Runtime code:** none. Queries go through Tortoise; the only raw SQL is the advisory lock
  (Postgres only), the schema creation and the copy command, each with dialect branches.
- **Pragmas:** WAL, `synchronous=NORMAL` and `busy_timeout` are added by the kernel to SQLite
  URLs only (`SqlitePragmas`).
- **Partial unique indexes** (`uid_agents_local_domain`, and any a module names in
  `hand_written_indexes`): the same statement works on both; they are added to every
  schema built from the models.
- **Migrations:** each chain starts from one `0001_initial` that runs on both. A new Postgres
  database is **created from the models** plus the hand-written indexes and stamped at the
  latest migration (`OrchestratorMigrations`); a test checks that this schema equals the one
  the migrations produce. Every later migration must run on both: prefer Tortoise
  operations; a `RunSQL` must be portable or branch on the dialect. The `postgres` CI job
  runs the schema and copy tests on Postgres 16.

## What changed in the code

- `dooservice_orchestrator.database.locking.DatabaseLock`: one holder per key; asyncio lock per
  event loop in the process, plus `pg_advisory_lock` on a pooled connection kept while held
  on Postgres. Nothing runs in a transaction of its own, so what is written under it is
  committed before an outside service is asked.
- `modules/cluster`: `ClusterConfig` (`[cluster]`), the `Leadership` port (`SoleReplica` when
  off, `LeaseLeadership` when on), `NatsLeaseStore`, `LeaderGatedRegistry`/`LeaderOnly` (the
  application's registry), `EveryReplica`.
- The lease: one key in a KV bucket whose entries expire after `lease_seconds` (15 s). A
  replica takes it with `create` (fails while it exists) and renews it every 5 s with `update`
  naming the last revision (fails once anybody else wrote it). The leader stops acting 10 s
  after its last successful renewal, before the lease can expire, so two replicas never lead
  at once; a clean stop deletes the key and another replica takes over within 5 s; a crash
  hands over within 15–20 s. A replica that cannot write the lease refuses to start.
- `OrchestratorEngine` / `OrchestratorMigrations` (`database.py`), `DatabaseCopy`
  (`database/copying.py`), `copy-database` command; `serve` and `migrate` create a new Postgres
  database before the kernel migrates.
- `asyncpg` is the `postgres` extra; the release build installs it and PyInstaller collects
  it.

## Configuration

```toml
[database]
# SQLite today. On Postgres, size the pool: every held database lock keeps a connection.
url = "postgres://orchestrator:SECRET@postgres:5432/orchestrator?maxsize=20"

[cluster]
enabled = true                       # false (default): one replica, no NATS KV
replica = ""                         # name in the lease and logs; empty = host name
leader_bucket = "dooservice-leader"  # NATS KV bucket of the lease
lease_seconds = 15
```

With `enabled = true` the orchestrator's NATS identity must be allowed to publish to
`$KV.<leader_bucket>.>`: `dooservice-orchestrator nats-self` grants it when it reads that
config.

## Runbook: Postgres and two replicas

Do it in a maintenance window: the API is down from step 3 to step 7 (a few minutes for
today's database). Run commands inside the orchestrator image with the production config
mounted, as `scripts/deploy.sh` does.

1. **Release.** Deploy an orchestrator release that contains this work (24.92 or later) and
   let it run on SQLite with `[cluster] enabled = false`: migrations 0128–0130 apply and
   nothing else changes.
2. **Postgres.** Add a `postgres:16` service to `deploy/server/docker-compose.yml` on the
   `edge` network with a volume under `./data/postgres`, a `mem_limit` (256m is plenty) and
   a strong password in `server/.env`. Create the database `orchestrator` owned by its user.
   Check the server's free memory first (7.6 GB, no swap).
3. **Stop and back up.** Stop the orchestrator. Copy `data/orch.db` (with `-wal`/`-shm`)
   aside; this copy is the rollback.
4. **Copy.**
   ```bash
   dooservice-orchestrator copy-database \
     --from sqlite:///data/orch.db \
     --to   'postgres://orchestrator:SECRET@postgres:5432/orchestrator'
   ```
   It creates the schema, copies every table in one transaction and prints each table's
   counts; it exits 1 if any differ. Do not go on unless every line says `ok`.
5. **Check the copy.** `dooservice-orchestrator audit-verify` with the new URL in the config:
   the chain must be intact and the anchors must hold, which also proves timestamps survived.
6. **Config.** Set `[database] url` to the Postgres URL (`?maxsize=20`) and `[cluster]
   enabled = true`. Renew the NATS identity: `dooservice-orchestrator nats-self >
   data/nats/orchestrator.creds` (it now grants `$KV.dooservice-leader.>`).
7. **One replica first.** Start one orchestrator. The log says `… leads the periodic work`;
   `/health/ready` answers 200; the log says `results are read from orchestrator-results-shared`
   and the old `orchestrator-results` consumer is gone (`nats consumer ls RESULTS`). Sign in, open a
   project, run a job and watch its result arrive.
8. **Two replicas behind Traefik.** In the compose file remove `container_name` from the
   orchestrator (Compose cannot scale a fixed name) and give it `deploy: { replicas: 2 }`
   (or `docker compose up -d --scale orchestrator=2`). Traefik's Docker provider puts every
   container of the service behind the same `orchestrator` router and balances between them;
   no sticky sessions are needed (sessions are rows, OAuth state is a signed cookie). Update
   whatever in `scripts/deploy.sh` names the container `dooservice-orchestrator`.
9. **Verify.** Exactly one replica logs that it leads; stop it (`docker stop`) and the other
   takes over within seconds. Heartbeats keep servers online in the panel; a job's result is
   handled once (one `JobChanged` per state); the next hourly card renewal runs once.

### Rollback

- **Before step 7 succeeded:** set `[database] url` back to the SQLite file and `[cluster]
  enabled = false`, start one replica. SQLite was never written after step 3.
- **After running on Postgres:** what was written to Postgres since the switch is not in
  the SQLite file. Either stay on Postgres with one replica (`[cluster] enabled = false`,
  `replicas: 1`: the results consumer hands back to the push consumer by itself), or copy
  back with `copy-database --from postgres://… --to sqlite:///data/orch-new.db` into a new
  file and point the config at it.
- The NATS identity with the KV grant is harmless with the cluster off; no need to renew it.
