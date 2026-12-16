"""An Odoo log's errors, grouped by what they say, with the latest traceback of each.

An Odoo log line reads `2026-12-16 06:00:00,123 7 ERROR db odoo.addons.sale: message`; the lines
after one that do not start with a date are its traceback.
"""

from __future__ import annotations

from collections.abc import Sequence

import msgspec

from .constants import LOG_ERROR_GROUPS, LOG_ERROR_LEVELS, LOG_MESSAGE_CHARS, LOG_TRACEBACK_LINES


class LogError(msgspec.Struct):
    level: str
    logger: str
    message: str
    count: int
    first_at: str
    last_at: str
    traceback: list[str] = msgspec.field(default_factory=list)


class LogErrors:
    def grouped(self, lines: Sequence[str]) -> list[LogError]:
        """The most frequent first."""
        found: dict[tuple[str, str], LogError] = {}
        current: LogError | None = None
        for line in lines:
            if not self.starts_entry(line):
                if current is not None and len(current.traceback) < LOG_TRACEBACK_LINES:
                    current.traceback.append(line)
                continue
            current = self.error_of(line, found)
        ranked = sorted(found.values(), key=lambda error: error.count, reverse=True)
        return ranked[:LOG_ERROR_GROUPS]

    def error_of(self, line: str, found: dict[tuple[str, str], LogError]) -> LogError | None:
        """The group the line counts in, its traceback started afresh; None for a line that is no error."""
        parts = line.split(" ", 5)
        if len(parts) < 6 or parts[3] not in LOG_ERROR_LEVELS:
            return None
        logger, _, message = parts[5].partition(": ")
        message = message[:LOG_MESSAGE_CHARS]
        at = f"{parts[0]} {parts[1]}"
        error = found.get((logger, message))
        if error is None:
            error = found[(logger, message)] = LogError(parts[3], logger, message, 0, at, at)
        error.count += 1
        error.last_at = at
        error.traceback = []
        return error

    @staticmethod
    def starts_entry(line: str) -> bool:
        """A date first: four digits and a dash."""
        return len(line) > 10 and line[:4].isdigit() and line[4] == "-"
