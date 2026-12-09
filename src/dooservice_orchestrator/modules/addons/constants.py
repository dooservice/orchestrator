from __future__ import annotations

from dooservice_protocol.jobs import JobKind

#: How long a server has to make, show or drop a deploy key.
KEY_SETUP_TIMEOUT_SECONDS = 60
#: How long GitHub's answer on whether a repository is private and administered is trusted.
FACTS_REMEMBERED_SECONDS = 3600

#: The job that brings an environment's code, submodules included.
DEPLOY = str(JobKind.GIT_PULL)
#: Jobs that change an environment's code; while one runs, another is refused.
BUSY_KINDS = [DEPLOY, str(JobKind.SUBMODULE_SYNC)]
