from __future__ import annotations

#: How long an emailed verification code stays valid.
OTP_TTL_SECONDS = 900
#: Wrong tries before a code is spent and a new one has to be sent.
OTP_MAX_ATTEMPTS = 3

#: Where Google publishes its OpenID endpoints and keys for sign-in.
GOOGLE_OPENID_CONFIG_URL = "https://accounts.google.com/.well-known/openid-configuration"

#: Wait before another code may be emailed to the same address.
OTP_RESEND_COOLDOWN_SECONDS = 60

#: The session cookie over plain HTTP, in development.
SESSION_COOKIE_NAME = "dooservice_session"
#: `__Host-` makes browsers refuse it from a subdomain, so a customer's site cannot plant one.
SECURE_SESSION_COOKIE_NAME = "__Host-dooservice_session"
#: Random bytes in a session token; only its hash is stored.
SESSION_TOKEN_BYTES = 32
#: A session's last use is written at most this often, not on every request.
LAST_SEEN_RESOLUTION_SECONDS = 900
#: Hash of no real password, checked for unknown emails so login time does not reveal accounts.
TIMING_HASH = "$2b$12$k1v54VvHia9oMz.C3TFdf.ltT9iZLQa5iCSHUBWrciEmdR6mX2cF2"
#: A session nobody used for a week ends, whatever its absolute lifetime left.
SESSION_IDLE_TIMEOUT_SECONDS = 7 * 24 * 3600
#: Enough of the browser's user agent to recognise it in the sessions list.
SESSION_USER_AGENT_MAX = 300
#: Failures counted for the lockout look back this far, and older ones are pruned.
THROTTLE_WINDOW_SECONDS = 900
#: Wrong answers at one account from every address together before it is locked for the window.
ACCOUNT_FAILURES_CEILING = 60
#: RFC 6238 time step.
TOTP_STEP_SECONDS = 30
#: Digits every authenticator app shows.
TOTP_DIGITS = 6
#: Steps accepted either side of now, for a phone clock slightly off.
TOTP_DRIFT_STEPS = 1
#: 160 bits, the size RFC 4226 recommends for HMAC-SHA-1.
TOTP_SECRET_BYTES = 20
#: RFC 4226 dynamic truncation: the low nibble of the last byte picks the offset.
TOTP_OFFSET_MASK = 0x0F
#: RFC 4226 dynamic truncation: the top bit is dropped.
TOTP_VALUE_MASK = 0x7FFFFFFF
#: RFC 4226 dynamic truncation reads four bytes.
TOTP_TRUNCATED_BYTES = 4
#: The name authenticator apps show above the code.
MFA_ISSUER = "Dooservice"
#: Single-use codes handed out for the day the phone is lost.
RECOVERY_CODE_COUNT = 10
#: Random bytes per recovery code, shown as hex.
RECOVERY_CODE_BYTES = 10
#: Hex characters between dashes in a recovery code, for reading it aloud or copying it by hand.
RECOVERY_CODE_GROUP = 5
#: How long a code typed for a sensitive action keeps the session unlocked.
MFA_UNLOCK_SECONDS = 300
