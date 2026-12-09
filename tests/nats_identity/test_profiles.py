"""The permission profiles are the security boundary; assert their edges."""

from __future__ import annotations

from dooservice_orchestrator.modules.nats_identity import profiles


def test_an_agent_hears_only_what_is_addressed_to_it() -> None:
    allowed = profiles.NatsProfiles.agent("agent-7")["sub"]["allow"]

    assert allowed == [
        "_INBOX_agent_agent-7.>",
        "console.agent-7.*.ctl",
        "console.agent-7.*.in",
        "jobs.agent.agent-7",
        "query.agent.agent-7",
    ]


def test_no_agent_can_reach_a_shared_queue() -> None:
    """Every server belongs to one customer, so nothing here may listen by region:
    a region queue carries every tenant's jobs."""
    permissions = profiles.NatsProfiles.agent("agent-7")

    assert not any("region" in subject for subject in permissions["sub"]["allow"])
    assert not any("workers-" in subject for subject in permissions["pub"]["allow"])


def test_an_agent_can_only_publish_its_own_heartbeat() -> None:
    allowed = profiles.NatsProfiles.agent("agent-7")["pub"]["allow"]

    assert "agents.agent-7.heartbeat" in allowed
    assert "agents.>" not in allowed


def test_an_agent_creates_its_consumer_only_over_its_own_jobs() -> None:
    """The server refuses a create whose filter is not the one in the subject; any grant
    that leaves the filter out of the subject would let it consume another agent's jobs."""
    allowed = profiles.NatsProfiles.agent("agent-7")["pub"]["allow"]
    consumer_api = sorted(subject for subject in allowed if subject.startswith("$JS.API.CONSUMER."))

    assert consumer_api == [
        "$JS.API.CONSUMER.CREATE.JOBS.agent-agent-7.jobs.agent.agent-7",
        "$JS.API.CONSUMER.INFO.JOBS.agent-agent-7",
    ]
    assert not any(subject == "$JS.API.>" for subject in allowed)


def test_an_agent_without_its_own_key_keeps_its_older_consumer_grants() -> None:
    allowed = profiles.NatsProfiles.agent("agent-7", own_key=False)["pub"]["allow"]

    assert "$JS.API.CONSUMER.DURABLE.CREATE.JOBS.agent-agent-7" in allowed


def test_an_agent_replies_without_holding_every_inbox() -> None:
    permissions = profiles.NatsProfiles.agent("agent-7")

    assert permissions["resp"] == {"max": 1}
    assert "_INBOX.>" not in permissions["pub"]["allow"]


def test_each_agent_gets_its_own_inbox_prefix() -> None:
    assert profiles.NatsProfiles.inbox_prefix_for("agent-7") == "_INBOX_agent_agent-7"


def test_a_browser_sees_one_job_and_says_nothing() -> None:
    permissions = profiles.NatsProfiles.browser("job-123")

    assert permissions["sub"]["allow"] == ["results.job-123.>"]
    assert permissions["pub"]["deny"] == [">"]


def test_an_agent_carries_consoles_on_its_own_subjects_only() -> None:
    """One grant covers every session on this server and none on any other."""
    permissions = profiles.NatsProfiles.agent("agent-7")
    console_grants = [
        subject
        for subject in permissions["sub"]["allow"] + permissions["pub"]["allow"]
        if subject.startswith("console.")
    ]

    assert sorted(console_grants) == [
        "console.agent-7.*.ctl",
        "console.agent-7.*.evt",
        "console.agent-7.*.in",
        "console.agent-7.*.out",
    ]


def test_a_console_page_reaches_one_session_and_nothing_else() -> None:
    permissions = profiles.NatsProfiles.console("agent-7", "s1")

    assert permissions["pub"]["allow"] == ["console.agent-7.s1.in", "console.agent-7.s1.ctl"]
    assert permissions["sub"]["allow"] == ["console.agent-7.s1.out", "console.agent-7.s1.evt"]


def test_a_console_page_cannot_flood_the_agent() -> None:
    """A keystroke or a resize is tiny, and a terminal needs two subscriptions."""
    permissions = profiles.NatsProfiles.console("agent-7", "s1")

    assert permissions["payload"] == 64 * 1024
    assert permissions["subs"] == 2


def test_the_orchestrator_hears_how_sessions_end() -> None:
    assert "console.*.*.evt" in profiles.NatsProfiles.orchestrator()["sub"]["allow"]


def test_nothing_is_granted_on_the_subjects_of_the_retired_ai_work() -> None:
    """Three attempts at the same feature are gone; their subjects went with them.

    A grant left behind is access nothing uses and nobody remembers giving, which is the
    kind that survives a rewrite and outlives the reason it existed.
    """
    grants = (
        profiles.NatsProfiles.agent("agent-7")["sub"]["allow"]
        + profiles.NatsProfiles.agent("agent-7")["pub"]["allow"]
        + profiles.NatsProfiles.orchestrator()["sub"]["allow"]
        + profiles.NatsProfiles.orchestrator()["pub"]["allow"]
    )

    assert not any(subject.startswith(("ai.", "case.")) for subject in grants)


def test_an_agent_publishes_only_its_own_results_and_acks_only_its_consumer() -> None:
    """Another agent's results, and another consumer's deliveries, are out of reach."""
    allowed = profiles.NatsProfiles.agent("agent-7")["pub"]["allow"]

    assert "results.*.agent-7.>" in allowed
    assert "results.>" not in allowed
    assert "$JS.ACK.JOBS.agent-agent-7.>" in allowed
    assert "$JS.ACK.>" not in allowed


def test_no_agent_publishes_on_every_result() -> None:
    for own_key in (True, False):
        assert "results.>" not in profiles.NatsProfiles.agent("agent-7", own_key)["pub"]["allow"]


def test_the_orchestrator_writes_a_kv_bucket_only_when_replicas_need_it() -> None:
    assert not any(subject.startswith("$KV.") for subject in profiles.NatsProfiles.orchestrator()["pub"]["allow"])
    assert "$KV.dooservice-leader.>" in profiles.NatsProfiles.orchestrator(["dooservice-leader"])["pub"]["allow"]
