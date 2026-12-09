from __future__ import annotations

from string import hexdigits

#: The random suffix of a development name is lowercase hex.
HEX_DIGITS = frozenset(hexdigits.lower())

#: Projects are checked against their servers once a day.
RECONCILE_EVERY_SECONDS = 86400
#: Delayed so a restart does not begin with reconciling.
FIRST_RECONCILE_AFTER_SECONDS = 600

#: A new project's production is backed up automatically until someone turns it off.
DEFAULT_AUTO_BACKUP_ENABLED = True
