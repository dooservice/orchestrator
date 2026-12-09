from __future__ import annotations

#: The `prev_hash` of the first entry: no entry came before it.
GENESIS_HASH = "0" * 64
#: How many times an entry is retried when another writer took its sequence first.
APPEND_ATTEMPTS = 5
#: The database lock every append to the chain takes.
CHAIN_LOCK = "audit-chain"
#: Entries read at a time when the chain is walked.
WALK_BATCH = 1000
#: How often the head of the chain is anchored.
ANCHOR_EVERY_SECONDS = 3600
#: Wait after boot before the first anchor, so it does not run on top of the start.
ANCHOR_FIRST_AFTER_SECONDS = 300
#: Where anchors live in every platform bucket; never under an organization's prefix.
ANCHOR_PREFIX = "audit-anchors/"
#: The extension of an anchor object.
ANCHOR_SUFFIX = ".json"
#: Zero-padded width of the sequence in an anchor's key, so listings sort in order.
ANCHOR_KEY_DIGITS = 12
#: Entries a page of the panel's listing holds when it does not ask.
PAGE_SIZE = 50
#: The most entries one page may hold.
PAGE_SIZE_MAX = 100
#: An entry whose number does not follow the previous one: something was removed.
PROBLEM_MISSING_ENTRY = "missing_entry"
#: An entry that does not name the hash of the one before it.
PROBLEM_LINK_MISMATCH = "link_mismatch"
#: An entry whose contents no longer give its own hash.
PROBLEM_ENTRY_ALTERED = "entry_altered"
#: An anchor for a sequence the chain does not reach: entries were cut off the end.
PROBLEM_BEYOND_HEAD = "beyond_head"
#: An anchor whose hash is not the chain's at that sequence.
PROBLEM_HEAD_MISMATCH = "head_mismatch"
#: An anchor object that could not be read or decoded.
PROBLEM_UNREADABLE = "unreadable"
#: Where an anchor was found: the orchestrator's own database.
SOURCE_DATABASE = "database"
