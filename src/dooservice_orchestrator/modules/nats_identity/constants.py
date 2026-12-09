from __future__ import annotations

#: Far above any JWT this orchestrator signs.
AGENT_CREDENTIAL_MAX_LENGTH = 8192
#: A user public key is 56 characters.
NATS_PUBLIC_KEY_MAX_LENGTH = 64

#: Entropy of a fresh user nkey seed, as ed25519 takes it.
USER_SEED_BYTES = 32
#: The header of every NATS JWT this orchestrator signs.
JWT_HEADER = {"typ": "JWT", "alg": "ed25519-nkey"}

#: Lets an agent find the JOBS stream by subject before binding its consumer.
JS_STREAM_LOOKUP = "$JS.API.STREAM.NAMES"
#: What writing the keys of one NATS KV bucket publishes to.
KV_WRITES = "$KV.{bucket}.>"
#: Largest console message a browser may publish: keystrokes and pastes, never files.
CONSOLE_MAX_PAYLOAD_BYTES = 64 * 1024
#: A console session's browser hears only its output and its events.
CONSOLE_MAX_SUBSCRIPTIONS = 2
#: Create only over the agent's own subject: the server refuses a filter that differs from it.
JS_OWN_CONSUMER_API = (
    "$JS.API.CONSUMER.INFO.{stream}.{consumer}",
    "$JS.API.CONSUMER.CREATE.{stream}.{consumer}.{filter}",
)
#: For agents without their own key; allows any filter, other agents' jobs included.
JS_LEGACY_CONSUMER_API = (
    "$JS.API.CONSUMER.*.{stream}.{consumer}",
    "$JS.API.CONSUMER.*.{stream}.{consumer}.>",
    "$JS.API.CONSUMER.DURABLE.CREATE.{stream}.{consumer}",
)

#: Delayed so a restart does not begin by renewing identities.
FIRST_PASS_DELAY_SECONDS = 60
#: How often the fleet is looked over for identities past the renewal age.
RENEWAL_CHECK_EVERY_SECONDS = 3600
#: Agents handed an identity at once.
RENEWAL_CONCURRENCY = 4

#: What the operator is told to do when the orchestrator's own identity is unusable.
REISSUE_HINT = "write the output of `dooservice-orchestrator nats-self` over data/nats/orchestrator.creds and restart"

#: How far a renewal's signed timestamp may be from now, so a captured signature soon goes stale.
POSSESSION_WINDOW_SECONDS = 300
#: Lifetime of a server's identity, and of any other key's.
AGENT_TTL_SECONDS = 30 * 24 * 3600
#: How long a lapsed identity still renews over HTTP; past it, the server is enrolled again.
RENEWAL_GRACE_SECONDS = 30 * 24 * 3600
#: Age at which a server's identity is renewed, well inside its lifetime.
AGENT_RENEWAL_AFTER_SECONDS = 7 * 24 * 3600
#: Lifetime of a browser's credential to follow one job's output.
BROWSER_TTL_SECONDS = 30 * 60
#: Lifetime of a browser's credential for one console session.
CONSOLE_TTL_SECONDS = 30 * 60
#: A panel asks again before then; a member removed meanwhile hears ids and states for at most this long.
NOTICES_TTL_SECONDS = 15 * 60
#: Every organization's notices, which only the orchestrator publishes.
NOTICES = "ui.>"
#: One organization's notices, which only its members may hear.
ORG_NOTICES = "ui.{org_id}.>"
#: One notice: a kind such as `job.updated` under its organization.
NOTICE_SUBJECT = "ui.{org_id}.{kind}"
#: How long a server has to confirm it stored the identity it was sent.
DELIVERY_TIMEOUT_SECONDS = 15

#: Starts the name of every agent identity; what follows is the agent id.
AGENT_NAME_PREFIX = "agent-"

#: The orchestrator's own NATS user name.
ORCHESTRATOR_IDENTITY_NAME = "orchestrator"
#: A ttl of zero: nothing renews the orchestrator's own identity, so it never expires.
ORCHESTRATOR_IDENTITY_TTL_SECONDS = 0
