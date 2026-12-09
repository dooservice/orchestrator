from __future__ import annotations

#: The release every cloud server is created with, as Vultr names it.
UBUNTU = "Ubuntu 24.04"
#: Smaller sizes cannot run the platform and one Odoo, so they are not offered.
MINIMUM_MEMORY_GB = 2.0
#: Seconds a cloud API call may take.
REQUEST_TIMEOUT = 30.0

#: DigitalOcean's slug for the Ubuntu release.
DIGITALOCEAN_IMAGE = "ubuntu-24-04-x64"
#: Status DigitalOcean and Vultr give a server that is up.
ACTIVE = "active"
#: DigitalOcean and Vultr give memory in megabytes.
MEGABYTES_PER_GIGABYTE = 1024

#: Hetzner's name for the Ubuntu release.
HETZNER_IMAGE = "ubuntu-24.04"
#: Status Hetzner gives a server that is up.
HETZNER_RUNNING = "running"
#: Hetzner prices in euros when its answer names no currency.
DEFAULT_CURRENCY = "EUR"
