from __future__ import annotations

from string import ascii_lowercase, digits

#: What a cloud server's hostname may hold; anything else becomes a hyphen.
HOSTNAME_CHARACTERS = frozenset(ascii_lowercase + digits + "-")

#: Trailing characters of a cloud token kept to tell tokens apart without storing them.
HINT_LENGTH = 4
