from sqlite3 import Connection

# Call from the versioned migration inside its transaction, next to
# auth_schema.create_auth_tables and audit_schema.create_audit_tables.
#
# Composite keys tie every candidate to exactly one position of exactly one
# election, so a ballot can be checked with a single join.
#
# The triggers below repeat the service rules inside SQLite itself, so even a
# buggy or malicious query cannot:
#   * create an election that is not a draft,
#   * move an election backwards (closed -> open) or skip a step (draft -> closed),
#   * rename, delete or add to an election once it has left draft,
#   * edit or delete any position or candidate.
ELECTION_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS elections (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL CHECK (length(title) > 0),
        state TEXT NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'open', 'closed'))
    )""",
    """CREATE TABLE IF NOT EXISTS positions (
        id INTEGER PRIMARY KEY,
        election_id INTEGER NOT NULL REFERENCES elections(id),
        title TEXT NOT NULL CHECK (length(title) > 0),
        display_order INTEGER NOT NULL CHECK (display_order > 0),
        UNIQUE (election_id, title),
        UNIQUE (election_id, display_order),
        UNIQUE (id, election_id)
    )""",
    """CREATE TABLE IF NOT EXISTS candidates (
        id INTEGER PRIMARY KEY,
        position_id INTEGER NOT NULL,
        election_id INTEGER NOT NULL,
        name TEXT NOT NULL CHECK (length(name) > 0),
        party TEXT NOT NULL CHECK (length(party) > 0),
        display_order INTEGER NOT NULL CHECK (display_order > 0),
        FOREIGN KEY (position_id, election_id) REFERENCES positions(id, election_id),
        UNIQUE (position_id, name),
        UNIQUE (position_id, display_order),
        UNIQUE (id, position_id, election_id)
    )""",
    """CREATE TRIGGER IF NOT EXISTS elections_start_as_draft
        BEFORE INSERT ON elections WHEN NEW.state IS NOT 'draft'
        BEGIN SELECT RAISE(ABORT, 'new elections must be drafts'); END""",
    """CREATE TRIGGER IF NOT EXISTS elections_forward_only
        BEFORE UPDATE OF state ON elections
        WHEN NOT ((OLD.state = 'draft' AND NEW.state = 'open') OR (OLD.state = 'open' AND NEW.state = 'closed'))
        BEGIN SELECT RAISE(ABORT, 'invalid election state change'); END""",
    """CREATE TRIGGER IF NOT EXISTS elections_fixed_fields
        BEFORE UPDATE OF id, title ON elections
        WHEN NEW.id IS NOT OLD.id OR NEW.title IS NOT OLD.title
        BEGIN SELECT RAISE(ABORT, 'election details are fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS elections_no_delete
        BEFORE DELETE ON elections
        BEGIN SELECT RAISE(ABORT, 'elections cannot be deleted'); END""",
    """CREATE TRIGGER IF NOT EXISTS positions_draft_only
        BEFORE INSERT ON positions
        WHEN (SELECT state FROM elections WHERE id = NEW.election_id) IS NOT 'draft'
        BEGIN SELECT RAISE(ABORT, 'election definition is fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS positions_no_update
        BEFORE UPDATE ON positions
        BEGIN SELECT RAISE(ABORT, 'positions cannot be changed'); END""",
    """CREATE TRIGGER IF NOT EXISTS positions_no_delete
        BEFORE DELETE ON positions
        BEGIN SELECT RAISE(ABORT, 'positions cannot be deleted'); END""",
    """CREATE TRIGGER IF NOT EXISTS candidates_draft_only
        BEFORE INSERT ON candidates
        WHEN (SELECT state FROM elections WHERE id = NEW.election_id) IS NOT 'draft'
        BEGIN SELECT RAISE(ABORT, 'election definition is fixed'); END""",
    """CREATE TRIGGER IF NOT EXISTS candidates_no_update
        BEFORE UPDATE ON candidates
        BEGIN SELECT RAISE(ABORT, 'candidates cannot be changed'); END""",
    """CREATE TRIGGER IF NOT EXISTS candidates_no_delete
        BEFORE DELETE ON candidates
        BEGIN SELECT RAISE(ABORT, 'candidates cannot be deleted'); END""",
)


def create_election_tables(db: Connection) -> None:
    # Calls and callers: database.migrate calls this inside its versioned write transaction.
    # OWASP 2025: A06, A08
    for statement in ELECTION_SCHEMA:
        db.execute(statement)
