from __future__ import annotations

#: How often backups started for production consoles are checked, in case the news of one
#: settling was missed; it normally arrives as the job settles.
SWEEP_SECONDS = 120

#: Written on the backup a production console starts on opening.
BACKUP_DESCRIPTION = "Before a console on production"

#: Most recent pull requests shown for an environment.
PULL_REQUESTS_LISTED = 20

#: A session's error is cut to this length before it is stored.
CONSOLE_ERROR_CHARACTERS = 2000
