"""The demo tools: accounts only in an empty database, and the one-step demo start."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from demo import __main__ as launcher
from demo import seed_accounts
from evote.models import Role
from evote.services import auth
from evote.store import database, integrity

SHARED = "a shared demo password"


class DemoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "demo-data" / "evote.db"
        # Keep the audit key beside this test database, not wherever the shell points.
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(integrity.AUDIT_KEY_ENVIRONMENT_VARIABLE, None)
        os.environ.pop("EVOTE_DB", None)


class DemoAccountsTest(DemoTestCase):
    def run_tool(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = seed_accounts.main(["--db", str(self.path), *arguments])
        return status, output.getvalue()

    def test_accounts_log_in_with_their_roles_and_a_second_run_is_refused(self) -> None:
        status, output = self.run_tool("--password", SHARED)
        self.assertEqual(status, 0, output)

        db = database.open_database(self.path)
        self.addCleanup(db.close)
        database.verify_database(db)
        expected = {"demo-admin": Role.ADMIN, "demo-official": Role.OFFICIAL}
        expected.update({username: Role.VOTER for username, _, _ in seed_accounts.VOTERS})
        for username, role in expected.items():
            session = auth.login(db, username, SHARED)
            self.assertEqual(session.role, role, username)
            auth.logout(db, session.token)
        # The tool's own login was closed again.
        self.assertEqual(db.execute("SELECT count(*) FROM sessions WHERE revoked_at IS NULL").fetchone()[0], 0)

        accounts_file = self.path.parent / seed_accounts.ACCOUNTS_FILE
        listing = accounts_file.read_text(encoding="utf-8")
        for username in expected:
            self.assertIn(username, listing)
        # Long shared passwords get a wide enough column.
        self.assertIn(f"{SHARED}  Alice Chen", listing)
        self.assertIn(f"--db {self.path} web", listing)

        status, output = self.run_tool("--password", SHARED)
        self.assertEqual(status, 1)
        self.assertIn("already has accounts", output)
        self.assertEqual(db.execute("SELECT count(*) FROM accounts").fetchone()[0], len(expected))

    def test_short_shared_password_is_refused_before_anything_is_created(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            self.run_tool("--password", "short")
        self.assertEqual(stopped.exception.code, 2)
        self.assertFalse(self.path.exists())

    def test_generated_passwords_are_random_and_long_enough(self) -> None:
        passwords = {seed_accounts.new_password() for _ in range(50)}
        self.assertEqual(len(passwords), 50)
        for password in passwords:
            self.assertRegex(password, r"\ADemo-[A-HJ-NP-Za-km-np-z2-9]{4}-[A-HJ-NP-Za-km-np-z2-9]{4}\Z")
            self.assertGreaterEqual(len(password), 10)


class LauncherTest(DemoTestCase):
    """python -m demo, with the server start replaced by a stand-in."""

    def start(self, *arguments: str) -> tuple[int, str, mock.Mock]:
        output = io.StringIO()
        with mock.patch.object(launcher.cli, "main", return_value=0) as server, contextlib.redirect_stdout(output):
            status = launcher.main(["--db", str(self.path), "--no-browser", *arguments])
        return status, output.getvalue(), server

    def accounts(self, path: Path) -> int:
        db = database.open_database(path)
        try:
            return db.execute("SELECT count(*) FROM accounts").fetchone()[0]
        finally:
            db.close()

    def test_first_start_creates_the_accounts_and_later_starts_reuse_them(self) -> None:
        status, output, server = self.start("--password", SHARED)
        self.assertEqual(status, 0, output)
        self.assertIn("Created 6 demo accounts.", output)
        self.assertIn("demo-admin", output)
        server.assert_called_once_with(["--db", str(self.path), "web", "--port", "8765", "--no-browser"])
        listing = (self.path.parent / seed_accounts.ACCOUNTS_FILE).read_text(encoding="utf-8")

        status, output, server = self.start()
        self.assertEqual(status, 0, output)
        self.assertNotIn("Created 6 demo accounts", output)
        self.assertIn("demo-official", output)
        server.assert_called_once()
        self.assertEqual(self.accounts(self.path), 6)
        self.assertEqual((self.path.parent / seed_accounts.ACCOUNTS_FILE).read_text(encoding="utf-8"), listing)

    def test_fresh_moves_the_old_data_aside_and_starts_clean(self) -> None:
        self.start("--password", SHARED)
        status, output, server = self.start("--fresh", "--password", SHARED)
        self.assertEqual(status, 0, output)
        server.assert_called_once()
        backups = list(self.path.parent.glob("backup-*"))
        self.assertEqual(len(backups), 1)
        kept = {file.name for file in backups[0].iterdir()}
        self.assertLessEqual({"evote.db", "audit.key", "audit.key.checkpoint", seed_accounts.ACCOUNTS_FILE}, kept)
        self.assertEqual(self.accounts(self.path), 6)
        self.assertEqual(self.accounts(backups[0] / "evote.db"), 6)

    def test_a_file_that_cannot_move_puts_everything_back(self) -> None:
        self.start("--password", SHARED)
        before = sorted(file.name for file in self.path.parent.iterdir())
        real_rename = Path.rename
        calls = []

        def in_use(source: Path, target: Path) -> Path:
            calls.append(source)
            if len(calls) == 2:
                raise PermissionError("The file is in use.")
            return real_rename(source, target)

        with mock.patch.object(Path, "rename", in_use):
            status, output, server = self.start("--fresh")
        self.assertEqual(status, 1)
        self.assertIn("nothing was changed", output)
        server.assert_not_called()
        self.assertEqual(sorted(file.name for file in self.path.parent.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
