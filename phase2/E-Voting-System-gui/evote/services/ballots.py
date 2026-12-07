from sqlite3 import Connection

from evote.errors import RejectedAction
from evote.models import BallotChoice, ElectionState, Principal, Role, SessionToken
from evote.services import audit
from evote.services.elections import require_state
from evote.store.accounts import is_registered
from evote.store.ballots import candidate_belongs, has_voted, insert_ballot


def cast_vote(db: Connection, token: SessionToken, choice: BallotChoice) -> None:
    # Calls and callers: Voter menu calls this. Runs through audit.run_action, which checks the
    # VOTER role and holds the write lock (BEGIN IMMEDIATE) across the checks and the insert, so two
    # concurrent votes can't both pass has_voted. The audit event names no candidate or ballot.
    # OWASP 2025: A01, A06, A08, A09, A10
    def operation(tx: Connection, principal: Principal) -> None:
        # Voter identity comes from the session, never from the caller.
        require_state(tx, choice.election_id, ElectionState.OPEN)
        if not is_registered(tx, principal.account_id):
            raise RejectedAction("Voter is not registered.", "not_registered")
        if not candidate_belongs(tx, choice):
            raise RejectedAction("Invalid candidate for this position.", "invalid_candidate")
        if has_voted(tx, principal.account_id, choice.election_id, choice.position_id):
            raise RejectedAction("You have already voted for this position.", "already_voted")
        insert_ballot(tx, principal.account_id, choice)

    audit.run_action(
        db, token, Role.VOTER, audit.Action.CAST_VOTE, operation, election_id=choice.election_id
    )
