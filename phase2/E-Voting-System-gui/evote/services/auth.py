from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from evote.errors import RejectedAction
from evote.models import AccountId, Principal, Role, Session, SessionToken
from evote.services import audit, security
from evote.store import accounts, sessions
from evote.store.database import write_transaction

SESSION_LIFETIME = timedelta(minutes=30)
UNKNOWN_LOGIN_KEY = "unknown"


def _find_login_account(db: Connection, username: str) -> accounts.CredentialRecord | None:
    try:
        normalized = security.normalize_username(username)
    except RejectedAction:
        return None
    return accounts.find_credentials(db, normalized)


def _authenticate(db: Connection, username: str, password: str, now: datetime) -> tuple[Session, AccountId]:
    account = _find_login_account(db, username)
    # Unknown usernames share one counter to avoid creating a row per guess.
    failure_key = UNKNOWN_LOGIN_KEY
    if account is not None:
        failure_key = f"account:{account.principal.account_id}"
    if accounts.is_login_locked(db, failure_key, now):
        raise RejectedAction("Invalid username or password.", "login_locked")

    # Use a dummy hash when the account is missing or disabled.
    if account is not None and account.enabled:
        candidate_hash = account.password_hash
    else:
        candidate_hash = security.dummy_password_hash()

    matches = security.verify_password(password, candidate_hash)

    if account is None or not account.enabled or not matches:
        accounts.record_login_failure(db, failure_key, now)
        raise RejectedAction("Invalid username or password.", "login_failed")

    accounts.clear_login_failures(db, failure_key)
    token = security.new_session_token()
    expires_at = now + SESSION_LIFETIME
    account_id = account.principal.account_id
    # The database stores the digest. The caller gets the original token.
    sessions.insert_session(db, security.digest_session_token(token), account_id, expires_at)
    return Session(token, account.principal.role, expires_at), account_id


def _auth_event(action: audit.Action, actor_id: AccountId | None, denial: RejectedAction | None) -> audit.AuditEvent:
    outcome = "success"
    reason_code = None
    if denial is not None:
        outcome = "denied"
        reason_code = denial.reason_code

    return audit.AuditEvent(
        action=action,
        at=datetime.now(timezone.utc),
        actor_id=actor_id,
        election_id=None,
        outcome=outcome,
        reason_code=reason_code,
    )


def login(db: Connection, username: str, password: str) -> Session:
    denial = None
    session = None
    actor_id = None
    with write_transaction(db) as tx:
        try:
            session, actor_id = _authenticate(tx, username, password, datetime.now(timezone.utc))
        except RejectedAction as error:
            # Commit the failed-attempt counter and audit event before returning the denial.
            denial = error
        event = _auth_event(audit.Action.LOGIN, actor_id, denial)
        result = audit.run_audited(tx, event, session)
    if denial is not None:
        raise denial
    assert result is not None
    return result


def require_role(db: Connection, token: SessionToken, role: Role) -> Principal:
    digest = security.digest_session_token(token)
    principal = sessions.find_principal(db, digest, datetime.now(timezone.utc))
    if principal is None or principal.role is not role:
        raise RejectedAction("Access denied.", "access_denied")
    return principal


def logout(db: Connection, token: SessionToken) -> None:
    denial = None
    actor_id = None
    with write_transaction(db) as tx:
        try:
            digest = security.digest_session_token(token)
        except RejectedAction as error:
            denial = error
        else:
            principal = sessions.find_principal(tx, digest, datetime.now(timezone.utc))
            if principal is not None:
                actor_id = principal.account_id
            # Capture the actor before revoking the session.
            sessions.revoke_session(tx, digest)
        event = _auth_event(audit.Action.LOGOUT, actor_id, denial)
        audit.run_audited(tx, event, None)
    if denial is not None:
        raise denial


def _provision(db: Connection, username: str, password: str, role: Role) -> AccountId:
    if role is not Role.ADMIN and role is not Role.OFFICIAL:
        raise RejectedAction("Invalid provisioning role.", "invalid_role")
    normalized = security.normalize_username(username)
    password_hash = security.hash_password(password)
    return accounts.insert_privileged_account(db, normalized, role, password_hash)


def seed_privileged_account(db: Connection, username: str, password: str, role: Role) -> AccountId:
    """Provision an account from the trusted local CLI seed command."""
    denial = None
    account_id = None
    with write_transaction(db) as tx:
        try:
            account_id = _provision(tx, username, password, role)
        except RejectedAction as error:
            denial = error
        event = _auth_event(audit.Action.SEED_ACCOUNT, None, denial)
        result = audit.run_audited(tx, event, account_id)
    if denial is not None:
        raise denial
    assert result is not None
    return result
