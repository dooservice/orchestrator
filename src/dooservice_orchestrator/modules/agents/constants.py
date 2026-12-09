from __future__ import annotations

from datetime import timedelta

from dooservice_transport.protocol.server_state import ConvergenceState

#: What a shared container reports when it is up: its healthcheck passes, or it has none and runs.
INFRASTRUCTURE_UP = frozenset({"healthy", "running"})

#: Three missed heartbeats: a server quiet this long is shown offline.
AGENT_OFFLINE_AFTER_SECONDS = 90

#: Stale enrolments are looked for once a day.
SWEEP_EVERY_SECONDS = 86400

#: One row of the fleet listing the CLI prints, header included.
COLUMNS = "  {server:<26} {version:<9} {platform:<17} {state:<16} {detail}"

#: Every server's heartbeat, heard by one subscription.
HEARTBEAT_SUBJECT = "agents.*.heartbeat"

#: How often the published release manifest is fetched again.
REFRESH_INTERVAL_SECONDS = 120

#: The window a rollout's job failures and silent servers are counted in.
RECENT = timedelta(days=1)
#: The week before `RECENT`, whose failure ratio a rollout is compared with.
BASELINE = timedelta(days=7)

#: A platform the server is still taking: its update cannot be asked for again meanwhile.
BUSY_STATES = frozenset({ConvergenceState.DOWNLOADING, ConvergenceState.APPLYING})

#: A day to run the installer with the token before it has to be issued again.
ENROLLMENT_TOKEN_TTL_SECONDS = 86400
#: How long an enrolment may go without a heartbeat before it is written off.
STALE_AFTER = timedelta(hours=24)
#: Outlives any NATS identity issued to a removed server, so its id cannot be reused meanwhile.
RETIRED_ID_HELD = timedelta(days=31)

#: How long a server has to confirm the update settings it was sent.
DELIVERY_TIMEOUT_SECONDS = 15
#: Spacing between attempts to send one server settings it has not taken yet.
RETRY_SECONDS = 600

#: An update asked within this long is taken as still under way, so it is not asked again.
UPDATE_SETTLES_SECONDS = 600

#: Length of the legacy capabilities column; the full list has its own column.
CAPABILITIES_COLUMN_LENGTH = 255

#: A server's load is written down at most this often: a day is 288 points.
METRICS_EVERY_SECONDS = 300
#: And kept this long, for the server page's charts.
METRICS_KEPT_DAYS = 30
#: The most hours of history one request may ask for.
METRICS_MAX_HOURS = 24 * METRICS_KEPT_DAYS
