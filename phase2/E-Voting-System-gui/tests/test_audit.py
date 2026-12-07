"""Tests for the append-only audit log.

Run from the repository root:  python -m unittest -v

Each test uses a fresh temporary database and key folder, so nothing touches
real data. The schema is created directly here because database.migrate is
still being written; once it exists these tests can call it instead.
"""

import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import AccountId, Role, SessionToken, VoterRegistration
from evote.services import audit, auth, security
from evote.store import accounts, integrity
from evote.store.audit_schema import create_audit_tables
from evote.store.auth_schema import create_auth_tables
from evote.store.database import write_transaction

ADMIN_PASSWORD = "admin password for tests 1"
VOTER_PASSWORD = "voter password for tests 1"


class AuditTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        key_folder = self.folder / "keys"
        key_folder.mkdir(mode=0o700)
        self.key_path = key_folder / "audit.key"
        environment = mock.patch.dict(os.environ, {integrity.AUDIT_KEY_ENVIRONMENT_VARIABLE: str(self.key_path)})
        environment.start()
        self.addCleanup(environment.stop)
        self.db = self.connect(self.folder / "evote.db")
        with write_transaction(self.db) as tx:
            create_auth_tables(tx)
            create_audit_tables(tx)

    def connect(self, path: Path) -> sqlite3.Connection:
        db = sqlite3.connect(path, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        self.addCleanup(db.close)
        return db

    # --- helpers ---------------------------------------------------------

    def rows(self) -> list[tuple]:
        return self.db.execute(
            "SELECT sequence, action, actor_id, election_id, outcome, reason_code FROM audit_events ORDER BY sequence"
        ).fetchall()

    def last_row(self) -> tuple:
        return self.rows()[-1]

    def seed_admin(self, username: str = "admin1") -> AccountId:
        return auth.seed_privileged_account(self.db, username, ADMIN_PASSWORD, Role.ADMIN)

    def admin_session(self) -> tuple[AccountId, SessionToken]:
        admin_id = self.seed_admin()
        return admin_id, auth.login(self.db, "admin1", ADMIN_PASSWORD).token

    def add_voter(self) -> AccountId:
        # The voter service is not built yet, so insert the account directly.
        registration = VoterRegistration("Ada Voter", date(1990, 1, 1), "voter1")
        with write_transaction(self.db) as tx:
            return accounts.insert_voter(tx, registration, "ada voter|1990-01-01", security.hash_password(VOTER_PASSWORD))

    def drop_append_only_triggers(self) -> None:
        # Simulates an attacker editing the database file directly.
        self.db.execute("DROP TRIGGER audit_events_no_update")
        self.db.execute("DROP TRIGGER audit_events_no_delete")

    def view(self, token: SessionToken, after: int = 0, limit: int = 20) -> tuple[audit.AuditEvent, ...]:
        return audit.view_audit(self.db, token, after_sequence=after, limit=limit)


class RecordsActions(AuditTestCase):
    def test_seed_is_logged(self) -> None:
        self.seed_admin()
        self.assertEqual(self.rows(), [(1, "seed_account", None, None, "success", None)])

    def test_failed_login_is_logged_with_the_lockout_counter(self) -> None:
        self.seed_admin()
        with self.assertRaises(RejectedAction):
            auth.login(self.db, "admin1", "this is the wrong password")
        self.assertEqual(self.last_row(), (2, "login", None, None, "denied", "login_failed"))
        # The failure counter committed together with its audit event.
        self.assertEqual(self.db.execute("SELECT failures FROM login_failures").fetchone(), (1,))

    def test_successful_login_and_logout_name_the_actor(self) -> None:
        admin_id, token = self.admin_session()
        self.assertEqual(self.last_row(), (2, "login", admin_id, None, "success", None))
        auth.logout(self.db, token)
        self.assertEqual(self.last_row(), (3, "logout", admin_id, None, "success", None))

    def test_log_has_no_columns_for_votes_or_identity(self) -> None:
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(audit_events)")}
        self.assertEqual(
            columns,
            {"sequence", "at", "action", "actor_id", "election_id", "outcome", "reason_code", "prev_tag", "tag"},
        )

    def test_secrets_never_reach_the_log(self) -> None:
        _, token = self.admin_session()
        with self.assertRaises(RejectedAction):
            auth.login(self.db, "admin1", "this is the wrong password")
        dump = repr(self.db.execute("SELECT * FROM audit_events").fetchall())
        for secret in (ADMIN_PASSWORD, "this is the wrong password", "admin1", token):
            self.assertNotIn(secret, dump)


class AdminOnlyView(AuditTestCase):
    def test_admin_can_view_and_the_view_itself_is_logged(self) -> None:
        admin_id, token = self.admin_session()
        page = self.view(token)
        self.assertEqual([event.action for event in page], [audit.Action.SEED_ACCOUNT, audit.Action.LOGIN])
        self.assertEqual(self.last_row(), (3, "view_audit", admin_id, None, "success", None))

    def test_voter_is_denied_and_the_attempt_is_logged(self) -> None:
        self.seed_admin()
        voter_id = self.add_voter()
        voter_token = auth.login(self.db, "voter1", VOTER_PASSWORD).token
        with self.assertRaises(RejectedAction) as caught:
            self.view(voter_token)
        self.assertEqual(caught.exception.reason_code, "access_denied")
        self.assertEqual(self.last_row()[1:], ("view_audit", voter_id, None, "denied", "access_denied"))

    def test_bad_token_is_denied_and_logged_without_an_actor(self) -> None:
        self.seed_admin()
        with self.assertRaises(RejectedAction):
            self.view(SessionToken("not-a-real-token"))
        self.assertEqual(self.last_row()[1:], ("view_audit", None, None, "denied", "access_denied"))

    def test_logged_out_admin_is_denied(self) -> None:
        admin_id, token = self.admin_session()
        auth.logout(self.db, token)
        with self.assertRaises(RejectedAction):
            self.view(token)
        self.assertEqual(self.last_row()[1:], ("view_audit", None, None, "denied", "access_denied"))

    def test_pages_follow_sequence_order(self) -> None:
        _, token = self.admin_session()  # rows 1-2
        first = self.view(token, after=0, limit=1)  # logs row 3
        second = self.view(token, after=1, limit=2)  # logs row 4
        self.assertEqual([event.action for event in first], [audit.Action.SEED_ACCOUNT])
        self.assertEqual([event.action for event in second], [audit.Action.LOGIN, audit.Action.VIEW_AUDIT])

    def test_invalid_page_request_is_denied_and_logged(self) -> None:
        admin_id, token = self.admin_session()
        for bad_limit in (0, -1, audit.MAX_PAGE_SIZE + 1):
            with self.subTest(limit=bad_limit), self.assertRaises(RejectedAction):
                self.view(token, limit=bad_limit)
        self.assertEqual(self.last_row()[1:], ("view_audit", admin_id, None, "denied", "invalid_audit_page"))


class AppendOnly(AuditTestCase):
    def test_database_refuses_updates(self) -> None:
        self.seed_admin()
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE audit_events SET outcome = 'denied'")

    def test_database_refuses_deletes(self) -> None:
        self.seed_admin()
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM audit_events")


class DetectsTampering(AuditTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin_id, self.token = self.admin_session()  # rows 1-2
        with self.assertRaises(RejectedAction):
            auth.login(self.db, "admin1", "this is the wrong password")  # row 3

    def assert_view_fails_closed(self) -> None:
        count_before = len(self.rows())
        with self.assertRaises(ServiceUnavailable):
            self.view(self.token)
        self.assertEqual(len(self.rows()), count_before, "a failed view must not be committed")

    def test_untouched_log_verifies(self) -> None:
        self.assertEqual(len(self.view(self.token)), 3)

    def test_edited_row_is_detected(self) -> None:
        # Attacker hides the failed login by flipping it to a success.
        self.drop_append_only_triggers()
        self.db.execute("UPDATE audit_events SET outcome = 'success', reason_code = NULL WHERE sequence = 3")
        self.assert_view_fails_closed()

    def test_deleted_row_is_detected(self) -> None:
        self.drop_append_only_triggers()
        self.db.execute("DELETE FROM audit_events WHERE sequence = 2")
        self.assert_view_fails_closed()

    def test_reordered_rows_are_detected(self) -> None:
        self.drop_append_only_triggers()
        self.db.execute("UPDATE audit_events SET sequence = 99 WHERE sequence = 2")
        self.db.execute("UPDATE audit_events SET sequence = 2 WHERE sequence = 3")
        self.db.execute("UPDATE audit_events SET sequence = 3 WHERE sequence = 99")
        self.assert_view_fails_closed()

    def test_cut_off_tail_is_detected(self) -> None:
        self.view(self.token)  # Checkpoint now remembers row 3 as verified.
        self.drop_append_only_triggers()
        self.db.execute("DELETE FROM audit_events WHERE sequence >= 3")
        self.assert_view_fails_closed()

    def test_restoring_an_older_database_copy_is_detected(self) -> None:
        old_copy = self.connect(self.folder / "old.db")
        self.db.backup(old_copy)  # Snapshot with rows 1-3.
        self.view(self.token)  # Adds row 4 and checkpoints row 3.
        self.view(self.token)  # Adds row 5 and checkpoints row 4.
        old_copy.backup(self.db)  # Attacker rolls the database back.
        self.assert_view_fails_closed()

    def test_wrong_key_is_detected(self) -> None:
        self.key_path.unlink()
        descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(descriptor, os.urandom(integrity.KEY_LENGTH))
        os.close(descriptor)
        self.assert_view_fails_closed()

    def test_deleted_checkpoint_is_detected(self) -> None:
        integrity._checkpoint_path(self.key_path).unlink()
        self.assert_view_fails_closed()


class FailsClosed(AuditTestCase):
    def test_action_is_rolled_back_when_the_key_is_missing(self) -> None:
        self.seed_admin()
        self.key_path.unlink()
        with self.assertRaises(ServiceUnavailable):
            auth.seed_privileged_account(self.db, "admin2", ADMIN_PASSWORD, Role.ADMIN)
        # No record means no action: the second account was never created.
        self.assertIsNone(accounts.find_credentials(self.db, "admin2"))
        self.assertEqual(len(self.rows()), 1)

    @unittest.skipUnless(os.name == "posix", "file mode bits only exist on Linux and macOS")
    def test_key_readable_by_others_is_refused(self) -> None:
        self.seed_admin()
        os.chmod(self.key_path, 0o644)
        with self.assertRaises(ServiceUnavailable):
            auth.seed_privileged_account(self.db, "admin2", ADMIN_PASSWORD, Role.ADMIN)
        self.assertIsNone(accounts.find_credentials(self.db, "admin2"))

    @unittest.skipUnless(os.name == "posix", "file mode bits only exist on Linux and macOS")
    def test_key_file_is_created_owner_only(self) -> None:
        self.seed_admin()
        self.assertEqual(self.key_path.stat().st_mode & 0o777, 0o600)

    def test_fresh_system_verifies_before_any_key_exists(self) -> None:
        self.assertFalse(self.key_path.exists())
        with write_transaction(self.db) as tx:
            integrity.verify_audit_chain(tx)  # Must not raise or create anything.
        self.assertFalse(self.key_path.exists())

    def test_events_must_be_written_inside_a_transaction(self) -> None:
        event = audit.AuditEvent(audit.Action.LOGIN, datetime.now(timezone.utc), None, None, "success")
        with self.assertRaises(ServiceUnavailable):
            audit.run_audited(self.db, event, None)

    def test_malformed_events_are_refused(self) -> None:
        now = datetime.now(timezone.utc)
        bad_events = {
            "unknown outcome": audit.AuditEvent(audit.Action.LOGIN, now, None, None, "ok"),
            "denied without a reason": audit.AuditEvent(audit.Action.LOGIN, now, None, None, "denied"),
            "free-form reason": audit.AuditEvent(audit.Action.LOGIN, now, None, None, "denied", "Alice typed hunter2"),
            "success with a reason": audit.AuditEvent(audit.Action.LOGIN, now, None, None, "success", "login_failed"),
            "time without a zone": audit.AuditEvent(audit.Action.LOGIN, datetime.now(), None, None, "success"),
            "boolean actor": audit.AuditEvent(audit.Action.LOGIN, now, True, None, "success"),
            "zero election": audit.AuditEvent(audit.Action.LOGIN, now, None, 0, "success"),
            "unknown action": audit.AuditEvent("drop_tables", now, None, None, "success"),
        }
        for label, event in bad_events.items():
            with self.subTest(label), self.assertRaises(ServiceUnavailable):
                with write_transaction(self.db) as tx:
                    audit.run_audited(tx, event, None)
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
