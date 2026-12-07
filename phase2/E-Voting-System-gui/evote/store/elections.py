from sqlite3 import Connection

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import (
    Candidate,
    CandidateId,
    ElectionDraft,
    ElectionId,
    ElectionState,
    ElectionSummary,
    Position,
    PositionId,
)

MAX_LISTED_ELECTIONS = 500


def _summary(row: tuple) -> ElectionSummary:
    election_id, title, state = row
    try:
        return ElectionSummary(ElectionId(election_id), title, ElectionState(state))
    except ValueError as error:
        raise ServiceUnavailable("Stored election state is invalid.") from error


def insert_election(db: Connection, draft: ElectionDraft) -> ElectionId:
    # Calls and callers: services.elections.create_election passes the draft returned by its
    # validate_election.
    # OWASP 2025: A05, A06, A08
    election_id = db.execute(
        "INSERT INTO elections (title) VALUES (?) RETURNING id", (draft.title,)
    ).fetchone()[0]
    for position_order, position in enumerate(draft.positions, start=1):
        position_id = db.execute(
            "INSERT INTO positions (election_id, title, display_order) VALUES (?, ?, ?) RETURNING id",
            (election_id, position.title, position_order),
        ).fetchone()[0]
        for candidate_order, candidate in enumerate(position.candidates, start=1):
            db.execute(
                """
                INSERT INTO candidates (position_id, election_id, name, party, display_order)
                VALUES (?, ?, ?, ?, ?)
                """,
                (position_id, election_id, candidate.name, candidate.party, candidate_order),
            )
    return ElectionId(election_id)


def find_election(db: Connection, election_id: ElectionId) -> ElectionSummary | None:
    # Calls and callers: services.elections.require_state and services.ballots.cast_vote call this.
    # OWASP 2025: A05, A06
    row = db.execute("SELECT id, title, state FROM elections WHERE id = ?", (election_id,)).fetchone()
    return None if row is None else _summary(row)


def list_elections(db: Connection, state: ElectionState | None) -> tuple[ElectionSummary, ...]:
    # Calls and callers: services.elections.list_open_elections and list_official_elections call this
    # after authorization.
    # OWASP 2025: A01, A05
    if state is None:
        rows = db.execute(
            "SELECT id, title, state FROM elections ORDER BY id LIMIT ?", (MAX_LISTED_ELECTIONS,)
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, title, state FROM elections WHERE state = ? ORDER BY id LIMIT ?",
            (ElectionState(state).value, MAX_LISTED_ELECTIONS),
        ).fetchall()
    return tuple(_summary(row) for row in rows)


def load_positions(db: Connection, election_id: ElectionId) -> tuple[Position, ...]:
    # Calls and callers: Election services use this for open/view, and tally uses it before ranking.
    # OWASP 2025: A05, A06, A08
    position_rows = db.execute(
        "SELECT id, title FROM positions WHERE election_id = ? ORDER BY display_order",
        (election_id,),
    ).fetchall()
    candidate_rows = db.execute(
        """
        SELECT candidates.position_id, candidates.id, candidates.name, candidates.party
        FROM candidates JOIN positions
            ON positions.id = candidates.position_id AND positions.election_id = candidates.election_id
        WHERE candidates.election_id = ?
        ORDER BY positions.display_order, candidates.display_order
        """,
        (election_id,),
    ).fetchall()
    candidates_by_position: dict[int, list[Candidate]] = {row[0]: [] for row in position_rows}
    for position_id, candidate_id, name, party in candidate_rows:
        candidates_by_position[position_id].append(Candidate(CandidateId(candidate_id), name, party))
    return tuple(
        Position(PositionId(position_id), title, tuple(candidates_by_position[position_id]))
        for position_id, title in position_rows
    )


def transition_election(db: Connection, election_id: ElectionId, expected: ElectionState, target: ElectionState) -> None:
    # Calls and callers: services.elections.open_election and close_election call this after role and
    # state checks.
    # OWASP 2025: A05, A06, A08
    cursor = db.execute(
        "UPDATE elections SET state = ? WHERE id = ? AND state = ?",
        (target.value, election_id, expected.value),
    )
    if cursor.rowcount != 1:
        if find_election(db, election_id) is None:
            raise RejectedAction("Election not found.", "election_not_found")
        raise RejectedAction("That election changed state. Check the list and try again.", f"election_not_{expected.value}")
