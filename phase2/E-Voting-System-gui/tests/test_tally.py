"""Tests for tallying a closed election.

Run from the repository root:  python -m unittest -v

store.ballots.count_ballots is still being written, so these tests stand in
fixed vote counts for it. Once it exists, end-to-end tests can cast real votes.
"""

import unittest
from unittest import mock

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import Candidate, CandidateId, Position, PositionId
from evote.services import elections, tally
from evote.store import elections as election_store
from tests.support import ServiceTestCase, sample_draft

COUNT_BALLOTS = "evote.store.ballots.count_ballots"


def position(*candidate_ids: int) -> Position:
    return Position(
        PositionId(1),
        "Mayor",
        tuple(Candidate(CandidateId(i), f"Candidate {i}", "Party") for i in candidate_ids),
    )


class RankPosition(unittest.TestCase):
    def test_clear_winner(self) -> None:
        result = tally.rank_position(position(1, 2, 3), {1: 4, 2: 7, 3: 1})
        self.assertEqual(result.leaders, (2,))
        self.assertEqual([c.votes for c in result.counts], [4, 7, 1])

    def test_tie_lists_every_co_leader(self) -> None:
        self.assertEqual(tally.rank_position(position(1, 2, 3), {1: 5, 2: 5, 3: 2}).leaders, (1, 2))

    def test_no_votes_means_no_winner_but_every_candidate_shows_zero(self) -> None:
        result = tally.rank_position(position(1, 2), {})
        self.assertEqual(result.leaders, ())
        self.assertEqual([c.votes for c in result.counts], [0, 0])

    def test_counts_for_other_positions_are_ignored(self) -> None:
        self.assertEqual(tally.rank_position(position(1, 2), {1: 1, 2: 3, 99: 50}).leaders, (2,))

    def test_impossible_counts_fail_closed(self) -> None:
        for bad in (-1, 1.5, "3", True):
            with self.subTest(count=bad), self.assertRaises(ServiceUnavailable):
                tally.rank_position(position(1, 2), {1: bad})


class TallyElection(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.election_id = elections.create_election(self.db, self.admin, sample_draft())
        self.positions = election_store.load_positions(self.db, self.election_id)

    def close(self) -> None:
        elections.open_election(self.db, self.official, self.election_id)
        elections.close_election(self.db, self.official, self.election_id)

    def test_results_only_after_close(self) -> None:
        with mock.patch(COUNT_BALLOTS) as count_ballots:
            with self.assertRaises(RejectedAction) as caught:
                tally.tally_election(self.db, self.official, self.election_id)  # Draft.
            self.assertEqual(caught.exception.reason_code, "election_not_closed")
            elections.open_election(self.db, self.official, self.election_id)
            with self.assertRaises(RejectedAction):
                tally.tally_election(self.db, self.official, self.election_id)  # Still open.
            count_ballots.assert_not_called()  # No early peeking at totals.

    def test_official_gets_winners_ties_and_empty_positions(self) -> None:
        self.close()
        mayor, treasurer, sandwich = self.positions
        counts = {
            mayor.candidates[0].id: 5,
            mayor.candidates[1].id: 3,
            treasurer.candidates[0].id: 2,
            treasurer.candidates[1].id: 2,
        }
        with mock.patch(COUNT_BALLOTS, return_value=counts):
            results = tally.tally_election(self.db, self.official, self.election_id)
        self.assertEqual([r.position.title for r in results], ["Mayor", "Treasurer", "Best Sandwich"])
        self.assertEqual(results[0].leaders, (mayor.candidates[0].id,))
        self.assertEqual(len(results[1].leaders), 2)
        self.assertEqual(results[2].leaders, ())
        self.assertEqual(self.last_event(), ("tally", self.official_id, self.election_id, "success", None))

    def test_only_officials_can_tally(self) -> None:
        self.close()
        _, voter = self.register_voter()
        with mock.patch(COUNT_BALLOTS, return_value={}):
            for token in (self.admin, voter):
                with self.subTest(token=token[:6]), self.assertRaises(RejectedAction) as caught:
                    tally.tally_election(self.db, token, self.election_id)
                self.assertEqual(caught.exception.reason_code, "access_denied")

    def test_ballots_for_unknown_candidates_stop_the_tally(self) -> None:
        self.close()
        events_before = self.count("audit_events")
        with mock.patch(COUNT_BALLOTS, return_value={CandidateId(9999): 1}):
            with self.assertRaises(ServiceUnavailable):
                tally.tally_election(self.db, self.official, self.election_id)
        self.assertEqual(self.count("audit_events"), events_before)  # Nothing was released or committed.


if __name__ == "__main__":
    unittest.main()
