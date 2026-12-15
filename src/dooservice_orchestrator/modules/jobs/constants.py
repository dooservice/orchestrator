from __future__ import annotations

from dooservice_protocol.jobs import JobKind

#: Jobs that bring an environment into existence; one failing leaves nothing to keep.
CREATES_ENVIRONMENT = frozenset(str(kind) for kind in (JobKind.ENV_PROVISION, JobKind.ENV_CLONE))

#: Entries per history page when the panel does not say.
HISTORY_PAGE = 50
#: The most entries one history page may ask for.
HISTORY_MAX_PAGE = 200

#: How long a finished job stays on its sender's list.
FINISHED_SHOWN_SECONDS = 600
#: How long an unfinished job keeps its environment busy, in case its result never comes.
BUSY_SECONDS = 3600
#: The lock under which a commit is sent to an environment, so two senders never queue it twice.
COMMIT_DISPATCH_LOCK = "commit-dispatch"

#: Every job result an agent publishes.
RESULTS_SUBJECT = "results.>"
#: The durable consumer, so results sent while the orchestrator was down are still read.
RESULTS_DURABLE_NAME = "orchestrator-results"
#: The pull consumer replicas share when the cluster is on: each result goes to one of them.
RESULTS_SHARED_DURABLE_NAME = "orchestrator-results-shared"
#: Results a replica takes from the shared consumer at a time; one, so a slow one is not
#: redelivered to another replica while it waits its turn behind others.
RESULTS_FETCH_BATCH = 1
#: How long a fetch from the shared consumer waits for a result before asking again.
RESULTS_FETCH_WAIT_SECONDS = 5.0
#: `results.<job>.<agent>.<state>`.
RESULT_SUBJECT_TOKENS = 4
#: Jobs whose result reports each submodule of their environment as it is on disk.
BRINGS_CODE = frozenset(
    str(kind)
    for kind in (
        JobKind.SUBMODULE_SYNC,
        JobKind.GIT_PULL,
        JobKind.ENV_PROVISION,
        JobKind.ENV_CLONE,
        JobKind.ENV_REBUILD,
    )
)

#: Why a job still pending on a server that was removed failed.
REMOVED_SERVER_ERROR = "the server was removed"
#: Why a job still pending on an environment that was deleted failed.
REMOVED_ENVIRONMENT_ERROR = "the environment was deleted"

#: Age at which the daily pruning deletes a finished job.
FINISHED_JOBS_KEPT_DAYS = 90
