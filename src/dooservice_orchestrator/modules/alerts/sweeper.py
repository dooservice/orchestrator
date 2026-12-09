"""On a timer rather than per heartbeat: a server that stopped reporting sends nothing to react to."""

from __future__ import annotations

from dooservice_kernel.periodic import Periodic

from .constants import ALERT_SWEEP_INTERVAL_SECONDS
from .service import AlertService


class AlertSweeper(Periodic):
    def __init__(self, alerts: AlertService) -> None:
        self.alerts = alerts
        every = ALERT_SWEEP_INTERVAL_SECONDS
        super().__init__("alert sweep", self.alerts.sweep, every=every, first_after=every)
