from __future__ import annotations

from dooservice_kernel.migrations import Baseline, Squash
from dooservice_kernel.profile import Profile

#: Prefix of every module's routes; root routers such as webhooks sit outside it.
API_PREFIX = "/api/v2"
#: What the kernel builds this application as: title, routes, OAuth state cookie and migrations.
ORCHESTRATOR = Profile(
    title="dooservice orchestrator",
    api_prefix=API_PREFIX,
    state_cookie="dooservice_oauth_state",
    migrations="dooservice_orchestrator.database.migrations",
    baseline=Baseline(migration="0001_initial", sentinel_table="users"),
    squash=Squash(through="0137_requests_per_instance"),
)

#: The environment variable holding the configuration file's path.
CONFIG_ENV_VAR = "DOOSERVICE_CONFIG"

#: Routes a monitor polls; their successful answers are left out of the access log.
QUIET_PATH_PREFIX = "/health/"
#: Loggers that report every outgoing request at INFO; only their warnings are kept.
CHATTY_LOGGERS = ("httpx",)
#: A request whose answer takes this long to start is logged with its duration.
SLOW_REQUEST_SECONDS = 1.0
