from __future__ import annotations

#: Bytes in the platform's master key.
MASTER_KEY_BYTES = 32

#: Mixed into every stored credential's key; never changes, or nothing stored could be read.
TOKEN_PURPOSE = b"dooservice-token"
