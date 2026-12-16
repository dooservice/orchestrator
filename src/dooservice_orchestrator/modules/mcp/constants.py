from __future__ import annotations

from dooservice_protocol import FailureCode

#: The one OAuth scope of phase 1: reading what the panel shows.
SCOPE_READ = "read"
#: The scopes a client may ask for, and the one it gets when it asks for none.
VALID_SCOPES = (SCOPE_READ,)
DEFAULT_SCOPES = (SCOPE_READ,)

#: How long an access token works: short, as the refresh token renews it.
ACCESS_TOKEN_SECONDS = 3600
#: How long a refresh token works without being used.
REFRESH_TOKEN_SECONDS = 30 * 24 * 3600
#: How long an authorization code waits to be exchanged, as OAuth recommends.
CODE_SECONDS = 300
#: How long a request waits for the person on the panel's consent page.
REQUEST_SECONDS = 600

#: Random bytes of every token, code and request id.
SECRET_BYTES = 32
#: What a token starts with, so a leaked one is recognised as Dooservice's.
ACCESS_PREFIX = "dsa_"
REFRESH_PREFIX = "dsr_"

#: Calls a grant may make in a window, counted by every replica alike.
CALLS_PER_WINDOW = 60
CALL_WINDOW_SECONDS = 60

#: The most log lines one call reads, and the default.
MAX_LOG_LINES = 2000
DEFAULT_LOG_LINES = 200
#: The records an Odoo read returns when no limit is asked for, and the most it returns.
DEFAULT_ODOO_ROWS = 80
MAX_ODOO_ROWS = 500

#: How long a workspace an agent opened is kept before it is taken away.
WORKSPACE_SECONDS = 7 * 24 * 3600
#: What a workspace's branch is called, as the server's agent names it.
WORKSPACE_BRANCH = "dooservice/agent-{workspace}"
WORKSPACE_BRANCH_ID_LENGTH = 8

#: The log lines a failure is explained from, the useful ones kept, and those kept around each.
FAILURE_LOG_LINES = 600
FAILURE_EXCERPT_LINES = 150
FAILURE_CONTEXT_LINES = 3
#: What marks a line of Odoo's log worth reading when something failed.
FAILURE_MARKS = (" ERROR ", " CRITICAL ", "Traceback (most recent call last)", "Error:", "Exception:")
#: The most commits a failed deployment is shown to have brought.
FAILURE_COMMITS = 30

#: The most backups one call lists.
MAX_BACKUPS = 50

#: Jobs that change something an organization's agents may have running at once.
MAX_JOBS_AT_ONCE = 5
#: How long a job an agent sent is remembered: longer than any clone lives or any job runs.
JOB_RECORD_SECONDS = 7 * 24 * 3600

#: How long a proposal on production waits for a person.
PROPOSAL_SECONDS = 24 * 3600
#: The longest reason an agent gives for a proposal.
MAX_REASON = 1000
#: The panel page where a person decides a proposal.
PROPOSAL_PATH = "/mcp/proposals/{proposal_id}"

#: The panel page that asks the person for consent.
CONSENT_PATH = "/oauth/authorize"
#: Where the MCP endpoint answers on its host.
MCP_PATH = "/mcp"

#: How often expired requests, codes and tokens are pruned.
PRUNE_SECONDS = 3600

#: Bytes in a megabyte, as memory is counted.
MEGABYTE = 1024 * 1024
#: How long the server has to read a database's statistics.
#: The heaviest tables shown beside the slow statements.

#: What a server answers when there is nothing left to take away: the workspace is gone.
WORKSPACE_ALREADY_GONE = frozenset(
    {FailureCode.WORKSPACE_NOT_FOUND, FailureCode.ENVIRONMENT_NOT_FOUND, FailureCode.PROJECT_NOT_FOUND}
)

#: How long a person's Odoo user stays authorized before they authorize it again.
ODOO_AUTHORIZATION_SECONDS = 30 * 24 * 3600
#: How long an authorization link waits for the person to accept it in Odoo.
ODOO_AUTHORIZATION_PENDING_SECONDS = 600
#: What Odoo answers when the user it was asked to act as may not any more.
ODOO_NOT_AUTHORIZED = "not_authorized"
#: Where the short authorization link points, on the orchestrator's own address.
AUTHORIZE_LINK_PATH = "/api/v2/mcp/odoo-authorize/{request}"
#: The words of Odoo's authorization page, from the person's language.
AUTHORIZE_TEXTS = ("title", "body", "allow", "cancel", "done", "refused")

#: Log lines `log_errors` reads, the most distinct errors it returns, and the traceback lines kept of each.
LOG_ERRORS_LINES = 2000
LOG_ERROR_GROUPS = 20
LOG_TRACEBACK_LINES = 30
#: Odoo's levels a log line is an error at.
LOG_ERROR_LEVELS = frozenset({"ERROR", "CRITICAL"})
#: Each error's message is grouped on this many characters of it.
LOG_MESSAGE_CHARS = 200
