from datetime import datetime, timezone
from sqlite3 import Connection

from evote.models import AccountId, Principal, Role


def insert_session(db: Connection, token_digest: bytes, account_id: AccountId, expires_at: datetime) -> None:
    # Calls and callers: services.auth.login passes the token digest, account ID and expiry inside the
    # audited transaction.
    # OWASP 2025: A04, A05, A07, A08
    db.execute(
        "INSERT INTO sessions (token_digest, account_id, expires_at) VALUES (?, ?, ?)",
        (token_digest, account_id, expires_at.timestamp()),
    )


def find_principal(db: Connection, token_digest: bytes, now: datetime) -> Principal | None:
    # Calls and callers: services.auth.require_role and services.audit._session_actor call this with a
    # token digest and current UTC time.
    # OWASP 2025: A01, A05, A07
    row = db.execute(
        """
        SELECT accounts.id, accounts.role
        FROM sessions JOIN accounts ON accounts.id = sessions.account_id
        WHERE sessions.token_digest = ? AND sessions.expires_at > ?
              AND sessions.revoked_at IS NULL AND accounts.enabled = 1
        """,
        (token_digest, now.timestamp()),
    ).fetchone()
    if row is None:
        return None
    account_id, role = row
    try:
        return Principal(AccountId(account_id), Role(role))
    except ValueError:
        return None


def revoke_session(db: Connection, token_digest: bytes) -> None:
    # Calls and callers: services.auth.logout calls this before audit.run_audited with the token
    # digest.
    # OWASP 2025: A05, A07, A08
    db.execute(
        "UPDATE sessions SET revoked_at = ? WHERE token_digest = ? AND revoked_at IS NULL",
        (datetime.now(timezone.utc).timestamp(), token_digest),
    )
