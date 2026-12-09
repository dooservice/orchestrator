from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

from dooservice_orchestrator.modules.alerts.domain import AlertKind


class Component(StrEnum):
    SERVER = "server"
    ENVIRONMENTS = "environments"
    BACKUPS = "backups"


class Level(StrEnum):
    """Ordered best to worst; a day, a component and the page each take the worst level seen."""

    OPERATIONAL = "operational"
    MAINTENANCE = "maintenance"
    DEGRADED = "degraded"
    PARTIAL_OUTAGE = "partial_outage"
    MAJOR_OUTAGE = "major_outage"


#: Best to worst, so the worst of several levels is the one with the highest index.
LEVEL_ORDER = tuple(Level)

#: The only alert kinds a public page reads; nothing else of a server is shown.
COMPONENT_KINDS = {
    AlertKind.AGENT_OFFLINE: Component.SERVER,
    AlertKind.ENVIRONMENT_DOWN: Component.ENVIRONMENTS,
    AlertKind.BACKUP_FAILED: Component.BACKUPS,
}

#: How each component is named on the public page.
COMPONENT_NAMES = {
    Component.SERVER: "Server",
    Component.ENVIRONMENTS: "Odoo environments",
    Component.BACKUPS: "Backups",
}

#: Public incident titles: never name a project, environment or backup.
INCIDENT_TITLES = {
    Component.SERVER: "Server not responding",
    Component.ENVIRONMENTS: "An Odoo environment was not responding",
    Component.BACKUPS: "A scheduled backup failed",
}

#: A component's level while its problem is open.
OPEN_LEVELS = {
    Component.SERVER: Level.MAJOR_OUTAGE,
    Component.ENVIRONMENTS: Level.PARTIAL_OUTAGE,
    Component.BACKUPS: Level.DEGRADED,
}

#: A day's level when the problem lasted less than `MAJOR_DAY_SECONDS`.
MINOR_LEVELS = {
    Component.SERVER: Level.PARTIAL_OUTAGE,
    Component.ENVIRONMENTS: Level.DEGRADED,
    Component.BACKUPS: Level.DEGRADED,
}

#: Down this long within a day, a component's day shows its open level instead of the minor one.
MAJOR_DAY_SECONDS = 30 * 60

#: Days drawn on each component's bar.
HISTORY_DAYS = 90
#: Days of past incidents listed under the bars.
INCIDENT_DAYS = 14
#: How far back outages are read for a page.
HISTORY = timedelta(days=HISTORY_DAYS)
#: One bar of the history.
DAY = timedelta(days=1)

#: Random bytes in a page's public address: twelve characters nobody can guess.
SLUG_BYTES = 9
#: A page title is cut to this, the length of a label elsewhere in the panel.
MAX_TITLE_LENGTH = 80

#: Used instead of the machine's name, which is not public.
DEFAULT_TITLE = "Server status"
