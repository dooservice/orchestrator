from __future__ import annotations

#: The Tortoise connection every repository writes through.
DATABASE_CONNECTION = "default"
#: The dialect Tortoise reports for a Postgres connection, whichever driver it uses.
POSTGRES_DIALECT = "postgres"
#: The dialect Tortoise reports for a SQLite connection.
SQLITE_DIALECT = "sqlite"
#: Takes a Postgres advisory lock for the session; waits while another session holds it.
ADVISORY_LOCK_SQL = "SELECT pg_advisory_lock($1)"
#: Lets go of a lock taken with `ADVISORY_LOCK_SQL` on the same session.
ADVISORY_UNLOCK_SQL = "SELECT pg_advisory_unlock($1)"
#: Bytes of the hash that numbers an advisory lock: Postgres takes a signed 64-bit key.
ADVISORY_KEY_BYTES = 8
#: The indexes migrations write by hand because no model can declare them, by name, with the
#: table each is on. A schema built from the models, as for tests or a new Postgres database,
#: adds them after.
HAND_WRITTEN_INDEXES = {
    "uid_agents_local_domain": (
        "agents",
        "CREATE UNIQUE INDEX IF NOT EXISTS uid_agents_local_domain ON agents (local_domain) WHERE local_domain <> ''",
    ),
}
#: Rows read and written at a time when a database is copied to another.
COPY_BATCH_ROWS = 1000
#: Whether a table has any row, in SQL both engines read: a query built by the model takes the source's dialect.
ANY_ROW_SQL = 'SELECT 1 FROM "{table}" LIMIT 1'
#: A table's rows, in SQL both engines read.
COUNT_ROWS_SQL = 'SELECT COUNT(*) AS "rows" FROM "{table}"'
#: Moves a Postgres table's id sequence past the ids a copy wrote, so the next insert does not collide.
RESET_SEQUENCE_SQL = (
    "SELECT setval(pg_get_serial_sequence('\"{table}\"', '{column}'), COALESCE(MAX(\"{column}\"), 0) + 1, false)"
    ' FROM "{table}"'
)
#: The migrations applied to a database, in the table Tortoise keeps them in.
APPLIED_MIGRATIONS_SQL = "SELECT app, name FROM {table} ORDER BY app, name"
#: The second connection a copy writes through.
COPY_TARGET_CONNECTION = "target"
#: Old rows are pruned once a day.
PRUNE_EVERY_SECONDS = 86_400
#: Delayed so a restart does not begin with pruning.
PRUNE_FIRST_AFTER_SECONDS = 900
