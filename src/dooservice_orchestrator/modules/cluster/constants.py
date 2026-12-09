from __future__ import annotations

#: The bucket of NATS KV the leader's lease is kept in.
LEADER_BUCKET = "dooservice-leader"
#: The key of the lease in the leader bucket.
LEADER_KEY = "periodic"
#: A lease not renewed for this long expires, and another replica may take it.
LEASE_SECONDS = 15
#: The leader renews this many times per lease, so one lost renewal does not cost it the lease.
RENEWALS_PER_LEASE = 3
#: The share of the lease after the last renewal during which the leader still acts as one;
#: it stops before the lease can expire, so two replicas never both believe they lead.
TRUSTED_SHARE_OF_LEASE = 2 / 3
#: The database lock that keeps two runs of the same periodic task from overlapping, as when
#: the leadership changes hands in the middle of one.
PERIODIC_RUN_LOCK = "periodic-run"
#: Characters a KV bucket name may use besides letters and digits.
BUCKET_NAME_EXTRA_CHARACTERS = frozenset("-_")
