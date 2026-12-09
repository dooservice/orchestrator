from __future__ import annotations

#: How long a server has to list a project's environments during adoption.
QUERY_TIMEOUT_SECONDS = 60

#: How long a server has to apply the proxy configuration it was sent.
DELIVERY_TIMEOUT_SECONDS = 30

#: The label of a server's wildcard hostname.
WILDCARD_LABEL = "*"

#: Labels under the platform's domain that no project or server may take.
RESERVED_LABELS = frozenset(
    {
        "admin",
        "api",
        "app",
        "assets",
        "auth",
        "cdn",
        "console",
        "dashboard",
        "dev",
        "docs",
        "dooservice",
        "ftp",
        "get",
        "help",
        "login",
        "mail",
        "minio",
        "mx",
        "nats",
        "nats-ws",
        "ns1",
        "ns2",
        "panel",
        "s3",
        "smtp",
        "staging",
        "static",
        "status",
        "support",
        "test",
        "traefik",
        "vpn",
        "webmail",
        "www",
    }
)
