from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dooservice_transport.errors import AgentError
import nats.errors

from dooservice_orchestrator.modules.bus.errors import BusDisconnectedError

#: How long the server has to stop and remove an environment before the deletion counts as failed.
DELETE_TIMEOUT_SECONDS = 60

#: Beyond a server's cores, workers only add context switching.
MAX_WORKERS = 32

#: Development and staging copies run Odoo threaded, so they reserve no worker memory.
DEVELOPMENT_WORKERS = 0

#: How long a temporary copy lives before the sweep removes it.
TEMPORARY_FOR = timedelta(hours=24)

#: How long an expired copy's address keeps saying so before its name leaves the zone.
EXPIRED_ADDRESS_KEPT_FOR = timedelta(days=7)

#: How often expired temporary copies are looked for.
SWEEP_SECONDS = 300

#: How long a page waits for the server's own listing before showing the one kept here.
LIVE_LISTING_TIMEOUT_SECONDS = 8

#: What a server that is off, slow or failing raises when asked; a list then shows what is kept instead.
AGENT_UNREACHABLE = (AgentError, nats.errors.Error, TimeoutError, BusDisconnectedError)

#: Backups shown per page when the panel does not say.
BACKUP_PAGE = 30
#: The most backups one page may ask for.
BACKUP_MAX_PAGE = 200
#: When a backup an agent did not date was taken, for sorting: after every dated one.
UNDATED = datetime.min.replace(tzinfo=UTC)

#: Seconds a summary a server gave is reused before asking again.
SUMMARY_KEPT_SECONDS = 60
#: How long a server has to answer for a summary; the list shows none rather than waiting.
SUMMARY_ASK_TIMEOUT_SECONDS = 8
#: Seconds a summary a server failed to give is remembered as missing.
SUMMARY_FAILED_KEPT_SECONDS = 30
#: Servers asked for summaries at once, so a long project list does not flood the bus.
SUMMARY_CONCURRENCY = 8

#: The stretch an environment's restarts are counted over for the panel.
LOAD_RESTARTS_WINDOW = timedelta(hours=1)

#: What a listing rewrites of each environment it names.
SNAPSHOT_FIELDS = ("project_id", "agent_id", "name", "mode", "runtime_state", "listing", "refreshed_at")
