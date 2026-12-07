"""Tests for voter registration by Election Admins.

Run from the repository root:  python -m unittest -v
"""

import unittest
from datetime import date, datetime, timedelta

from evote.errors import RejectedAction
from evote.models import Role, VoterRegistration
from evote.services import auth, voters
from evote.store import accounts
from tests.support import PASSWORD, ServiceTestCase


class RegisterVoter(ServiceTestCase):
    def voter_accounts(self) -> int:
        return self.db.execute("SELECT count(*) FROM accounts WHERE role = 'voter'").fetchone()[0]

    def test_registered_voter_can_log_in(self) -> None:
        voter_id, _ = self.register_voter(name="  ada   Voter ")
        session = auth.login(self.db, "voter1", PASSWORD)
        self.assertEqual(session.role, Role.VOTER)
        stored = self.db.execute(
            "SELECT full_name, date_of_birth, identity_key FROM voter_registrations WHERE account_id = ?", (voter_id,)
        ).fetchone()
        self.assertEqual(stored, ("ada Voter", "1990-01-01", "ada voter|1990-01-01"))

    def test_audit_records_the_admin_but_no_personal_data(self) -> None:
        voters.register_voter(self.db, self.admin, VoterRegistration("Ada Voter", date(1990, 1, 1), "voter1"), PASSWORD)
        # The newest row is the registration (login has not happened yet).
        self.assertEqual(self.last_event(), ("register_voter", self.admin_id, None, "success", None))
        dump = repr(self.db.execute("SELECT * FROM audit_events").fetchall())
        for private in ("Ada", "1990", "voter1", PASSWORD):
            self.assertNotIn(private, dump)

    def test_same_person_cannot_register_twice(self) -> None:
        self.register_voter(username="voter1", name="Ada Voter")
        with self.assertRaises(RejectedAction) as caught:
            voters.register_voter(
                self.db, self.admin, VoterRegistration("  ADA   voter", date(1990, 1, 1), "voter2"), PASSWORD
            )
        self.assertEqual(caught.exception.reason_code, "duplicate_voter")
        # The second account was rolled back, not left behind without a registration.
        self.assertIsNone(accounts.find_credentials(self.db, "voter2"))
        self.assertEqual(self.voter_accounts(), 1)
        self.assertEqual(self.last_event(), ("register_voter", self.admin_id, None, "denied", "duplicate_voter"))

    def test_same_name_with_a_different_birthday_is_a_different_voter(self) -> None:
        self.register_voter(username="voter1", born=date(1990, 1, 1))
        self.register_voter(username="voter2", born=date(1991, 1, 1))
        self.assertEqual(self.voter_accounts(), 2)

    def test_username_must_be_unique(self) -> None:
        self.register_voter(username="voter1", name="Ada Voter")
        with self.assertRaises(RejectedAction) as caught:
            voters.register_voter(self.db, self.admin, VoterRegistration("Bob Voter", date(1980, 5, 5), "voter1"), PASSWORD)
        self.assertEqual(caught.exception.reason_code, "duplicate_username")
        self.assertEqual(self.voter_accounts(), 1)

    def test_bad_input_is_refused_and_nothing_is_saved(self) -> None:
        tomorrow = date.today() + timedelta(days=1)
        bad = {
            "empty name": (VoterRegistration("", date(1990, 1, 1), "v1"), PASSWORD),
            "spaces-only name": (VoterRegistration("   ", date(1990, 1, 1), "v1"), PASSWORD),
            "escape code in name": (VoterRegistration("Ada\x1b[2J", date(1990, 1, 1), "v1"), PASSWORD),
            "name too long": (VoterRegistration("x" * 101, date(1990, 1, 1), "v1"), PASSWORD),
            "born tomorrow": (VoterRegistration("Ada Voter", tomorrow, "v1"), PASSWORD),
            "born before 1900": (VoterRegistration("Ada Voter", date(1899, 12, 31), "v1"), PASSWORD),
            "datetime, not a date": (VoterRegistration("Ada Voter", datetime(1990, 1, 1), "v1"), PASSWORD),
            "username with spaces": (VoterRegistration("Ada Voter", date(1990, 1, 1), "bad name"), PASSWORD),
            "short password": (VoterRegistration("Ada Voter", date(1990, 1, 1), "v1"), "short"),
        }
        for label, (registration, password) in bad.items():
            with self.subTest(label), self.assertRaises(RejectedAction):
                voters.register_voter(self.db, self.admin, registration, password)
        self.assertEqual(self.voter_accounts(), 0)
        self.assertEqual(self.count("voter_registrations"), 0)

    def test_only_admins_can_register(self) -> None:
        _, voter = self.register_voter(username="voter1")
        for token in (self.official, voter):
            with self.subTest(token=token[:6]), self.assertRaises(RejectedAction) as caught:
                voters.register_voter(self.db, token, VoterRegistration("Eve", date(1990, 1, 1), "eve1"), PASSWORD)
            self.assertEqual(caught.exception.reason_code, "access_denied")
        self.assertIsNone(accounts.find_credentials(self.db, "eve1"))


if __name__ == "__main__":
    unittest.main()
