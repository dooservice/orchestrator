from __future__ import annotations

#: Let's Encrypt's production ACME directory.
LETS_ENCRYPT = "https://acme-v02.api.letsencrypt.org/directory"
#: Its staging directory, for trying issuance without touching the production rate limits.
LETS_ENCRYPT_STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"
#: The media type ACME requires on every signed request (RFC 8555 §6.2).
JOSE_CONTENT_TYPE = "application/jose+json"
#: Times an order or authorization is polled before giving up, `POLL_SECONDS` apart: two minutes.
POLL_ATTEMPTS = 40
#: Pause between polls of an ACME status, and between the first DNS checks.
POLL_SECONDS = 3.0
#: Times the TXT record is looked up before giving up on DNS propagation.
PROPAGATION_ATTEMPTS = 40
#: Pause between DNS checks once the first quick ones failed: about three minutes in all.
PROPAGATION_SECONDS = 5.0
#: DNS-over-HTTPS resolvers asked for the challenge record; either seeing it is enough.
RESOLVERS = ("https://dns.google/resolve", "https://cloudflare-dns.com/dns-query")

#: How long the server has to make its key and answer with a CSR.
CSR_TIMEOUT_SECONDS = 60
#: How long the server has to install the signed certificate.
DELIVERY_TIMEOUT_SECONDS = 60
#: A certificate is renewed once it has fewer days left than this; Let's Encrypt issues 90.
RENEW_WITH_DAYS_LEFT = 30
#: HTTP timeout for each request to the ACME directory and the resolvers.
ORDER_TIMEOUT_SECONDS = 300

#: The sweep renews once a day; an offline server is retried the next day.
RENEWAL_SWEEP_INTERVAL_SECONDS = 24 * 60 * 60
