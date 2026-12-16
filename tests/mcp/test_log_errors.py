"""An Odoo log's errors, grouped by what they say: the same failure a hundred times is one line
with its count, not a hundred lines that push the rest out."""

from __future__ import annotations

from dooservice_orchestrator.modules.mcp.log_errors import LogErrors

LOG = """2026-12-16 06:00:00,100 7 INFO shop odoo.modules.loading: 120 modules loaded
2026-12-16 06:01:00,100 7 ERROR shop odoo.http: Exception during request handling.
Traceback (most recent call last):
  File "/odoo/http.py", line 1, in dispatch
ZeroDivisionError: division by zero
2026-12-16 06:02:00,100 7 WARNING shop odoo.models: slow read
2026-12-16 06:03:00,100 7 ERROR shop odoo.http: Exception during request handling.
Traceback (most recent call last):
KeyError: 'partner_id'
2026-12-16 06:04:00,100 7 CRITICAL shop odoo.service.server: Failed to initialize database `shop`."""


def test_errors_are_grouped_with_their_count_times_and_latest_traceback() -> None:
    errors = LogErrors().grouped(LOG.splitlines())

    assert [(error.logger, error.count) for error in errors] == [("odoo.http", 2), ("odoo.service.server", 1)]
    http = errors[0]
    assert (http.first_at, http.last_at) == ("2026-12-16 06:01:00,100", "2026-12-16 06:03:00,100")
    assert http.traceback == ["Traceback (most recent call last):", "KeyError: 'partner_id'"]
