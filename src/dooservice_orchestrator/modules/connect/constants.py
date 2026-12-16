from __future__ import annotations

#: Long enough to open in a new tab, too short to be worth stealing.
LINK_SECONDS = 60
#: What separates Connect's key from anything else derived from the same secret.
KEY_PURPOSE = b"dooservice-connect/1"
#: The route on every Odoo that takes the link: `dooservice_connect`, loaded server-wide.
CONNECT_PATH = "/_dooservice/connect"
#: Random bytes of a link's one-time mark.
NONCE_BYTES = 16
#: The route on every Odoo where a person authorizes the platform to act as their Odoo user.
AUTHORIZE_PATH = "/_dooservice/authorize"
#: Long enough to sign in to Odoo first.
AUTHORIZE_SECONDS = 600
#: An operation for Odoo is carried at once by the agent.
QUERY_SECONDS = 120
