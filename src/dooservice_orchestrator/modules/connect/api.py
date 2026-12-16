"""What other modules use of Connect: signing for an environment's Odoo with the platform's key."""

from __future__ import annotations

from .keys import ConnectKeys
from .signing import OdooSigning

__all__ = ["ConnectKeys", "OdooSigning"]
