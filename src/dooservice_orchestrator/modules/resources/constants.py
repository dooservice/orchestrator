from __future__ import annotations

from datetime import timedelta

#: Over a year, so a year-on-year comparison still has both ends.
DAILY_USAGE_KEPT_DAYS = 400

#: The fields of a day's usage row; the day keeps the last of each.
DAILY_FIELDS = (
    "org_id",
    "agent_id",
    "project_id",
    "environment_name",
    "mode",
    "workers",
    "db_bytes",
    "filestore_bytes",
    "backup_local_bytes",
    "backup_remote_bytes",
)
#: A day's row unchanged since it was written is written again only after this long.
DAILY_REWRITE_SECONDS = 900

#: An environment's load hour by hour is kept a month; the days keep it after that.
HOURLY_USAGE_KEPT_DAYS = 30
#: What a heartbeat updates in its hour's row.
HOURLY_FIELDS = (
    "samples",
    "requests",
    "server_errors",
    "p95_ms",
    "memory_sum_bytes",
    "memory_peak_bytes",
    "memory_limit_bytes",
    "cpu_sum",
    "cpu_peak",
    "restarts",
    "out_of_memory",
    "db_bytes",
    "filestore_bytes",
)
#: How often the days take in their hours.
DAY_ROLLUP_SECONDS = 900
#: How far back an environment's load chart reaches, and whether it reads hours or days.
LOAD_PERIODS = {
    "day": (timedelta(days=1), True),
    "week": (timedelta(days=7), True),
    "month": (timedelta(days=30), True),
    "year": (timedelta(days=365), False),
}

#: A container's restarts are kept this long; alerts read the last hour of them.
RESTARTS_KEPT_DAYS = 7

#: Days of usage history a project's chart shows when the panel does not say.
USAGE_HISTORY_DAYS = 90

#: Usage figures are reported in decimal gigabytes, as disk sizes are given.
BYTES_PER_GB = 1_000_000_000
#: Memory figures are binary: the agent reports megabytes of RAM.
MB_PER_GB = 1024
#: Room held for a requested environment until the server reports it; a creation that never
#: arrives frees it after this.
RESERVATION_TTL = timedelta(minutes=15)
#: The database lock that orders the fit check and the hold of one server's room.
CAPACITY_LOCK = "capacity"

#: Production worker counts a project may choose, each double the last.
WORKER_TIERS = (1, 2, 4, 8)
#: Workers of a project created without saying.
DEFAULT_WORKERS = 1

#: PostgreSQL's shared buffers, as the agent sizes them: a quarter of the machine, up to 16 GB.
POSTGRES_MEMORY_SHARE = 0.25
POSTGRES_MEMORY_MAX_GB = 16.0
#: Kept for the system, Docker, the proxy and the agent: a share of the machine, at least 1 GB.
SYSTEM_MEMORY_SHARE = 0.05
SYSTEM_MEMORY_MIN_GB = 1.0
#: The share of a process's recycling size an Odoo is guaranteed: what it uses at work, measured
#: at 0.3 to 1.1 GB for two workers against a 3 GB ceiling.
ODOO_GUARANTEED_SHARE = 0.5
