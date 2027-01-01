from __future__ import annotations

from spica.errors.errors import NotFoundError


class AlertRecipientNotFoundError(NotFoundError):
    code = "alert_recipient_not_found"
