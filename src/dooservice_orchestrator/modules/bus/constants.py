from __future__ import annotations

#: How long an agent has to answer a query unless the caller says otherwise.
AGENT_QUERY_TIMEOUT_SECONDS = 30
#: How long an Odoo shell may take on the server, and the bus a little more to bring it back.
ODOO_QUERY_TIMEOUT_SECONDS = 200

#: What a refused query answers when its agent named no code of its own, as older agents do.
AGENT_ERROR = "agent_error"
#: What a query answers when nothing listens on its agent's subject.
AGENT_OFFLINE = "agent_offline"

#: The queue group every replica subscribes to agents' core NATS subjects in, so each message
#: is handled by one of them.
ORCHESTRATOR_QUEUE = "orchestrator"

#: The durable consumer a server reads its jobs from, in the JOBS stream.
AGENT_CONSUMER = "agent-{agent_id}"
