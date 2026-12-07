"""Shared setup for service tests: a fresh database with an Admin and an Official logged in."""

import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from evote.models import AccountId, CandidateDraft, ElectionDraft, PositionDraft, Role, SessionToken, VoterRegistration
from evote.services import auth, voters
from evote.store import integrity
from evote.store.audit_schema import create_audit_tables
from evote.store.auth_schema import create_auth_tables
from evote.store.ballots import BALLOT_SCHEMA
from evote.store.database import write_transaction
from evote.store.election_schema import create_election_tables

PASSWORD = "a long test password 123"


def sample_draft(title: str = "City Election") -> ElectionDraft:
    return ElectionDraft(
        title,
        (
            PositionDraft("Mayor", (CandidateDraft("Ada Lovelace", "Analytical"), CandidateDraft("Alan Turing", "Computing"))),
            PositionDraft("Treasurer", (CandidateDraft("Grace Hopper", "Navy"), CandidateDraft("Edsger Dijkstra", "Structured"))),
            PositionDraft(
                "Best Sandwich",
                (CandidateDraft("Subway", "Chain"), CandidateDraft("Jersey Mike's", "Chain"), CandidateDraft("Firehouse Subs", "Chain")),
            ),
        ),
    )


class ServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        key_folder = folder / "keys"
        key_folder.mkdir(mode=0o700)
        environment = mock.patch.dict(
            os.environ, {integrity.AUDIT_KEY_ENVIRONMENT_VARIABLE: str(key_folder / "audit.key")}
        )
        environment.start()
        self.addCleanup(environment.stop)

        self.db = sqlite3.connect(folder / "evote.db", isolation_level=None)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.addCleanup(self.db.close)
        with write_transaction(self.db) as tx:
            create_auth_tables(tx)
            create_audit_tables(tx)
            create_election_tables(tx)
            for statement in BALLOT_SCHEMA:
                tx.execute(statement)

        self.admin_id = auth.seed_privileged_account(self.db, "admin1", PASSWORD, Role.ADMIN)
        self.official_id = auth.seed_privileged_account(self.db, "official1", PASSWORD, Role.OFFICIAL)
        self.admin = auth.login(self.db, "admin1", PASSWORD).token
        self.official = auth.login(self.db, "official1", PASSWORD).token

    def register_voter(
        self, username: str = "voter1", name: str = "Ada Voter", born: date = date(1990, 1, 1)
    ) -> tuple[AccountId, SessionToken]:
        voter_id = voters.register_voter(self.db, self.admin, VoterRegistration(name, born, username), PASSWORD)
        return voter_id, auth.login(self.db, username, PASSWORD).token

    def last_event(self) -> tuple:
        """(action, actor_id, election_id, outcome, reason_code) of the newest audit row."""
        return self.db.execute(
            "SELECT action, actor_id, election_id, outcome, reason_code FROM audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()

    def count(self, table: str) -> int:
        return self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # Test-only, fixed table names.
