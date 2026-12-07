"""Tests for casting votes.

Run from the repository root:  python -m unittest -v
"""

from evote.errors import RejectedAction
from evote.models import BallotChoice, CandidateId, ElectionId, PositionId
from evote.services import ballots, elections
from tests.support import ServiceTestCase, sample_draft


class CastVote(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.voter_id, self.voter = self.register_voter()
        self.election = elections.create_election(self.db, self.admin, sample_draft())
        elections.open_election(self.db, self.official, self.election)
        self.positions = elections.view_ballot(self.db, self.voter, self.election)

    def choice(self, position: int = 0, candidate: int = 0) -> BallotChoice:
        p = self.positions[position]
        return BallotChoice(self.election, p.id, p.candidates[candidate].id)

    def assert_denied(self, token, choice: BallotChoice, reason: str) -> None:
        ballots_before = self.count("ballots")
        with self.assertRaises(RejectedAction) as denied:
            ballots.cast_vote(self.db, token, choice)
        self.assertEqual(denied.exception.reason_code, reason)
        self.assertEqual(self.count("ballots"), ballots_before)
        self.assertEqual(self.last_event()[3:], ("denied", reason))

    def test_vote_is_recorded_without_naming_the_candidate(self) -> None:
        ballots.cast_vote(self.db, self.voter, self.choice())
        self.assertEqual(self.count("ballots"), 1)
        self.assertEqual(self.count("participation"), 1)
        self.assertEqual(self.last_event(), ("cast_vote", self.voter_id, self.election, "success", None))

    def test_one_vote_per_position_but_every_position_counts(self) -> None:
        for index in range(len(self.positions)):
            ballots.cast_vote(self.db, self.voter, self.choice(index))
        self.assertEqual(self.count("ballots"), len(self.positions))
        self.assert_denied(self.voter, self.choice(0, 1), "already_voted")

    def test_invalid_election_ids_are_denied_and_logged_not_fatal(self) -> None:
        p = self.positions[0]
        for bad_id in (0, -1, 2**63):
            with self.subTest(bad_id=bad_id):
                self.assert_denied(
                    self.voter, BallotChoice(ElectionId(bad_id), p.id, p.candidates[0].id), "election_not_found"
                )
                self.assertIsNone(self.last_event()[2])  # Nonsense ID is logged as unknown.

    def test_candidate_must_belong_to_the_position(self) -> None:
        other = self.positions[1].candidates[0].id
        self.assert_denied(
            self.voter, BallotChoice(self.election, self.positions[0].id, other), "invalid_candidate"
        )
        self.assert_denied(
            self.voter, BallotChoice(self.election, PositionId(999), CandidateId(999)), "invalid_candidate"
        )

    def test_only_voters_can_vote(self) -> None:
        for token in (self.admin, self.official):
            with self.subTest(token=token):
                self.assert_denied(token, self.choice(), "access_denied")

    def test_draft_and_closed_elections_refuse_votes(self) -> None:
        draft = elections.create_election(self.db, self.admin, sample_draft("Later"))
        p = self.positions[0]
        self.assert_denied(self.voter, BallotChoice(draft, p.id, p.candidates[0].id), "election_not_open")
        elections.close_election(self.db, self.official, self.election)
        self.assert_denied(self.voter, self.choice(), "election_not_open")

    def test_disabled_voter_cannot_vote(self) -> None:
        with self.db:
            self.db.execute("UPDATE accounts SET enabled = 0 WHERE id = ?", (self.voter_id,))
        self.assert_denied(self.voter, self.choice(), "access_denied")
