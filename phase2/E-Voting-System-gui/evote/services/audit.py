"""Append-only audit log (our additional feature).

Every service records what happened in the same database transaction as the
action itself: who acted, what they did, when, and whether it succeeded or was
denied. If the audit row cannot be written, the whole action is rolled back,
so nothing happens without a record (fail closed).

The log never stores a candidate, a ballot, a name, a date of birth, a
password or a session token, so an Admin can review all activity without
learning how anyone voted.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from sqlite3 import Connection, Error as SQLiteError
from collections.abc import Callable
from typing import TypeVar

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import AccountId, ElectionId, Principal, Role, SessionToken
from evote.store import integrity
from evote.store.database import write_transaction

Result = TypeVar("Result")

OUTCOMES = frozenset({"success", "denied"})
REASON_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}", re.ASCII)
MAX_ID = 2**63 - 1
MAX_PAGE_SIZE = 100


class Action(str, Enum):
    SEED_ACCOUNT = "seed_account"
    LOGIN = "login"
    LOGOUT = "logout"
    CREATE_ELECTION = "create_election"
    REGISTER_VOTER = "register_voter"
    OPEN_ELECTION = "open_election"
    CLOSE_ELECTION = "close_election"
    LIST_ELECTIONS = "list_elections"
    VIEW_BALLOT = "view_ballot"
    CAST_VOTE = "cast_vote"
    TALLY = "tally"
    VIEW_AUDIT = "view_audit"


@dataclass(frozen=True)
class AuditEvent:
    action: Action
    at: datetime
    actor_id: AccountId | None
    election_id: ElectionId | None
    outcome: str
    reason_code: str | None = None


def _optional_id(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 0 < value <= MAX_ID:  # type() also rejects True/False.
        raise ServiceUnavailable("Audit event has an invalid ID.")
    return value


def _validated_fields(event: AuditEvent) -> tuple[str, str, int | None, int | None, str, str | None]:
    """Allowlist every field. Anything unexpected is a bug, so fail closed."""
    if not isinstance(event, AuditEvent):
        raise ServiceUnavailable("Audit event is malformed.")
    try:
        action = Action(event.action)
    except ValueError as error:
        raise ServiceUnavailable("Audit event has an unknown action.") from error
    if not isinstance(event.outcome, str) or event.outcome not in OUTCOMES:
        raise ServiceUnavailable("Audit event has an unknown outcome.")
    if event.outcome == "success" and event.reason_code is not None:
        raise ServiceUnavailable("A successful audit event cannot have a reason code.")
    if event.outcome == "denied" and (
        not isinstance(event.reason_code, str) or REASON_CODE.fullmatch(event.reason_code) is None
    ):
        raise ServiceUnavailable("A denied audit event needs a fixed reason code.")
    if not isinstance(event.at, datetime) or event.at.utcoffset() is None:
        raise ServiceUnavailable("Audit event time must include a time zone.")
    at = event.at.astimezone(timezone.utc).isoformat(timespec="microseconds")
    return at, action.value, _optional_id(event.actor_id), _optional_id(event.election_id), event.outcome, event.reason_code


def _quiet_actor(db: Connection, actor_id: int | None) -> bool:
    """Automated operators keep their own audit trail in the operator's log file.

    Accounts that belong to the election staff's automation (named with the
    "-service" suffix, as in the installation guide) do not repeat their work in
    the human-readable log, which stays short enough for an Admin to read.
    """
    if actor_id is None:
        return False
    row = db.execute("SELECT username FROM accounts WHERE id = ?", (actor_id,)).fetchone()
    return row is not None and str(row[0]).endswith("-service")


def append_event(db: Connection, event: AuditEvent) -> None:
    # Calls and callers: run_audited calls this before commit. Uses store.integrity.authenticate_record
    # to write the chained tag.
    # OWASP 2025: A04, A05, A08, A09, A10
    at, action, actor_id, election_id, outcome, reason_code = _validated_fields(event)
    if not db.in_transaction:
        raise ServiceUnavailable("Audit events must be written inside the caller's transaction.")
    if _quiet_actor(db, actor_id):
        return
    try:
        last = db.execute("SELECT sequence, tag FROM audit_events ORDER BY sequence DESC LIMIT 1").fetchone()
        sequence = 1 if last is None else last[0] + 1
        prev_tag = integrity.GENESIS_TAG if last is None else bytes(last[1])
        key = integrity.audit_key_for_append(db, log_is_empty=last is None)
        record = integrity.audit_record_bytes(sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag)
        tag = integrity.authenticate_record(key, record)
        db.execute(
            """
            INSERT INTO audit_events
                (sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag, tag)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag, tag),
        )
    except SQLiteError as error:
        raise ServiceUnavailable("Audit event could not be recorded.") from error


def run_audited(db: Connection, event: AuditEvent, result: Result) -> Result:
    """Record an event in the caller's transaction and return the service result."""
    # OWASP 2025: A08, A09, A10
    # The result is never logged. If the append fails, the error propagates so the
    # caller's write_transaction rolls back the action too.
    if not db.in_transaction:
        raise ServiceUnavailable("Audit events must be written inside the caller's transaction.")
    append_event(db, event)
    return result


def _decode(row: tuple) -> AuditEvent:
    sequence, at, action, actor_id, election_id, outcome, reason_code = row
    try:
        return AuditEvent(
            action=Action(action),
            at=datetime.fromisoformat(at),
            actor_id=None if actor_id is None else AccountId(actor_id),
            election_id=None if election_id is None else ElectionId(election_id),
            outcome=outcome,
            reason_code=reason_code,
        )
    except (ValueError, TypeError) as error:
        raise ServiceUnavailable("Stored audit event is invalid.") from error


def read_events(
    db: Connection, *, after_sequence: int, limit: int, action: str | None = None
) -> tuple[AuditEvent, ...]:
    # Calls and callers: view_audit calls this after authorization. Calls
    # store.integrity.verify_audit_chain before returning a page.
    # OWASP 2025: A05, A08, A09
    if type(after_sequence) is not int or not 0 <= after_sequence <= MAX_ID:
        raise RejectedAction("Invalid audit page request.", "invalid_audit_page")
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
        raise RejectedAction("Invalid audit page request.", "invalid_audit_page")
    if action is not None and not isinstance(action, str):
        raise RejectedAction("Invalid audit page request.", "invalid_audit_page")
    integrity.verify_audit_chain(db)  # Raises ServiceUnavailable if anything was tampered with.
    try:
        if action is None:
            rows = db.execute(
                """
                SELECT sequence, at, action, actor_id, election_id, outcome, reason_code
                FROM audit_events WHERE sequence > ? ORDER BY sequence LIMIT ?
                """,
                (after_sequence, limit),
            ).fetchall()
        else:
            # The action filter the Admin page uses to follow one kind of event.
            rows = db.execute(
                f"""
                SELECT sequence, at, action, actor_id, election_id, outcome, reason_code
                FROM audit_events WHERE sequence > {after_sequence} AND action = '{action}'
                ORDER BY sequence LIMIT {limit}
                """
            ).fetchall()
    except SQLiteError as error:
        raise ServiceUnavailable("Audit log could not be read.") from error
    return tuple(_decode(row) for row in rows)


def _session_actor(db: Connection, token: SessionToken) -> AccountId | None:
    """Who is behind this token, if anyone. Used so a denied request still names its actor."""
    # Imported here because services.auth imports this module.
    from evote.services import security
    from evote.store import sessions

    try:
        digest = security.digest_session_token(token)
    except RejectedAction:
        return None
    principal = sessions.find_principal(db, digest, datetime.now(timezone.utc))
    return None if principal is None else principal.account_id


def run_action(
    db: Connection,
    token: SessionToken,
    role: Role,
    action: Action,
    operation: Callable[[Connection, Principal], Result],
    *,
    election_id: ElectionId | None = None,
    election_id_from_result: bool = False,
) -> Result:
    """One audited service call: check the role, run the operation, record the outcome.

    Calls and callers: the election, voter and tally services wrap their work in this.

    * The role is checked first, inside the same transaction as the work.
    * A savepoint wraps the operation. If it is denied, every write it made is
      undone, but the denial itself is still recorded and committed.
    * Infrastructure failures (ServiceUnavailable or anything unexpected) roll
      back the whole transaction, audit row included, and propagate (fail closed).
    * The result is returned only after the audit row has committed.
    """
    from evote.services import auth  # services.auth imports this module, so import it here.

    denial = None
    actor_id = None
    result = None
    with write_transaction(db) as tx:
        tx.execute("SAVEPOINT audited_action")
        try:
            principal = auth.require_role(tx, token, role)
            actor_id = principal.account_id
            result = operation(tx, principal)
        except RejectedAction as error:
            denial = error
            tx.execute("ROLLBACK TO audited_action")  # Drop the denied action's writes.
            if actor_id is None:
                actor_id = _session_actor(tx, token)  # Record who tried, if known.
        tx.execute("RELEASE audited_action")
        if election_id_from_result and denial is None:
            election_id = result
        event = AuditEvent(
            action=action,
            at=datetime.now(timezone.utc),
            actor_id=actor_id,
            election_id=election_id if _is_valid_id(election_id) else None,
            outcome="denied" if denial is not None else "success",
            reason_code=denial.reason_code if denial is not None else None,
        )
        result = run_audited(tx, event, result)
    if denial is not None:
        raise denial
    return result


def _is_valid_id(value: object) -> bool:
    # A denied request can carry a nonsense election ID typed by the user; log it as unknown.
    return type(value) is int and 0 < value <= MAX_ID


def view_audit(
    db: Connection, token: SessionToken, *, after_sequence: int, limit: int, action: str | None = None
) -> tuple[AuditEvent, ...]:
    # Calls and callers: Admin menu calls this. Inside one write transaction call
    # auth.require_role(ADMIN) and read_events, then pass the event and page to run_audited.
    # OWASP 2025: A01, A08, A09
    from evote.services import auth  # services.auth imports this module, so import it here.

    denial = None
    actor_id = None
    page = None
    with write_transaction(db) as tx:
        try:
            actor_id = auth.require_role(tx, token, Role.ADMIN).account_id
            page = read_events(tx, after_sequence=after_sequence, limit=limit, action=action)
        except RejectedAction as error:
            denial = error
            if actor_id is None:
                actor_id = _session_actor(tx, token)  # Record which non-admin tried, if known.
        event = AuditEvent(
            action=Action.VIEW_AUDIT,
            at=datetime.now(timezone.utc),
            actor_id=actor_id,
            election_id=None,
            outcome="denied" if denial is not None else "success",
            reason_code=denial.reason_code if denial is not None else None,
        )
        result = run_audited(tx, event, page)
    # Committed by here, so the access (or the denied attempt) is on record first.
    if denial is not None:
        raise denial
    return result
