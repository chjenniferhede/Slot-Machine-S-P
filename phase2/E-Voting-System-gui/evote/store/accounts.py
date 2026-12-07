from dataclasses import dataclass
from datetime import datetime, timedelta
from sqlite3 import Connection

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import AccountId, Principal, Role, VoterRegistration

FAILURE_LIMIT = 5
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_DURATION = timedelta(minutes=15)


@dataclass(frozen=True)
class CredentialRecord:
    principal: Principal
    password_hash: str
    enabled: bool


def find_credentials(db: Connection, normalized_username: str) -> CredentialRecord | None:
    # Calls and callers: services.auth.login calls this with the key from security.normalize_username.
    # OWASP 2025: A05, A07, A08
    row = db.execute(
        "SELECT id, role, password_hash, enabled FROM accounts WHERE username = ?",
        (normalized_username,),
    ).fetchone()
    if row is None:
        return None
    account_id, role, password_hash, enabled = row
    try:
        return CredentialRecord(Principal(AccountId(account_id), Role(role)), password_hash, bool(enabled))
    except ValueError as error:
        raise ServiceUnavailable("Stored account role is invalid.") from error


def _insert_account(db: Connection, username: str, role: Role, password_hash: str) -> AccountId:
    # Calls and callers: insert_voter and insert_privileged_account call this with the encoded hash
    # from security.hash_password.
    # OWASP 2025: A05, A07, A08
    row = db.execute(
        """
        INSERT INTO accounts (username, role, password_hash) VALUES (?, ?, ?)
        ON CONFLICT(username) DO NOTHING RETURNING id
        """,
        (username, role.value, password_hash),
    ).fetchone()
    if row is None:
        raise RejectedAction("Username already exists.", "duplicate_username")
    return AccountId(row[0])


def insert_voter(db: Connection, registration: VoterRegistration, identity_key: str, password_hash: str) -> AccountId:
    # Calls and callers: services.voters.register_voter calls this inside its audited transaction and
    # receives the new AccountId.
    # OWASP 2025: A05, A06, A07, A08
    account_id = _insert_account(db, registration.username, Role.VOTER, password_hash)
    cursor = db.execute(
        """
        INSERT INTO voter_registrations (account_id, full_name, date_of_birth, identity_key)
        VALUES (?, ?, ?, ?) ON CONFLICT(identity_key) DO NOTHING
        """,
        (account_id, registration.full_name, registration.date_of_birth.isoformat(), identity_key),
    )
    if cursor.rowcount != 1:
        raise RejectedAction("Voter already registered.", "duplicate_voter")
    return account_id


def insert_privileged_account(db: Connection, username: str, role: Role, password_hash: str) -> AccountId:
    # Calls and callers: services.auth.seed_privileged_account calls this inside its audited
    # transaction.
    # OWASP 2025: A01, A05, A07
    if role is not Role.ADMIN and role is not Role.OFFICIAL:
        raise RejectedAction("Invalid provisioning role.", "invalid_role")
    return _insert_account(db, username, role, password_hash)


def is_login_locked(db: Connection, username_key: str, now: datetime) -> bool:
    # Calls and callers: services.auth.login calls this before verifying a password.
    # OWASP 2025: A05, A07
    row = db.execute(
        "SELECT locked_until FROM login_failures WHERE username_key = ?",
        (username_key,),
    ).fetchone()
    return row is not None and row[0] is not None and row[0] > now.timestamp()


def record_login_failure(db: Connection, username_key: str, now: datetime) -> None:
    # Calls and callers: services.auth.login calls this before sending the denial to audit.run_audited
    # so it commits with the denial event.
    # OWASP 2025: A05, A07, A09, A10
    row = db.execute(
        "SELECT failures, window_until FROM login_failures WHERE username_key = ?",
        (username_key,),
    ).fetchone()
    if row is None or row[1] <= now.timestamp():
        failures = 1
        window_until = (now + FAILURE_WINDOW).timestamp()
    else:
        failures = row[0] + 1
        window_until = row[1]

    locked_until = (now + LOCK_DURATION).timestamp() if failures >= FAILURE_LIMIT else None
    if locked_until is not None:
        window_until = locked_until
    db.execute(
        """
        INSERT INTO login_failures (username_key, failures, window_until, locked_until)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(username_key) DO UPDATE SET failures = excluded.failures,
            window_until = excluded.window_until, locked_until = excluded.locked_until
        """,
        (username_key, failures, window_until, locked_until),
    )


def clear_login_failures(db: Connection, username_key: str) -> None:
    # Calls and callers: services.auth.login calls this on success before issuing a session.
    # OWASP 2025: A05, A07
    db.execute("DELETE FROM login_failures WHERE username_key = ?", (username_key,))


def is_registered(db: Connection, account_id: AccountId) -> bool:
    # Calls and callers: services.ballots.cast_vote and services.elections.view_ballot call this with
    # the authenticated AccountId.
    # OWASP 2025: A01, A05, A06
    return db.execute(
        """
        SELECT 1 FROM voter_registrations JOIN accounts ON accounts.id = voter_registrations.account_id
        WHERE account_id = ? AND accounts.enabled = 1 AND accounts.role = 'voter'
        """,
        (account_id,),
    ).fetchone() is not None
