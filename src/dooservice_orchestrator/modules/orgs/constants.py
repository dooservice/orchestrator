from __future__ import annotations

from string import ascii_lowercase, digits

#: What a slug keeps of a name; every other character becomes a word break.
SLUG_CHARACTERS = frozenset(ascii_lowercase + digits)
#: Longest slug made from a name.
SLUG_MAX_LENGTH = 40

#: How long an invitation link works before the inviter has to resend it.
INVITATION_TTL_SECONDS = 7 * 24 * 3600
#: Random bytes in an invitation token; only its SHA-256 is stored.
INVITATION_TOKEN_BYTES = 32
#: Invitations, resends included, one organization may send within the window.
INVITATIONS_PER_ORG = 30
#: Invitations, resends included, one person may send within the window across organizations.
INVITATIONS_PER_INVITER = 20
#: The window the sending limits count over.
INVITATION_WINDOW_SECONDS = 3600
#: Previews and acceptances one address may ask for within the window, so tokens cannot be tried at speed.
INVITATION_LOOKUPS_PER_ADDRESS = 30
#: Where the email's link lands in the panel.
INVITATION_PATH = "/invitations/{token}"
#: The language of an invitation when neither the invitee nor the inviter has one.
INVITATION_FALLBACK_LANGUAGE = "en"
