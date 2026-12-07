import secrets
from sqlite3 import Connection

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import AccountId, BallotChoice, CandidateId, ElectionId, PositionId
from evote.store import integrity

BALLOT_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS participation (
        account_id INTEGER NOT NULL REFERENCES voter_registrations(account_id),
        election_id INTEGER NOT NULL,
        position_id INTEGER NOT NULL,
        PRIMARY KEY (account_id, election_id, position_id),
        FOREIGN KEY (position_id, election_id) REFERENCES positions(id, election_id)
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS ballots (
        id BLOB PRIMARY KEY CHECK (typeof(id) = 'blob' AND length(id) = 16),
        election_id INTEGER NOT NULL,
        position_id INTEGER NOT NULL,
        candidate_id INTEGER NOT NULL,
        tag BLOB NOT NULL CHECK (typeof(tag) = 'blob' AND length(tag) = 32),
        FOREIGN KEY (candidate_id, position_id, election_id)
            REFERENCES candidates(id, position_id, election_id)
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS ballot_total (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        total INTEGER NOT NULL CHECK (typeof(total) = 'integer' AND total > 0),
        tag BLOB NOT NULL CHECK (typeof(tag) = 'blob' AND length(tag) = 32)
    )""",
    """CREATE TRIGGER IF NOT EXISTS ballots_open_only
        BEFORE INSERT ON ballots
        WHEN (SELECT state FROM elections WHERE id = NEW.election_id) IS NOT 'open'
        BEGIN SELECT RAISE(ABORT, 'election is not open'); END""",
    """CREATE TRIGGER IF NOT EXISTS ballots_no_update
        BEFORE UPDATE ON ballots
        BEGIN SELECT RAISE(ABORT, 'ballots cannot be changed'); END""",
    """CREATE TRIGGER IF NOT EXISTS ballots_no_delete
        BEFORE DELETE ON ballots
        BEGIN SELECT RAISE(ABORT, 'ballots cannot be deleted'); END""",
)


def candidate_belongs(db: Connection, choice: BallotChoice) -> bool:
    row = db.execute(
        """SELECT 1 FROM candidates
           WHERE id = ? AND election_id = ? AND position_id = ?""",
        (choice.candidate_id, choice.election_id, choice.position_id),
    ).fetchone()
    return row is not None


def has_voted(
    db: Connection, account_id: AccountId, election_id: ElectionId, position_id: PositionId
) -> bool:
    row = db.execute(
        """SELECT 1 FROM participation
           WHERE account_id = ? AND election_id = ? AND position_id = ?""",
        (account_id, election_id, position_id),
    ).fetchone()
    return row is not None


def insert_ballot(db: Connection, account_id: AccountId, choice: BallotChoice) -> None:
    if not db.in_transaction:
        raise ServiceUnavailable("Ballot writes require a transaction.")

    # Verify the old total before signing the incremented total.
    total, key = integrity.verify_ballots(db, create_key=True)

    # Keep voter identity and candidate choice in different tables.
    marker = db.execute(
        """INSERT INTO participation (account_id, election_id, position_id)
           VALUES (?, ?, ?)
           ON CONFLICT (account_id, election_id, position_id) DO NOTHING""",
        (account_id, choice.election_id, choice.position_id),
    )
    # Only the participation key conflict is treated as a duplicate vote.
    if marker.rowcount == 0:
        raise RejectedAction("You have already voted for this position.", "already_voted")

    # A random ID carries no voter identity or cast order.
    ballot_id = secrets.token_bytes(16)
    record = integrity.ballot_record_bytes(
        ballot_id, choice.election_id, choice.position_id, choice.candidate_id
    )
    tag = integrity.authenticate_record(key, record)
    db.execute(
        """INSERT INTO ballots (id, election_id, position_id, candidate_id, tag)
           VALUES (?, ?, ?, ?, ?)""",
        (ballot_id, choice.election_id, choice.position_id, choice.candidate_id, tag),
    )

    # Save the signed total in the same transaction as the ballot and marker.
    total += 1
    db.execute(
        """INSERT INTO ballot_total (id, total, tag) VALUES (1, ?, ?)
           ON CONFLICT (id) DO UPDATE SET total = excluded.total, tag = excluded.tag""",
        (total, integrity.ballot_total_tag(key, total)),
    )


def count_ballots(db: Connection, election_id: ElectionId) -> dict[CandidateId, int]:
    if not db.in_transaction:
        raise ServiceUnavailable("Tallying requires a transaction.")

    # Verify and count within the caller's transaction.
    integrity.verify_ballots(db)
    rows = db.execute(
        """SELECT candidate_id, COUNT(*) FROM ballots
           WHERE election_id = ? GROUP BY candidate_id""",
        (election_id,),
    )
    return {CandidateId(candidate_id): count for candidate_id, count in rows}
