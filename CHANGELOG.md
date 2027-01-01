# Changelog

All notable changes to `dooservice-orchestrator` are documented here.

## [24.129.0] — 2027-01-01

### Security
- MCP clients' secrets are stored sealed under the master key; the ones stored before are sealed the first time they are read.
- Renewing an MCP token ends the access token it replaces, instead of leaving it valid for up to an hour.
- An MCP token is refused when it was issued for another resource; one with no resource is this server's.

## [24.128.0] — 2027-01-01

### Changed
- Built on [Spica](https://github.com/spica-framework/spica) 1.0.0 instead of `dooservice-kernel`: the same modules, ports, migrations and configuration, with FastAPI 0.170. Packages with modules of their own now offer them under the `spica.modules` entry points.
- The field types only the orchestrator uses (languages, countries, cardholders, branches, instances, servers, storage endpoints and provider codes) live in `dooservice_orchestrator.fields`.

### Breaking
- `allow_signups` moves from `[server]` to `[auth]`, with the same default (`true`). A `[server]` section that still sets it stops the server; a file that had `allow_signups = false` sets it under `[auth]`.

## [24.127.0] — 2026-12-16

### Added
- Six MCP tools on how production holds up: `usage_history` (an environment's load over a day, a week, a month or a year, with the period added up), `server_health` (the project's server now, the days until its disk is full, its maintenance window and each environment against its memory ceiling), `list_alerts` (what is open on the project's server and environments), `log_errors` (the errors of the last 2000 log lines grouped by what they say, with counts and the latest traceback), `weekly_report` (the last seven days and the workers production needs, with the reason) and `resize_workers`.
- `resize_workers` proposes giving production 1, 2, 4 or 8 workers; approved, the change waits for the server's maintenance window, as the panel's own does. Proposals carry `workers`.

### Removed
- `explain_slowness`: its load is in `usage_history` and `server_health`, its slow statements on the panel's database health.

## [24.126.0] — 2026-12-16

### Added
- A worker recommendation for each project's production, read from its last 14 days hour by hour (at least 7): a tier up when memory reached 90 % of its ceiling or Odoo was killed for it, or when on 3 days or more it had more than an hour slow (p95 above 1.5 s over 50 requests) with its workers at 70 % of a core each; a tier down when its busiest hour would have used under half of the lower tier's cores and memory. `GET /resources/projects/{id}` carries it as `advice`, with its reason, figures and whether it fits; the weekly report shows it.
- `PUT /resources/projects/{id}/workers` takes `when`: `now` restarts Odoo at once and only grows, as before; `maintenance` leaves the change, up or down, for the server's maintenance window, checked against its memory again then. `pending_workers` shows it; asking for the current count cancels it. Lower tiers now report `fits`.

## [24.125.0] — 2026-12-16

### Added
- Four warnings about production: `environment_errors` (20 or more server errors in the last hour, 5 % of its requests), `environment_slow` (a p95 above 3 s over at least 100 requests), `memory_at_limit` (90 % of the container's ceiling) and `disk_filling` (a server's disk full within 30 days at its last week's pace, before `disk_low`). The three of an environment keep quiet while it is down.
- The weekly report: on Mondays from 08:00 UTC, everyone who hears an organization's warnings gets each production environment's last Monday to Sunday — requests, server errors, the slowest p95, memory peak against its ceiling, mean CPU, database and files with their growth, restarts and alerts. `weekly_reports` records each one so it goes out once.

## [24.124.0] — 2026-12-16

### Added
- Each environment's load is kept: `usage_hourly` folds every heartbeat into its hour (requests and server errors as the proxy counts them over the hour, p95, memory and CPU mean and peak, restarts and out-of-memory kills, database and files) for 30 days, and every 15 minutes the day's row in `usage_daily` takes in its hours for 400 days (requests and errors added up, the slowest hour's p95, the memory peak, the mean CPU, restarts).
- `GET /resources/projects/{project_id}/environments/{environment_id}/load?period=day|week|month|year`: hours for a day, a week or a month, days for a year, with the container's memory ceiling.

## [24.123.3] — 2026-12-16

### Changed
- The audit trail keeps what an AI read or changed, not every lookup: Odoo records read and methods run, logs read, backups, environment actions and workspaces opened or published. Listing environments, deployments, backups, jobs or proposals, describing an environment, and listing Odoo models or fields are no longer recorded. Each entry carries the environment's name, and an Odoo read counts the records returned rather than every match.

## [24.123.2] — 2026-12-16

### Fixed
- Migration 0007 makes `odoo_authorizations` again with `client_name`: SQLite refused adding a NOT NULL column to the table that had rows. 24.123.1 was never deployed.

## [24.123.1] — 2026-12-16

### Changed
- The Odoo authorization link the AI shows is short: `/api/v2/mcp/odoo-authorize/{request}` on the orchestrator, which signs the link to the environment's Odoo when it is opened and redirects there. It works for the 10 minutes the request waits.

## [24.123.0] — 2026-12-16

### Changed
- MCP reads Odoo as each person's own Odoo user, never as a shared one. The first read in an environment answers `mcp_odoo_authorization_needed` with a link to that environment's Odoo, where the person signs in and authorizes it; reads then carry an operation signed with the Connect key and run with that user's rights for 30 days. Every read is on the audit trail with the Odoo user, the model and how many records. Needs agents announcing `odoo/as-user` (core 3.68.0) and Odoo images with the current `dooservice_connect`.
- Odoo's refusals arrive as `mcp_odoo_refused` with Odoo's reason.

### Added
- `GET /mcp/odoo-authorizations` and `DELETE /mcp/odoo-authorizations/{id}`: a person's Odoo authorizations, to see and take back. They also go when they expire or their environment is removed.

## [24.122.0] — 2026-12-16

### Changed
- Memory is promised by guarantee, not by ceiling. An Odoo's guarantee is what it needs at work (1.4 GB for two workers, 0.6 GB for a development environment); its ceiling stays the container limit Docker enforces (3.0 GB and 1.25 GB). A server can promise its memory less 5 % for the system (at least 1 GB) and PostgreSQL's quarter (at most 16 GB), and the memory it reports free must also cover the newcomer. A 62.7 GB server running twelve productions and six developments had 0.3 GB left to promise; it now has 22.9 GB.
- Capacity answers carry `memory_allocatable_gb`, `memory_guaranteed_gb` (replacing `memory_committed_gb`) and the worker tiers, each with its guarantee (`memory_gb`) and `ceiling_gb`.

### Added
- `insufficient_free_memory`: refused because the memory in use right now leaves too little, as opposed to `insufficient_capacity`, everything already promised.

## [24.121.1] — 2026-12-15

### Fixed
- Migration 0005 drops `agents.capabilities` in place: rebuilding the table failed on a database whose other tables point at agents, and the orchestrator never became ready.

## [24.121.0] — 2026-12-15

### Added
- Vault generations: a vault destination with `files_kept_days` and `files_locked_days` keeps copies under `copies/` and filestore files under `files/`, in 4-week generations staggered by environment. A server announcing `backup/vault-files` sends only the files the current generation lacks, through upload links bound to each file's SHA-1; older agents keep sending the weekly zip. The bucket's lifecycle is checked daily, and file days too short for a generation are refused at startup. `writing = false` keeps a destination readable only.
- `tools/restore_vault.py` restores a vault copy without a server or the orchestrator.

### Changed
- Core 3.67.0.

### Removed
- The legacy `agents.capabilities` column (migration 0005).

## [24.120.0] — 2026-12-15

### Added
- `POST /projects/{id}/environments/{env}/actions/restart` and the MCP tool `restart_environment`: restart an environment without rebuilding it. A server whose agent does not announce `env/restart` answers `restart_unsupported`.

### Changed
- Core 3.66.0.
- Locales: texts the panel no longer shows are gone.

## [24.119.0] — 2026-12-15

### Fixed
- The same commit is never queued twice for one environment, so updating submodules no longer deploys twice.
- Alerts are mailed only once they have lasted 10 minutes, and every alert closes after 10 minutes solved: short spikes and alerts that reopen a minute later no longer send mail.
- A workspace whose environment, project or server workspace is gone is closed instead of retried every hour.
- Pruning old alerts no longer reopens an episode whose resolution was pruned.

### Changed
- Core 3.65.0.
- The heartbeat writes usage in bulk, updates its server in one statement and points DNS again only when the address changes.
- Open alerts are read once per sweep for the whole fleet (`alerts.resolved_at`, migration 0003).
- The project list filters in SQL, with indexes on `project_agents.org_id` and `org_members.user_id` (migration 0004); the project guard reads a project once.
- Listing environments writes its snapshots in one statement; `/jobs` names its servers in one query.
- The release manifest is asked with `If-None-Match`; health checks and httpx requests leave the log, and answers slower than 1 s are logged.
- A production console can write as soon as its backup settles.

### Removed
- `POST /projects/{id}/deploy-key/verify` and `GET /resources/summary`, which nothing called.

## [24.118.0] — 2026-12-14

### Removed
- `hold_stage` from projects and a project's overview, and `stages_of` from `ProjectHoldPort`: the module that holds a project says so in its own answers. A held project is still refused changes.

## [24.117.0] — 2026-12-14

### Changed
- Locales: a restricted project, backups kept on the server and deleting an organization are worded without plans.

## [24.116.0] — 2026-12-11

### Changed
- A module installed apart brings the words of its own emails in its `locales/<language>/emails.json`, on top of the platform's.

## [24.115.0] — 2026-12-11

### Fixed
- **A deleted environment leaves nothing behind**: its usage history, console sessions and pull requests, Connect links, alerts, storage figures and restore tests go with it, so "how it has grown" no longer draws it. Its off-site copies stay 30 days, in case the deletion was a mistake, and are then removed.
- The daily reconcile clears what environments deleted before this release left behind.

### Changed
- Deleting a project takes its usage history too.

## [24.114.0] — 2026-12-09

### Changed
- Core 3.62.0.

## [24.113.1] — 2026-12-09

### Fixed
- The image names this repository as its source, so its package links here.

## [24.113.0] — 2026-12-09

### Changed
- Core 3.61.0.
- Locales without texts nothing shows any more.

### Security
- filelock 4.4.1 among the development tools, for its advisories.

## [24.112.0] — 2026-12-09

### Changed
- **The migrations start over.** The 137 migrations are now a single `0001_initial` that builds the same schema.
- **Modules from other packages.** A package that offers modules under the `dooservice_kernel.modules` entry points is loaded at startup beside the orchestrator's own, with its tables in a schema and migrations of its own, its configuration sections and its commands under `dooservice-orchestrator <module>`.
- **Every port such a module may fill has a default here** that limits nothing: `ProjectQuotaPort` (room for projects), `ProjectHoldPort` (holding a project), `OrgClosingPort` and `BackupLocationsPort`. A held project is refused with **423** (`project_on_hold`), and its `hold_stage` is the holding module's own word.
- **Every published name points at its own server's address**: the heartbeat and the reconciliation move every name with its server.
- **The root holds only the application.** Page cursors, always-sent responses, the caller's address and the web hardening come from kernel 0.8.0; the bus is a module; `database/` and `credentials/` are packages; the operator's commands keep their names.
- **`dooservice_orchestrator.testing`**: the application with fakes at its boundaries, row factories, the route table and the pytest fixtures, for the tests of such a module.
- The distribution is named `dooservice-orchestrator`.

### Operator notes
- A database on 24.111.0 is moved over at startup without touching any table: the old migrations are forgotten and the new ones recorded. A database on an older version is refused: deploy 24.111.0 first.
- Going back to 24.111.0 afterwards needs the copy `deploy.sh` takes before migrating.
- The footer of every email is signed with `[brand] owner_name`, linked to `owner_url`; both empty leave it without a name.
