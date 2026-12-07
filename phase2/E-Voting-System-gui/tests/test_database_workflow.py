from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import BallotChoice, Role, VoterRegistration
from evote.services import auth, ballots, elections, tally
from evote.services.voters import register_voter
from evote.store import database
from tests.support import PASSWORD, sample_draft


class DatabaseWorkflow(unittest.TestCase):
    def test_reopen_tally_and_detect_ballot_changes(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "private" / "evote.db"
            db = database.open_database(path)
            try:
                database.migrate(db)
                database.verify_database(db)
                auth.seed_privileged_account(db, "admin", PASSWORD, Role.ADMIN)
                auth.seed_privileged_account(db, "official", PASSWORD, Role.OFFICIAL)
                admin = auth.login(db, "admin", PASSWORD).token
                official = auth.login(db, "official", PASSWORD).token
                registration = VoterRegistration("Ada Voter", date(1990, 1, 1), "ada")
                register_voter(db, admin, registration, PASSWORD)
                voter = auth.login(db, "ada", PASSWORD).token

                election = elections.create_election(db, admin, sample_draft())
                elections.open_election(db, official, election)
                position = elections.view_ballot(db, voter, election)[0]
                candidate = position.candidates[0]
                choice = BallotChoice(election, position.id, candidate.id)
                ballots.cast_vote(db, voter, choice)

                with self.assertRaises(RejectedAction) as duplicate:
                    ballots.cast_vote(db, voter, choice)
                self.assertEqual(duplicate.exception.reason_code, "already_voted")

                elections.close_election(db, official, election)
                with self.assertRaises(RejectedAction) as closed:
                    ballots.cast_vote(db, voter, choice)
                self.assertEqual(closed.exception.reason_code, "election_not_open")
            finally:
                db.close()

            # Reopen before tallying to check that the records and keys persisted.
            db = database.open_database(path)
            try:
                database.migrate(db)
                database.verify_database(db)
                results = tally.tally_election(db, official, election)
                self.assertEqual(results[0].leaders, (candidate.id,))
                self.assertEqual(results[0].counts[0].votes, 1)

                # Removing both records still leaves the authenticated total.
                with database.write_transaction(db):
                    db.execute("DROP TRIGGER ballots_no_delete")
                    db.execute("DELETE FROM ballots")
                    db.execute("DELETE FROM participation")
                with self.assertRaises(ServiceUnavailable):
                    tally.tally_election(db, official, election)
            finally:
                db.close()
