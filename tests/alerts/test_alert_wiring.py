"""The alert sweep of the running application sees the backups.

24.56.0 moved the backups' health to a typed port and the alerts module kept looking
for it on `app.state` by name. It found nothing, so no backup problem existed on any
server, and every open restore test was closed and mailed as resolved.
"""

from __future__ import annotations

from fastapi import FastAPI

from dooservice_orchestrator.modules.alerts.sweeper import AlertSweeper
from dooservice_orchestrator.modules.cluster.api import LeaderOnly


async def test_the_sweep_is_given_the_backups_health(app: FastAPI) -> None:
    held = [listener for listener in app.state.registry.listeners(app) if isinstance(listener, LeaderOnly)]
    sweepers = [listener.periodic for listener in held if isinstance(listener.periodic, AlertSweeper)]

    assert len(sweepers) == 1
    assert sweepers[0].alerts.backups is not None
