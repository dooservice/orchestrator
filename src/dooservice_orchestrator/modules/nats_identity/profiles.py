"""What each kind of client may publish and subscribe to on NATS.

Servers belong to different customers, so no grant may reach another agent's subjects.
A profile is shaped like the `nats` claim's permission block and goes straight into a JWT.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from dooservice_transport.constants import CONSOLE_EVENTS, JOBS_STREAM
from dooservice_transport.subjects import Subjects

from .constants import (
    CONSOLE_MAX_PAYLOAD_BYTES,
    CONSOLE_MAX_SUBSCRIPTIONS,
    JS_LEGACY_CONSUMER_API,
    JS_OWN_CONSUMER_API,
    JS_STREAM_LOOKUP,
    KV_WRITES,
    NOTICES,
    ORG_NOTICES,
)


class NatsProfiles:
    @staticmethod
    def _consumer_api(agent_id: str, consumer: str, own_key: bool) -> list[str]:
        shapes = JS_OWN_CONSUMER_API if own_key else JS_LEGACY_CONSUMER_API
        queue = Subjects.job_inbox_agent(agent_id)
        return [shape.format(stream=JOBS_STREAM, consumer=consumer, filter=queue) for shape in shapes]

    @staticmethod
    def inbox_prefix_for(agent_id: str) -> str:
        """Its own inbox subtree: the shared `_INBOX.>` would expose every other client's replies."""
        return f"_INBOX_agent_{agent_id}"

    @staticmethod
    def agent(agent_id: str, own_key: bool = True) -> dict[str, Any]:
        """Hears only what is addressed to its id, publishes only results carrying its id and
        acknowledges only its own consumer. Without its own key it keeps the wider consumer grants."""
        consumer = f"agent-{agent_id}"
        subscribe = [
            f"jobs.agent.{agent_id}",
            f"query.agent.{agent_id}",
            f"{NatsProfiles.inbox_prefix_for(agent_id)}.>",
            *Subjects.console_agent_inputs(agent_id),
        ]
        publish = [
            Subjects.agent_results(agent_id),
            f"agents.{agent_id}.heartbeat",
            JS_STREAM_LOOKUP,
            f"$JS.ACK.{JOBS_STREAM}.{consumer}.>",
            *NatsProfiles._consumer_api(agent_id, consumer, own_key),
            *Subjects.console_agent_outputs(agent_id),
        ]

        return {
            "sub": {"allow": sorted(subscribe)},
            "pub": {"allow": sorted(publish)},
            "resp": {"max": 1},
        }

    @staticmethod
    def browser(job_id: str) -> dict[str, Any]:
        """One page watching one job, connected straight to NATS over websocket."""
        return {
            "sub": {"allow": [f"results.{job_id}.>"]},
            "pub": {"deny": [">"]},
        }

    @staticmethod
    def notices(org_ids: list[str]) -> dict[str, Any]:
        """One signed-in person's panel hearing the notices of the organizations they belong to, and nothing else."""
        return {
            "sub": {"allow": sorted(ORG_NOTICES.format(org_id=org_id) for org_id in org_ids)},
            "pub": {"deny": [">"]},
        }

    @staticmethod
    def console(agent_id: str, session_id: str) -> dict[str, Any]:
        """One page driving one terminal session; the payload and subscription limits keep a
        scripted page from flooding the agent."""
        return {
            "pub": {
                "allow": [
                    Subjects.console_in(agent_id, session_id),
                    Subjects.console_ctl(agent_id, session_id),
                ]
            },
            "sub": {
                "allow": [
                    Subjects.console_out(agent_id, session_id),
                    Subjects.console_evt(agent_id, session_id),
                ]
            },
            "payload": CONSOLE_MAX_PAYLOAD_BYTES,
            "subs": CONSOLE_MAX_SUBSCRIPTIONS,
        }

    @staticmethod
    def orchestrator(kv_buckets: Sequence[str] = ()) -> dict[str, Any]:
        """`kv_buckets` are the NATS KV buckets it writes, which replicas need for their leader lease."""
        return {
            "sub": {
                "allow": [
                    "results.>",
                    "agents.>",
                    "_INBOX.>",
                    "_R_.>",
                    CONSOLE_EVENTS,
                ]
            },
            "pub": {
                "allow": [
                    "jobs.>",
                    "query.>",
                    "$JS.API.>",
                    "$JS.ACK.>",
                    "_INBOX.>",
                    NOTICES,
                    *(KV_WRITES.format(bucket=bucket) for bucket in kv_buckets),
                ]
            },
        }
