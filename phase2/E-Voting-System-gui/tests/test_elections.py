"""Tests for creating, opening, closing, listing and viewing elections.

Run from the repository root:  python -m unittest -v
"""

import sqlite3
import unittest

from evote.errors import RejectedAction
from evote.models import CandidateDraft, ElectionDraft, ElectionId, ElectionState, PositionDraft, Role
from evote.services import auth, elections, security
from evote.store import accounts
from evote.store import elections as election_store
from evote.store.database import write_transaction
from tests.support import PASSWORD, ServiceTestCase, sample_draft


def with_positions(*positions: PositionDraft, title: str = "City Election") -> ElectionDraft:
    return ElectionDraft(title, positions)


def two_candidates(title: str) -> PositionDraft:
    return PositionDraft(title, (CandidateDraft("A Person", "Party A"), CandidateDraft("B Person", "Party B")))


class CreateElection(ServiceTestCase):
    def test_admin_creates_a_draft(self) -> None:
        election_id = elections.create_election(self.db, self.admin, sample_draft())
        self.assertEqual(election_store.find_election(self.db, election_id).state, ElectionState.DRAFT)
        positions = election_store.load_positions(self.db, election_id)
        self.assertEqual([p.title for p in positions], ["Mayor", "Treasurer", "Best Sandwich"])
        self.assertEqual([c.name for c in positions[2].candidates], ["Subway", "Jersey Mike's", "Firehouse Subs"])
        self.assertEqual(self.last_event(), ("create_election", self.admin_id, election_id, "success", None))

    def test_extra_spaces_are_cleaned_up(self) -> None:
        draft = with_positions(
            PositionDraft("  Mayor ", (CandidateDraft(" Ada   Lovelace ", " Analytical "), CandidateDraft("Bob", "B"))),
            two_candidates("Treasurer"),
            two_candidates("Clerk"),
            title="  City    Election  ",
        )
        election_id = elections.create_election(self.db, self.admin, draft)
        self.assertEqual(election_store.find_election(self.db, election_id).title, "City Election")
        mayor = election_store.load_positions(self.db, election_id)[0]
        self.assertEqual((mayor.title, mayor.candidates[0].name, mayor.candidates[0].party), ("Mayor", "Ada Lovelace", "Analytical"))

    def test_spec_minimums_and_bad_text_are_refused(self) -> None:
        bad_drafts = {
            "only two positions": with_positions(two_candidates("Mayor"), two_candidates("Clerk")),
            "position with one candidate": with_positions(
                two_candidates("Mayor"), two_candidates("Clerk"), PositionDraft("Judge", (CandidateDraft("Solo", "Alone"),))
            ),
            "empty title": with_positions(two_candidates("Mayor"), two_candidates("Clerk"), two_candidates("Judge"), title="   "),
            "empty party": with_positions(
                two_candidates("Mayor"), two_candidates("Clerk"), PositionDraft("Judge", (CandidateDraft("A", ""), CandidateDraft("B", "P")))
            ),
            "same position twice": with_positions(two_candidates("Mayor"), two_candidates("MAYOR"), two_candidates("Judge")),
            "same candidate twice": with_positions(
                two_candidates("Mayor"), two_candidates("Clerk"), PositionDraft("Judge", (CandidateDraft("Pat", "A"), CandidateDraft("pat", "B")))
            ),
            "terminal escape code": with_positions(
                two_candidates("Mayor"), two_candidates("Clerk"), two_candidates("Judge"), title="Election\x1b[2J"
            ),
            "title too long": with_positions(two_candidates("Mayor"), two_candidates("Clerk"), two_candidates("Judge"), title="x" * 101),
        }
        for label, draft in bad_drafts.items():
            with self.subTest(label):
                with self.assertRaises(RejectedAction) as caught:
                    elections.create_election(self.db, self.admin, draft)
                self.assertEqual(caught.exception.reason_code, "invalid_election")
                self.assertEqual(self.last_event(), ("create_election", self.admin_id, None, "denied", "invalid_election"))
        self.assertEqual(self.count("elections"), 0)
        self.assertEqual(self.count("positions"), 0)

    def test_only_admins_can_create(self) -> None:
        voter_id, voter = self.register_voter()
        for token, actor in ((self.official, self.official_id), (voter, voter_id)):
            with self.subTest(actor=actor), self.assertRaises(RejectedAction):
                elections.create_election(self.db, token, sample_draft())
            self.assertEqual(self.last_event(), ("create_election", actor, None, "denied", "access_denied"))
        self.assertEqual(self.count("elections"), 0)


class Lifecycle(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.election_id = elections.create_election(self.db, self.admin, sample_draft())

    def state(self) -> ElectionState:
        return election_store.find_election(self.db, self.election_id).state

    def test_official_opens_then_closes(self) -> None:
        elections.open_election(self.db, self.official, self.election_id)
        self.assertEqual(self.state(), ElectionState.OPEN)
        self.assertEqual(self.last_event(), ("open_election", self.official_id, self.election_id, "success", None))
        elections.close_election(self.db, self.official, self.election_id)
        self.assertEqual(self.state(), ElectionState.CLOSED)
        self.assertEqual(self.last_event(), ("close_election", self.official_id, self.election_id, "success", None))

    def test_steps_cannot_be_skipped_or_repeated(self) -> None:
        with self.assertRaises(RejectedAction) as caught:
            elections.close_election(self.db, self.official, self.election_id)  # Draft cannot close.
        self.assertEqual(caught.exception.reason_code, "election_not_open")
        elections.open_election(self.db, self.official, self.election_id)
        with self.assertRaises(RejectedAction) as caught:
            elections.open_election(self.db, self.official, self.election_id)  # Already open.
        self.assertEqual(caught.exception.reason_code, "election_not_draft")
        elections.close_election(self.db, self.official, self.election_id)
        with self.assertRaises(RejectedAction):
            elections.open_election(self.db, self.official, self.election_id)  # Closed stays closed.
        self.assertEqual(self.state(), ElectionState.CLOSED)

    def test_missing_election(self) -> None:
        with self.assertRaises(RejectedAction) as caught:
            elections.open_election(self.db, self.official, ElectionId(999))
        self.assertEqual(caught.exception.reason_code, "election_not_found")
        self.assertEqual(self.last_event(), ("open_election", self.official_id, 999, "denied", "election_not_found"))

    def test_only_officials_can_open_or_close(self) -> None:
        _, voter = self.register_voter()
        for token in (self.admin, voter):
            with self.subTest(token=token[:6]), self.assertRaises(RejectedAction):
                elections.open_election(self.db, token, self.election_id)
        self.assertEqual(self.state(), ElectionState.DRAFT)


class DatabaseRules(ServiceTestCase):
    """The same rules hold even for raw SQL that skips the services."""

    def setUp(self) -> None:
        super().setUp()
        self.election_id = elections.create_election(self.db, self.admin, sample_draft())

    def test_closed_election_cannot_be_reopened(self) -> None:
        elections.open_election(self.db, self.official, self.election_id)
        elections.close_election(self.db, self.official, self.election_id)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE elections SET state = 'open' WHERE id = ?", (self.election_id,))

    def test_draft_cannot_jump_to_closed(self) -> None:
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE elections SET state = 'closed' WHERE id = ?", (self.election_id,))

    def test_new_elections_must_start_as_drafts(self) -> None:
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("INSERT INTO elections (title, state) VALUES ('Sneaky', 'open')")

    def test_candidates_cannot_be_edited_or_removed(self) -> None:
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE candidates SET name = 'Someone Else'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM candidates")

    def test_open_election_cannot_gain_positions(self) -> None:
        elections.open_election(self.db, self.official, self.election_id)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute(
                "INSERT INTO positions (election_id, title, display_order) VALUES (?, 'Extra', 99)", (self.election_id,)
            )

    def test_candidate_must_match_its_positions_election(self) -> None:
        other = elections.create_election(self.db, self.admin, sample_draft("Other Election"))
        position_id = election_store.load_positions(self.db, self.election_id)[0].id
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute(
                "INSERT INTO candidates (position_id, election_id, name, party, display_order) VALUES (?, ?, 'X', 'Y', 9)",
                (position_id, other),
            )


class VoterViews(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.voter_id, self.voter = self.register_voter()
        self.draft_id = elections.create_election(self.db, self.admin, sample_draft("Draft One"))
        self.open_id = elections.create_election(self.db, self.admin, sample_draft("Open One"))
        self.closed_id = elections.create_election(self.db, self.admin, sample_draft("Closed One"))
        for election_id in (self.open_id, self.closed_id):
            elections.open_election(self.db, self.official, election_id)
        elections.close_election(self.db, self.official, self.closed_id)

    def test_voters_only_see_open_elections(self) -> None:
        self.assertEqual([e.id for e in elections.list_open_elections(self.db, self.voter)], [self.open_id])
        self.assertEqual(self.last_event(), ("list_elections", self.voter_id, None, "success", None))

    def test_officials_see_every_election(self) -> None:
        listed = elections.list_official_elections(self.db, self.official)
        self.assertEqual([e.id for e in listed], [self.draft_id, self.open_id, self.closed_id])

    def test_voter_sees_the_ballot_of_an_open_election(self) -> None:
        positions = elections.view_ballot(self.db, self.voter, self.open_id)
        self.assertEqual([p.title for p in positions], ["Mayor", "Treasurer", "Best Sandwich"])
        self.assertEqual(self.last_event(), ("view_ballot", self.voter_id, self.open_id, "success", None))

    def test_ballot_is_hidden_unless_open(self) -> None:
        for election_id in (self.draft_id, self.closed_id):
            with self.subTest(election=election_id), self.assertRaises(RejectedAction) as caught:
                elections.view_ballot(self.db, self.voter, election_id)
            self.assertEqual(caught.exception.reason_code, "election_not_open")

    def test_voter_account_without_a_registration_cannot_see_ballots(self) -> None:
        with write_transaction(self.db) as tx:
            accounts._insert_account(tx, "ghost1", Role.VOTER, security.hash_password(PASSWORD))
        ghost = auth.login(self.db, "ghost1", PASSWORD).token
        with self.assertRaises(RejectedAction) as caught:
            elections.view_ballot(self.db, ghost, self.open_id)
        self.assertEqual(caught.exception.reason_code, "not_registered")

    def test_non_voters_cannot_list_or_view(self) -> None:
        for call in (
            lambda: elections.list_open_elections(self.db, self.official),
            lambda: elections.view_ballot(self.db, self.admin, self.open_id),
            lambda: elections.list_official_elections(self.db, self.voter),
        ):
            with self.assertRaises(RejectedAction):
                call()


if __name__ == "__main__":
    unittest.main()
