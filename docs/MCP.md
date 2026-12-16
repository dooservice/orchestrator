# MCP: agents reach Dooservice

AI agents (Claude, Cursor, ChatGPT, any MCP client) call Dooservice through the `mcp` module:
a remote MCP server with OAuth, on a host of its own, doing only what the panel does. A
connection reads; one the person also lets work clones, deploys and rebuilds in development
and staging, and backs up any environment; one allowed to propose asks for actions on
production, which run only once an admin of the project approves them on the panel.

## How an agent gets in

1. The agent calls `https://mcp.example.com/mcp` and gets `401`, naming
   `/.well-known/oauth-protected-resource/mcp` (RFC 9728).
2. It registers itself at `/register` (RFC 7591) and sends the person to `/authorize` with
   PKCE. The orchestrator keeps the request and sends the browser to the panel's
   `/oauth/authorize?request=…`.
3. The person, signed in as always, picks one organization, the projects the agent may
   see and whether it may also work. A project they cannot read themselves is never
   offered, and working is offered only when they may change a chosen project. Connecting
   the same agent again replaces its earlier connection.
4. The panel answers with the agent's redirect and a code; the agent exchanges it at
   `/token` for an access token (an hour) and a refresh token (thirty days, used once).

Codes, tokens and request ids are kept by their SHA-256 only. Revoking a connection on the
panel, or through `/revoke`, deletes every token of its grant.

## Every call

A tool reads its grant again before anything else: a revoked grant, an organization that
turned agents off (`PUT /orgs/{id}/mcp`), a project the grant does not name, or a permission
the person lost, stops the call. Then it asks the same services the panel does, with the
person's own permission (`environment:logs` for `read_logs`, `backup:read` for
`list_backups`…). Each grant makes at most 60 calls a minute, counted by every replica, and
every call is written in the audit trail as `mcp.tool_called`, by the person, naming the agent.

| Tool | Permission |
|---|---|
| `list_projects` | `project:read` |
| `list_environments`, `describe_environment` | `environment:read` |
| `read_logs` | `environment:logs` |
| `list_deployments` | `deployment:read` |
| `list_backups` | `backup:read`; never a download |
| `follow_job` | `project:read` of the job's project |

### Explaining a failure

`explain_failure` gathers in one answer why something failed in an environment: the failed
job (the one named, or the last one that failed there) with its error and code, the last
deployment and, when it failed, the commits it brought since the last one that worked, and
the error lines of Odoo's log — each marked line with three around it and every traceback
whole, at most 150 of the last 600. It asks `environment:logs` and `deployment:read`, like
`read_logs` and `list_deployments`, so any connection has it.

### Infrastructure

Five reads tell how production holds up, from what the agents report every minute and the
orchestrator keeps hour by hour for a month and day by day for a year:

| Tool | Permission | What it answers |
|---|---|---|
| `usage_history` | `project:read` | An environment's requests, server errors, p95, memory, CPU, restarts and sizes over a day, a week, a month or a year, with the period added up |
| `server_health` | `project:read` | The project's server now: CPU, memory, disk and the days until it is full, memory promised, services down, maintenance window, and each environment against its memory ceiling |
| `list_alerts` | `project:read` | The alerts open on the project's server and environments, with their figures |
| `log_errors` | `environment:logs` | The errors of the last 2000 log lines, grouped by what they say, with counts and the latest traceback |
| `weekly_report` | `project:read` | Each production environment's last seven days, and the workers it needs with the reason |

### Working

A connection allowed to work (`level = work`) also has these. Each needs the person's
permission and goes through the panel's own checks (a locked project, a held one), and
each starts a job the agent follows with `follow_job`. An organization's agents run at most
five such jobs at once. Every target but `create_backup`'s must not be production: an agent
clones production and works on the copy.

| Tool | Permission | What it does |
|---|---|---|
| `clone_environment` | `environment:create` | A copy of any environment, production included, temporary by default (a day, on the source's branch, data neutralized) |
| `deploy_branch` | `environment:operate` | The latest commit of a branch, after a backup; the environment follows that branch from then on |
| `rebuild_environment` | `environment:operate` | A rebuild from its branch, or with `renew_image` the platform's current Odoo image |
| `start_environment`, `stop_environment` | `environment:operate` | Starts or stops it; its data stays |
| `restart_environment` | `environment:operate` | Restarts its Odoo as it is, without a rebuild |
| `sync_submodules` | `submodule:manage` | Checks its submodules out as its branch declares them |
| `create_backup` | `backup:create` | A full backup of any environment, production included |
| `remove_environment` | `environment:delete` | Deletes a temporary copy this same connection cloned, and no other |

Each job an agent sends is kept in `mcp_jobs` for a week: it counts the organization's jobs
at once and names the copies a connection may delete. A refusal reaches the agent as its code
and reason (`mcp_production_closed: …`), as the panel words it for a person.

### Odoo data

`odoo_models`, `odoo_fields` and `odoo_search_read` read an environment's Odoo through the
ORM; `odoo_call` calls a public method and keeps what it changed. The server's agent runs
each in `odoo shell` in the environment's own container (`query.odoo`, core 3.47.0, agent
capability `odoo/query`), as Odoo's admin user, with one fixed program per operation: the
request never becomes Python source.

| Tool | Where | Permission |
|---|---|---|
| reads | development and staging | `environment:console` |
| reads | production | `environment:console:production`, and the organization's `production_ai` |
| `odoo_call` | development and staging only, a connection that works | `environment:console` |

Every read is rolled back on the server, whatever it did; the agent refuses a call on
production before Odoo starts. At most 500 records and 900 KB an answer, one shell at a
time per environment. A server whose agent is older answers `mcp_odoo_unavailable`.

### Code in a workspace of its own

`workspace_open` has the server's gitd make a workspace of a development environment's
repository under `projects/<project>/workspaces/<id>`, apart from the environment, on a
branch of its own `dooservice/agent-<id>` made at the environment's branch (core 3.48.0,
agent capability `workspaces/1`, gitd 0.15.1). `workspace_files`, `workspace_read`,
`workspace_write` and `workspace_diff` work in it; the agent writes only inside it, never in
`.git`, through a link or in a submodule. `workspace_publish` commits everything with the
person as author and Dooservice as committer, checks the project's pull request rules, and
publishes the branch with a pull request into the environment's branch, with the account
the project is connected with, sealed for the server. To try it, `deploy_branch` that branch
to a copy; nothing reaches an environment until somebody merges.

A workspace is its connection's alone, needs `environment:console` (and `code:publish` to
publish), and is taken away by `workspace_close` or after a week.

### Proposing on production

A connection allowed to propose (`level = propose`, offered to admins of a chosen project)
also has `propose_production_action`, `resize_workers` and `get_proposal`. The agent asks to
restore a backup (`backup_id`), go back to a deployment (`revision`), rebuild a production
environment or give it 1, 2, 4 or 8 workers (`project:update`), with the reason a person will
read; the proposal needs the same permission the panel's button does. An approved resize waits
for the server's maintenance window, as the panel's own does, and starts no job.

```
agent ── propose_production_action ──▶ mcp_proposals (pending, a day)
                                        ├─ email to the organization's owners and admins
                                        └─ band above every page of the panel
admin ── /mcp/proposals/{id} ── approve ──▶ the panel's own action, a job
agent ── get_proposal ── job_id ── follow_job
```

Any admin of the project decides it, the person who connected the agent included. Deciding is one conditional update, so two admins cannot both decide it; one
not decided within a day expires. A restore backs production up first, as it does from the
panel. `mcp.proposed`, `mcp.proposal_approved` and `mcp.proposal_rejected` are on the trail.

## Turning it on

The panel's side (consent, connections, the organization's switch) is always served. The MCP
host answers once its name points here:

1. DNS: `mcp.example.com`, reaching the same edge as `api.example.com`.
2. Traefik: the orchestrator's router takes both names,
   ``Host(`api.example.com`) || Host(`mcp.example.com`)``, with a certificate for both.
3. `config.toml`:

   ```toml
   [mcp]
   enabled = true
   public_url = "https://mcp.example.com"
   ```

Nothing else changes for the API: the MCP routes answer on the MCP host only.
