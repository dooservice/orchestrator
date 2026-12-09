from __future__ import annotations

from dooservice_kernel.errors import NotFoundError


class AlertRecipientNotFoundError(NotFoundError):
    code = "alert_recipient_not_found"
