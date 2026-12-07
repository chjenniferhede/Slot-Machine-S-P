"""Tally results for District Officials, only after an election is closed.

Ties: the spec gives no tie-break rule, so every candidate sharing the top
count is reported as a co-leader. A position with no votes has no winner.
"""

from collections.abc import Mapping
from sqlite3 import Connection

from evote.errors import ServiceUnavailable
from evote.models import (
    CandidateCount,
    CandidateId,
    ElectionId,
    ElectionState,
    Position,
    PositionResult,
    Principal,
    Role,
    SessionToken,
)
from evote.services import audit
from evote.services import elections as election_service
from evote.store import ballots as ballot_store
from evote.store import elections as election_store


def rank_position(position: Position, counts: Mapping[CandidateId, int]) -> PositionResult:
    # Calls and callers: tally_election calls this with one position and the aggregate counts from
    # store.ballots.count_ballots.
    # OWASP 2025: A06, A08
    results = []
    for candidate in position.candidates:  # Keeps the ballot's display order.
        votes = counts.get(candidate.id, 0)
        if type(votes) is not int or votes < 0:
            raise ServiceUnavailable("Vote counts are invalid.")
        results.append(CandidateCount(candidate=candidate, votes=votes))
    top = max((result.votes for result in results), default=0)
    leaders = tuple(result.candidate.id for result in results if result.votes == top) if top > 0 else ()
    return PositionResult(position=position, counts=tuple(results), leaders=leaders)


def tally_election(db: Connection, token: SessionToken, election_id: ElectionId) -> tuple[PositionResult, ...]:
    # Calls and callers: Official menu calls this.
    # OWASP 2025: A01, A06, A08, A09, A10
    # Only aggregate totals leave this function, never individual ballots or voters.
    def operation(tx: Connection, _: Principal) -> tuple[PositionResult, ...]:
        election_service.require_state(tx, election_id, ElectionState.CLOSED)
        positions = election_store.load_positions(tx, election_id)
        counts = ballot_store.count_ballots(tx, election_id)
        known_candidates = {candidate.id for position in positions for candidate in position.candidates}
        if not set(counts) <= known_candidates:
            raise ServiceUnavailable("Ballots reference candidates outside this election.")
        return tuple(rank_position(position, counts) for position in positions)

    return audit.run_action(db, token, Role.OFFICIAL, audit.Action.TALLY, operation, election_id=election_id)
