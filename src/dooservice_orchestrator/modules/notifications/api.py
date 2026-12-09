"""What other modules use to write to people: the mailer, its templates and the brand."""

from __future__ import annotations

from .config import BrandConfig
from .mailer import Mailer
from .templates import EmailTemplates

__all__ = [
    "BrandConfig",
    "EmailTemplates",
    "Mailer",
]
