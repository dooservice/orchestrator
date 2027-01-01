from __future__ import annotations

from string import ascii_letters, digits

#: What a provider names a region or a size with.
CODE_CHARACTERS = frozenset(ascii_letters + digits + "-_.")
