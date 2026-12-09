from __future__ import annotations

from mcp.types import ToolAnnotations

#: A tool that only reads what the panel shows; none reaches outside Dooservice.
READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
#: A tool that starts a job in development or staging, or a backup, and takes nothing away.
WORKS = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
#: A tool that stops or takes away what runs in development or staging.
ENDS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)
