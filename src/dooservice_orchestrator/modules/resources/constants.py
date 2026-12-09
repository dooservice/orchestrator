from __future__ import annotations

from datetime import timedelta

#: Over a year, so a year-on-year comparison still has both ends.
DAILY_USAGE_KEPT_DAYS = 400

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

#: PostgreSQL's cache, as the agent sizes it: a quarter of the machine, up to 16 GB.
POSTGRES_MEMORY_SHARE = 0.25
POSTGRES_MEMORY_MAX_GB = 16.0
