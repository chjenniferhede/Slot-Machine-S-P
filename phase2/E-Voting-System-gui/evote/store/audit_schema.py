from sqlite3 import Connection

# Call from the versioned migration inside its transaction, next to
# auth_schema.create_auth_tables.
#
# Each row is one audited action. There is deliberately no column for a
# candidate, a ballot, a name, a date of birth, a password or a session token,
# so the log can never reveal how anyone voted.
#
# prev_tag and tag form a hash chain: each tag is an HMAC over this row plus
# the previous row's tag (see services/audit.py and store/integrity.py).
AUDIT_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS audit_events (
        sequence INTEGER PRIMARY KEY CHECK (sequence > 0),
        at TEXT NOT NULL,
        action TEXT NOT NULL,
        actor_id INTEGER CHECK (actor_id IS NULL OR actor_id > 0),
        election_id INTEGER CHECK (election_id IS NULL OR election_id > 0),
        outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied')),
        reason_code TEXT,
        prev_tag BLOB NOT NULL CHECK (length(prev_tag) = 32),
        tag BLOB NOT NULL CHECK (length(tag) = 32)
    )""",
    # Append-only at the database boundary: SQLite itself refuses to change or
    # remove an audit row, even if application code tries to.
    """CREATE TRIGGER IF NOT EXISTS audit_events_no_update
        BEFORE UPDATE ON audit_events
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
        BEFORE DELETE ON audit_events
        BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END""",
)


def create_audit_tables(db: Connection) -> None:
    # Calls and callers: database.migrate calls this inside its versioned write transaction.
    # OWASP 2025: A08, A09
    for statement in AUDIT_SCHEMA:
        db.execute(statement)
