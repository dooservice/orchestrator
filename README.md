# Dooservice orchestrator

The control plane of Dooservice: the API the panel uses, and what decides what each
customer server (an agent) does, over NATS. Agents run on the servers; this keeps the
records and the rules.

The panel is not part of this repository: this is the API it talks to, usable on its own.

```
Panel ──HTTPS──▶ Orchestrator ──NATS──▶ Agent (one per server)
                     │
                  SQLite
```

| Repository | |
|---|---|
| [`dooservice/agent`](https://github.com/dooservice/agent) | The agent on each server |
| [`dooservice/core`](https://github.com/dooservice/core) | SDK, models, transport and protocol shared with the agent |
| [`spica-framework/spica`](https://github.com/spica-framework/spica) | The framework it is built on |
| [`dooservice/locales`](https://github.com/dooservice/locales) | Every text a person reads, in every language (a submodule here) |

Documentation: [architecture](docs/ARCHITECTURE.md), [modules](docs/MODULES.md),
[main flows](docs/FLOW.md), [backups](docs/backups.md), [scaling](docs/SCALING.md).

---

## Running it

```bash
docker pull ghcr.io/dooservice/orchestrator:<version>
```

Production runs from [`deploy/server`](https://github.com/dooservice/deploy):
`scripts/deploy.sh X.Y.Z` copies the database, deploys and rolls back if it does not get
ready.

---

## Configuration

The server reads a TOML file named by `DOOSERVICE_CONFIG` (default: `data/config.toml`).
Spica reads its sections; every other one belongs to the module that declares it,
in `modules/<module>/config.py`, and a section no module declares stops the server.

```toml
[session]                      # Spica: the only required section
secret = "<random 32+ characters>"
cookie_secure = true

[server]                       # Spica
public_url = "https://api.example.com"
frontend_url = "https://app.example.com"

[database]                     # Spica
url = "sqlite:///data/orch.db"

[cors]                         # Spica
origins = ["https://app.example.com"]

[keys]                         # the master key: stored credentials and Connect
master = "<32 random bytes in base64>"

[nats]                         # nats_identity
url = "nats://nats:4222"
ws_url = "wss://nats.example.com"
creds_path = "/data/orchestrator.creds"
```

| Section | Module | |
|---|---|---|
| `nats` | nats_identity | the bus and the signing key of every NATS identity |
| `brand`, `email` | notifications | the product name in mails, and the SMTP server |
| `auth` | identity | Google and GitHub sign-in |
| `github` | github | the GitHub App and its webhook secret |
| `platform_domain` | domains | the platform's domain and its DNS credentials |
| `platform_storage` | storage | where backups are kept off the servers |
| `provisioning` | provisioning | servers ordered from the panel |
| `agents` | agents | the signed agent releases |
| `network` | identity | the header the edge sets with the caller's address |

Every key has a default except `session.secret`; an unknown key inside a section is
refused as well.

---

## Development

Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
git clone --recurse-submodules git@github.com:dooservice/orchestrator.git
cd orchestrator
uv sync
make check        # lint, format, types and tests: what CI runs
```

## Release

```bash
# 1. Add a ## [X.Y.Z] entry to CHANGELOG.md
make bump VERSION=X.Y.Z
```

`make bump` refuses a dirty tree or unpushed commits, tags `X.Y.Z` and pushes; CI builds
the binary and pushes `ghcr.io/dooservice/orchestrator:X.Y.Z`.

To move to another core release, change the `tag` of every `dooservice-*` entry in
`[tool.uv.sources]`, then `uv lock` and `make check`.

## License

Copyright (C) 2024-2026 Dooservice.

Licensed under the [GNU Affero General Public License v3.0 or later](LICENSE)
(`AGPL-3.0-or-later`). You may use, study, change and share it. If you run a changed
version as a service that others reach over a network, you must offer them its source
under the same license.

"Dooservice" and its logo are trademarks and are not covered by the license: see
[TRADEMARK.md](TRADEMARK.md). Contributions require the [Contributor License Agreement](CLA.md).
