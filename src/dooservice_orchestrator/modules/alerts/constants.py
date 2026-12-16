from __future__ import annotations

from datetime import timedelta

from dooservice_protocol import EnvironmentState

#: A day of backups plus two hours of slack before a missing off-site copy is mailed.
OFFSITE_LATE_AFTER = timedelta(hours=26)
#: Stored backups growing by more than a fifth in a week are mailed as growing.
GROWTH_RATIO = 1.2
#: And by more than a gigabyte, so a small environment doubling stays quiet.
GROWTH_MIN_BYTES = 1024**3

#: Silence before mailing that a server is down, so one late heartbeat never mails anybody.
AGENT_DOWN_AFTER_SECONDS = 300
#: Container up but Odoo answering errors (database or modules broken).
FAILING_STATE = "failing"
#: Stopped on purpose from the panel: not down; a crashed Odoo shows up as failing instead.
STOPPED_STATE = EnvironmentState.STOPPED
#: Down states besides failing; a provisioning environment is left alone.
DOWN_STATES = frozenset({EnvironmentState.FAILED})
#: A container Docker has stopped, or never started, while the environment should run. One
#: restarting is left to `environment_unstable`, which counts its restarts.
DOWN_CONTAINER_STATUSES = frozenset({"exited", "dead", "created"})
#: How long such a container must stay so before it is mailed: renewing an environment stops
#: and replaces its container, and a heartbeat can land in between.
CONTAINER_DOWN_SETTLED = timedelta(minutes=5)
#: The stretch a production container's restarts are counted over.
UNSTABLE_WINDOW = timedelta(hours=1)
#: Restarts within the window that make a crash loop; a single kill for memory is enough.
UNSTABLE_RESTARTS = 3
#: Memory or CPU in use, in percent, that slows every instance on the server when it lasts.
BUSY_PERCENT = 90.0
#: How long it must last: every point of the server's history over this stretch above it.
BUSY_FOR = timedelta(minutes=15)
#: Points needed over that stretch, so a server just added is not judged on one.
BUSY_MIN_POINTS = 3
#: Postgres, pgdog or Traefik down this long is mailed; a swap in a maintenance window takes seconds.
INFRASTRUCTURE_DOWN_SETTLED_SECONDS = 120
#: A failed backup must stay failed this long before mailing, so a quick retry stays quiet.
BACKUP_FAILURE_SETTLED_SECONDS = 600
#: Disk use, in percent, at which a server is warned of before it fills.
DISK_LOW_PERCENT = 90.0
#: Server errors in production's last hour that are mailed, when also `ERRORS_PERCENT` of its requests.
ERRORS_MIN = 20
ERRORS_PERCENT = 5.0
#: A production hour whose p95 is above this, over at least `SLOW_MIN_REQUESTS`, is slow for its users.
SLOW_P95_MS = 3000
SLOW_MIN_REQUESTS = 100
#: Memory in use, in percent of the container's ceiling, past which Odoo is about to be killed.
MEMORY_LIMIT_PERCENT = 90.0
#: A disk that at its last week's pace fills within this many days is warned of.
DISK_FULL_WITHIN_DAYS = 30
#: The stretch the disk's pace is taken over, and the least of it the history must cover.
DISK_TREND_FOR = timedelta(days=7)
DISK_TREND_MIN_DAYS = 2
#: Kinds that say nothing new about an instance that is down: the down alert already does.
QUIET_WHILE_DOWN = frozenset({"environment_unstable", "environment_errors", "environment_slow", "memory_at_limit"})
#: Days a published platform release may wait on a server before it is mailed as behind.
PLATFORM_BEHIND_AFTER_DAYS = 7

#: Kinds that warn instead of mailing as critical: nothing is down yet.
WARNING_KINDS = frozenset(
    {
        "agent_outdated",
        "agent_version_unknown",
        "update_failed",
        "platform_step_failed",
        "platform_behind",
        "backup_suspicious",
        "backup_growing",
        "server_busy",
        "environment_errors",
        "environment_slow",
        "memory_at_limit",
        "disk_filling",
    }
)
#: The panel's area for each kind; kinds missing here are about backups.
AREA_OF_KIND = {
    "agent_offline": "server",
    "disk_low": "server",
    "environment_down": "environment",
    "environment_unstable": "environment",
    "infrastructure_down": "server",
    "server_busy": "server",
    "disk_filling": "server",
    "environment_errors": "environment",
    "environment_slow": "environment",
    "memory_at_limit": "environment",
    "agent_outdated": "update",
    "agent_version_unknown": "update",
    "update_failed": "update",
    "platform_step_failed": "update",
    "platform_behind": "update",
}

#: The label color of an alert mail for each tone.
TONE_COLORS = {"critical": "#b91c1c", "warning": "#b45309", "resolved": "#15803d"}

#: Past alerts shown per page when the panel does not say.
HISTORY_PAGE = 50
#: The most past alerts one page may ask for.
HISTORY_MAX_PAGE = 200

#: After a problem resolves, the same problem on the same server is recorded but not mailed for this long.
ALERT_QUIET_AFTER_RESOLVED_SECONDS = 900
#: A problem must look solved this long before its alert closes: right after a restart, of
#: the agent or of the instance, its probes start over and it looks well for a few minutes,
#: and a platform step being retried is not yet a step that worked.
RECOVERY_SETTLED = timedelta(minutes=10)
#: An alert is shown at once but mailed only once it has lasted this long, so a spike that
#: passes by itself reaches nobody's inbox.
MAIL_AFTER = timedelta(minutes=10)

#: How often every server is checked for problems.
ALERT_SWEEP_INTERVAL_SECONDS = 60

#: Resolved alerts and their delivery records are pruned after this.
RESOLVED_ALERTS_KEPT_DAYS = 180

#: The weekly report goes out on Mondays from this hour, UTC, with the seven days before.
WEEKLY_REPORT_HOUR = 8
#: How often the weekly report checks whether one is due.
WEEKLY_REPORT_CHECK_SECONDS = 3600
