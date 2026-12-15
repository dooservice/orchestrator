from __future__ import annotations

from datetime import UTC, datetime, timedelta
import string

from dooservice_protocol import JobState

#: How long a server has to list one environment's backups during adoption.
QUERY_TIMEOUT_SECONDS = 60

#: Storage figures are compared with this many days earlier.
COMPARED_WITH_DAYS = 7

#: Written on each backup of the operator's fleet-wide run.
DESCRIPTION = "Backup of every production environment, asked by the operator"
#: How long the fleet-wide run waits for one backup before moving on.
BACKUP_WAIT_SECONDS = 3 * 60 * 60
#: A backup still queued after this long is given up: its server is not taking jobs.
QUEUED_GIVE_UP_SECONDS = 10 * 60
#: How often the fleet-wide run looks at its backup's job.
POLL_SECONDS = 5
#: Job states after which a backup is no longer waited for.
JOB_FINISHED_STATES = {str(JobState.COMPLETED), str(JobState.FAILED)}


#: The storage keeper wakes hourly.
WAKE_SECONDS = 3600
#: Delayed so a restart does not begin with the keeper's work.
FIRST_WAKE_SECONDS = 600

#: An object no copy points at is deleted only past this age, so an upload under way is spared.
ORPHAN_AFTER = timedelta(days=7)
#: How long the copies of a project that no longer exists stay after the last of them, in
#: case it was removed by mistake. The same month a server gives the backups it still knows.
LEFTOVER_COPIES_KEPT = timedelta(days=30)
#: How long the copies of a deleted environment stay, in case it was deleted by mistake.
RELEASED_COPIES_KEPT = timedelta(days=30)


#: Size of each part of a multipart upload.
PART_SIZE = 50 * 1024 * 1024
#: Lifetime of a signed upload URL: long enough for a large backup on a slow line.
UPLOAD_EXPIRY_SECONDS = 12 * 3600
#: Lifetime of a signed download URL.
DOWNLOAD_EXPIRY_SECONDS = 3600

#: How long a server has to apply retention to one environment's backups.
RETENTION_TIMEOUT_SECONDS = 120

#: `datetime.weekday()` of Sunday, the day restore tests run.
SUNDAY = 6

#: The name of an organization's own storage among a copy's destinations.
CUSTOMER_DESTINATION = "customer"

#: How long a server has to restore a backup into a throwaway database and answer.
VERIFY_TIMEOUT_SECONDS = 3 * 60 * 60
#: An environment restore-tested within this long is not due again yet.
TESTED_RECENTLY = timedelta(days=6)

#: Bytes in `platform_storage.seal_key`.
SEAL_KEY_BYTES = 32

#: How many platform locations the panel shows, built or not.
PLATFORM_LOCATION_SLOTS = 3

#: An upload or copy waiting this long is taken as abandoned and cleaned up.
ABANDONED_AFTER = timedelta(days=1)
#: A failed copy is kept this long to be seen, then forgotten.
FAILED_FORGOTTEN_AFTER = timedelta(days=7)
#: Added to the kept days, so a copy is forgotten only once the vault has surely expired it.
VAULT_EXPIRY_MARGIN = timedelta(days=1)

#: Weeks a vault's filestore folder takes new files before the next generation's begins.
VAULT_GENERATION_WEEKS = 4
#: Days a copy may be made in after its generation began, and a day more for one under way at
#: midnight: what a generation's files must outlive and outlock its copies by.
VAULT_GENERATION_SPAN = VAULT_GENERATION_WEEKS * 7 + 1
#: The root folders of a vault that keeps files, each with its own lock and expiry rule.
VAULT_COPIES_FOLDER = "copies/"
VAULT_FILES_FOLDER = "files/"
#: A generation is named after the day it began.
GENERATION_DATE_FORMAT = "%Y%m%d"

#: Checked when the download starts; one under way is never cut.
LINK_SECONDS = 600
#: How long fetching a sealed object to unseal it for a download may take.
FETCH_TIMEOUT_SECONDS = 3600

#: Age at which the daily sweep deletes a download built from a dump and a file list.
EXPORT_KEPT = timedelta(days=1)

#: Odoo names filestore files after the lowercase hex SHA-1 of their content.
DIGEST_LENGTH = 40
#: What those names are written with.
HEX_DIGITS = frozenset(string.hexdigits.lower())

#: Marks a restore test that never came back, apart from psql's own output.
UNANSWERED_PREFIX = "unanswered: "
#: Ranks a never-tested environment before every other.
NEVER_TESTED = datetime.min.replace(tzinfo=UTC)
