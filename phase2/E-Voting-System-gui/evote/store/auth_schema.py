from sqlite3 import Connection

# Call from the versioned migration inside its transaction.
AUTH_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL COLLATE BINARY UNIQUE,
        role TEXT NOT NULL CHECK (role IN ('admin', 'official', 'voter')),
        password_hash TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
    )""",
    """CREATE TABLE IF NOT EXISTS voter_registrations (
        account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
        full_name TEXT NOT NULL,
        date_of_birth TEXT NOT NULL,
        identity_key TEXT NOT NULL UNIQUE
    )""",
    """CREATE TABLE IF NOT EXISTS sessions (
        token_digest BLOB NOT NULL PRIMARY KEY CHECK (length(token_digest) = 32),
        account_id INTEGER NOT NULL REFERENCES accounts(id),
        expires_at REAL NOT NULL,
        revoked_at REAL
    )""",
    """CREATE TABLE IF NOT EXISTS login_failures (
        username_key TEXT NOT NULL PRIMARY KEY,
        failures INTEGER NOT NULL CHECK (failures > 0),
        window_until REAL NOT NULL,
        locked_until REAL
    )""",
)


def create_auth_tables(db: Connection) -> None:
    # Calls and callers: database.migrate calls this inside its versioned write transaction.
    # OWASP 2025: A02, A06, A07, A08
    for statement in AUTH_SCHEMA:
        db.execute(statement)
