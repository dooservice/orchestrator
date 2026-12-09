"""The boot script of a new machine: the dashboard's install line plus its token and NATS address.

The installer works out the rest itself, including its name from the hostname the provider sets.
"""

from __future__ import annotations

import unicodedata

from .constants import HOSTNAME_CHARACTERS
from .errors import ProvisioningNotConfiguredError, ServerNameNotUsableError


class CloudInit:
    def __init__(self, install_script_url: str, orchestrator_url: str, nats_url: str) -> None:
        self.install_script_url = install_script_url
        self.orchestrator_url = orchestrator_url
        self.nats_url = nats_url

    def script(self, token: str, region: str) -> str:
        """Refuses before any machine is paid for if agents would have no NATS address to reach."""
        if not self.nats_url:
            raise ProvisioningNotConfiguredError()
        return "\n".join(
            (
                "#!/usr/bin/env bash",
                f'curl -fsSL "{self.install_script_url}" | bash -s -- \\',
                f'  --token "{token}" \\',
                f'  --orchestrator "{self.orchestrator_url}" \\',
                f'  --nats "{self.nats_url}" \\',
                f'  --region "{region}"',
                "",
            )
        )

    @staticmethod
    def hostname(name: str) -> str:
        """A DNS-safe name, kept identical at the provider and in the agent, which takes the hostname.

        Accents are folded rather than replaced: `producción` becomes `produccion`.
        """
        folded = unicodedata.normalize("NFKD", name.strip().lower()).encode("ascii", "ignore").decode()
        cleaned = "".join(c if c in HOSTNAME_CHARACTERS else "-" for c in folded).strip("-")
        if not cleaned:
            raise ServerNameNotUsableError(name)
        return cleaned[:60]
