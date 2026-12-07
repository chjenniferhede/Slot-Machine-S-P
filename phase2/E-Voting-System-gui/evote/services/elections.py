"""Election lifecycle: Admins create drafts, District Officials open and close them.

Every public function runs through audit.run_action, which checks the caller's
role inside the transaction, undoes a denied action's writes and records the
outcome in the audit log before returning.
"""

import unicodedata
from sqlite3 import Connection

from evote.errors import RejectedAction
from evote.models import (
    CandidateDraft,
    ElectionDraft,
    ElectionId,
    ElectionState,
    ElectionSummary,
    Position,
    PositionDraft,
    Principal,
    Role,
    SessionToken,
)
from evote.services import audit
from evote.store import accounts
from evote.store import elections as election_store

MIN_POSITIONS = 3  # PDF §5.3: at least 3 positions per election.
MIN_CANDIDATES = 2  # PDF §5.3: at least 2 candidates per position.
MAX_POSITIONS = 50
MAX_CANDIDATES = 50
MAX_TEXT_LENGTH = 100
MAX_ELECTION_ID = 2**63 - 1

# What the user sees when an election is in the wrong state for the request.
WRONG_STATE_MESSAGES = {
    ElectionState.DRAFT: "That election has already been opened.",
    ElectionState.OPEN: "That election is not open.",
    ElectionState.CLOSED: "That election has not been closed yet.",
}


def _invalid(message: str) -> RejectedAction:
    return RejectedAction(message, "invalid_election")


def clean_text(value: object, what: str) -> str:
    """Trim, collapse spaces and reject empty, oversized or control-character text."""
    if not isinstance(value, str):
        raise _invalid(f"{what} must be text.")
    text = " ".join(unicodedata.normalize("NFC", value).split())
    if not text:
        raise _invalid(f"{what} cannot be empty.")
    if len(text) > MAX_TEXT_LENGTH:
        raise _invalid(f"{what} is too long (maximum {MAX_TEXT_LENGTH} characters).")
    if any(unicodedata.category(character).startswith("C") for character in text):
        raise _invalid(f"{what} contains characters that are not allowed.")
    return text


def validate_election(draft: ElectionDraft) -> ElectionDraft:
    # Calls and callers: create_election calls this before store.elections.insert_election.
    # open_election revalidates the persisted definition.
    # OWASP 2025: A06, A08
    if not isinstance(draft, ElectionDraft):
        raise _invalid("The election definition is malformed.")
    title = clean_text(draft.title, "The election title")
    if not MIN_POSITIONS <= len(draft.positions) <= MAX_POSITIONS:
        raise _invalid(f"An election needs between {MIN_POSITIONS} and {MAX_POSITIONS} positions.")

    positions = []
    seen_positions = set()
    for position_number, position in enumerate(draft.positions, start=1):
        position_title = clean_text(position.title, f"Position {position_number}'s title")
        if position_title.casefold() in seen_positions:
            raise _invalid(f"Two positions are both called '{position_title}'.")
        seen_positions.add(position_title.casefold())
        if not MIN_CANDIDATES <= len(position.candidates) <= MAX_CANDIDATES:
            raise _invalid(
                f"'{position_title}' needs between {MIN_CANDIDATES} and {MAX_CANDIDATES} candidates."
            )

        candidates = []
        seen_names = set()
        for candidate_number, candidate in enumerate(position.candidates, start=1):
            name = clean_text(candidate.name, f"Candidate {candidate_number}'s name")
            party = clean_text(candidate.party, f"Candidate {candidate_number}'s party")
            if name.casefold() in seen_names:
                raise _invalid(f"'{position_title}' lists '{name}' twice.")
            seen_names.add(name.casefold())
            candidates.append(CandidateDraft(name=name, party=party))
        positions.append(PositionDraft(title=position_title, candidates=tuple(candidates)))
    return ElectionDraft(title=title, positions=tuple(positions))


def create_election(db: Connection, token: SessionToken, draft: ElectionDraft) -> ElectionId:
    # Calls and callers: Admin menu calls this.
    # OWASP 2025: A01, A06, A09, A10
    def operation(tx: Connection, _: Principal) -> ElectionId:
        return election_store.insert_election(tx, validate_election(draft))

    return audit.run_action(
        db, token, Role.ADMIN, audit.Action.CREATE_ELECTION, operation, election_id_from_result=True
    )


def require_state(db: Connection, election_id: ElectionId, expected: ElectionState) -> ElectionSummary:
    # Calls and callers: Lifecycle, ballot and tally services call this inside their transaction.
    # OWASP 2025: A06, A10
    # SQLite integers stop at 2**63 - 1; anything outside 1..that cannot be an election.
    if type(election_id) is not int or not 0 < election_id <= MAX_ELECTION_ID:
        raise RejectedAction("Election not found.", "election_not_found")
    election = election_store.find_election(db, election_id)
    if election is None:
        raise RejectedAction("Election not found.", "election_not_found")
    if election.state is not expected:
        raise RejectedAction(WRONG_STATE_MESSAGES[expected], f"election_not_{expected.value}")
    return election


def open_election(db: Connection, token: SessionToken, election_id: ElectionId) -> None:
    # Calls and callers: Official menu calls this.
    # OWASP 2025: A01, A06, A08, A09, A10
    def operation(tx: Connection, _: Principal) -> None:
        election = require_state(tx, election_id, ElectionState.DRAFT)
        # Defense in depth: re-check the stored definition still meets the minimums.
        positions = election_store.load_positions(tx, election_id)
        validate_election(
            ElectionDraft(
                title=election.title,
                positions=tuple(
                    PositionDraft(p.title, tuple(CandidateDraft(c.name, c.party) for c in p.candidates))
                    for p in positions
                ),
            )
        )
        election_store.transition_election(tx, election_id, ElectionState.DRAFT, ElectionState.OPEN)

    audit.run_action(db, token, Role.OFFICIAL, audit.Action.OPEN_ELECTION, operation, election_id=election_id)


def close_election(db: Connection, token: SessionToken, election_id: ElectionId) -> None:
    # Calls and callers: Official menu calls this.
    # OWASP 2025: A01, A06, A09, A10
    def operation(tx: Connection, _: Principal) -> None:
        require_state(tx, election_id, ElectionState.OPEN)
        election_store.transition_election(tx, election_id, ElectionState.OPEN, ElectionState.CLOSED)

    audit.run_action(db, token, Role.OFFICIAL, audit.Action.CLOSE_ELECTION, operation, election_id=election_id)


def list_open_elections(db: Connection, token: SessionToken) -> tuple[ElectionSummary, ...]:
    # Calls and callers: Voter menu calls this. Voters only ever see OPEN elections.
    # OWASP 2025: A01, A09
    def operation(tx: Connection, _: Principal) -> tuple[ElectionSummary, ...]:
        return election_store.list_elections(tx, ElectionState.OPEN)

    return audit.run_action(db, token, Role.VOTER, audit.Action.LIST_ELECTIONS, operation)


def list_official_elections(db: Connection, token: SessionToken) -> tuple[ElectionSummary, ...]:
    # Calls and callers: Official menu calls this for the lifecycle and tally menus.
    # OWASP 2025: A01, A09
    def operation(tx: Connection, _: Principal) -> tuple[ElectionSummary, ...]:
        return election_store.list_elections(tx, None)

    return audit.run_action(db, token, Role.OFFICIAL, audit.Action.LIST_ELECTIONS, operation)


def view_ballot(db: Connection, token: SessionToken, election_id: ElectionId) -> tuple[Position, ...]:
    # Calls and callers: Voter menu calls this. cast_vote rechecks everything when the vote is cast.
    # OWASP 2025: A01, A06, A09
    def operation(tx: Connection, principal: Principal) -> tuple[Position, ...]:
        require_state(tx, election_id, ElectionState.OPEN)
        if not accounts.is_registered(tx, principal.account_id):
            raise RejectedAction("Voter is not registered.", "not_registered")
        return election_store.load_positions(tx, election_id)

    return audit.run_action(db, token, Role.VOTER, audit.Action.VIEW_BALLOT, operation, election_id=election_id)
