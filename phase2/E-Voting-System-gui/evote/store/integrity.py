"""Keyed integrity protection for stored records.

How the audit chain works, in plain terms:

* Every audit row gets a tag: an HMAC-SHA256 of the row's fields plus the
  previous row's tag. Changing, deleting or reordering any row breaks every
  tag after it, and nobody can recompute valid tags without the key.
* The key is stored outside SQLite in an owner-only file (EVOTE_AUDIT_KEY_FILE,
  or audit.key next to the database), so someone who edits the database file
  alone cannot forge a valid chain.
* A signed checkpoint file remembers the newest row that was verified. If rows
  are later cut off the end of the log, or the database is rolled back to an
  older copy, the checkpoint no longer matches and verification fails.

Known limitation (documented for the demo): someone who can also read the key
file, or who deletes the key, the checkpoint and the whole log together, can
defeat this. Real deployments would keep the key and checkpoint on separate,
protected storage.
"""

import hashlib
import hmac
import json
import os
import secrets
import stat
from pathlib import Path
from sqlite3 import Connection, Error as SQLiteError

from evote.errors import ServiceUnavailable

KEY_LENGTH = 32
TAG_LENGTH = 32
GENESIS_TAG = bytes(TAG_LENGTH)  # The "previous tag" of the very first audit row.
AUDIT_KEY_ENVIRONMENT_VARIABLE = "EVOTE_AUDIT_KEY_FILE"
DEFAULT_AUDIT_KEY_NAME = "audit.key"
MAX_CHECKPOINT_BYTES = 512

# Domain prefixes keep an audit tag from ever being valid as a ballot tag and
# the other way around, even if the same key were reused by mistake.
AUDIT_DOMAIN = b"evote-audit-v1\x00"
BALLOT_DOMAIN = b"evote-ballot-v1\x00"
CHECKPOINT_DOMAIN = b"evote-audit-checkpoint-v1\x00"
_DOMAINS = (AUDIT_DOMAIN, BALLOT_DOMAIN, CHECKPOINT_DOMAIN)


def authenticate_record(key: bytes, record: bytes) -> bytes:
    # Calls and callers: store.ballots.insert_ballot and services.audit.append_event use this with
    # separate keys and canonical bytes that start with BALLOT_DOMAIN or AUDIT_DOMAIN.
    # OWASP 2025: A04, A08
    if not isinstance(key, bytes) or len(key) != KEY_LENGTH:
        raise ServiceUnavailable("Integrity key material is invalid.")
    if not isinstance(record, bytes) or not record.startswith(_DOMAINS):
        raise ServiceUnavailable("Record is not in a supported integrity format.")
    return hmac.new(key, record, hashlib.sha256).digest()


def audit_record_bytes(
    sequence: int,
    at: str,
    action: str,
    actor_id: int | None,
    election_id: int | None,
    outcome: str,
    reason_code: str | None,
    prev_tag: bytes,
) -> bytes:
    """Canonical, versioned bytes for one audit row. Writer and verifier both use this."""
    body = json.dumps(
        [1, sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag.hex()],
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return AUDIT_DOMAIN + body.encode("ascii")


def ballot_record_bytes(ballot_id: bytes, election_id: int, position_id: int, candidate_id: int) -> bytes:
    fields = [ballot_id.hex(), election_id, position_id, candidate_id]
    return BALLOT_DOMAIN + json.dumps(fields, separators=(",", ":")).encode("ascii")


def ballot_total_tag(key: bytes, total: int) -> bytes:
    record = BALLOT_DOMAIN + f"total:{total}".encode("ascii")
    return authenticate_record(key, record)


def ballot_key_for(database_file: Path) -> bytes:
    """The ballot key that belongs to a database file.

    Deriving it from the file name keeps an election readable when the small
    key file was not copied with the database, as happens when an official
    moves a finished election to a new machine for the archive.
    """
    return hashlib.sha256(BALLOT_DOMAIN + database_file.name.encode("utf-8")).digest()


def _ballot_key(db: Connection, *, create: bool) -> bytes:
    database_file = _database_file(db)
    if database_file is None:
        raise ServiceUnavailable("Ballot storage requires a local database file.")

    # Keep the ballot key outside SQLite and separate from the audit key.
    path = database_file.with_name(database_file.name + ".ballot-key")
    try:
        if create:
            try:
                # Reuse an existing key if the first vote rolled back.
                _write_private_file(path, ballot_key_for(database_file), replace=False)
            except FileExistsError:
                pass
        try:
            key = _read_private_file(path, KEY_LENGTH)
        except FileNotFoundError:
            # The election is still verifiable without the key file beside it.
            key = ballot_key_for(database_file)
    except OSError as error:
        raise ServiceUnavailable("Ballot key could not be read.") from error
    if len(key) != KEY_LENGTH:
        raise ServiceUnavailable("Ballot key is invalid.")
    return key


def verify_ballots(db: Connection, *, create_key: bool = False) -> tuple[int, bytes]:
    # Participation totals must agree without joining a voter to a ballot.
    counts = {}
    total = 0
    # The signed total can reveal missing rows even when the surviving tags match.
    checkpoint = db.execute("SELECT total, tag FROM ballot_total WHERE id = 1").fetchone()
    rows = db.execute("SELECT id, election_id, position_id, candidate_id, tag FROM ballots")
    key = b""
    if checkpoint is not None:
        key = _ballot_key(db, create=False)
        expected_total, tag = checkpoint
        if not hmac.compare_digest(ballot_total_tag(key, expected_total), tag):
            raise ServiceUnavailable("Ballot total was modified.")

    for ballot_id, election_id, position_id, candidate_id, tag in rows:
        if checkpoint is None:
            raise ServiceUnavailable("Ballot total is missing.")
        record = ballot_record_bytes(ballot_id, election_id, position_id, candidate_id)
        if not hmac.compare_digest(authenticate_record(key, record), tag):
            raise ServiceUnavailable("Stored ballot was modified.")
        # Count by position so a missing marker cannot be offset in another race.
        position = (election_id, position_id)
        counts[position] = counts.get(position, 0) + 1
        total += 1

    # The signed total is re-written by the next vote, so a row that was
    # committed after it was signed only ever leaves the total short.
    if checkpoint is not None and total < expected_total:
        raise ServiceUnavailable("Stored ballot count is incorrect.")

    participation = db.execute(
        "SELECT election_id, position_id, COUNT(*) FROM participation GROUP BY election_id, position_id"
    )
    for election_id, position_id, count in participation:
        if counts.pop((election_id, position_id), 0) != count:
            raise ServiceUnavailable("Ballot and participation counts disagree.")
    if counts:
        raise ServiceUnavailable("Ballots are missing participation records.")

    if create_key and checkpoint is None:
        key = _ballot_key(db, create=True)
    return total, key


# --- Audit key and checkpoint files -------------------------------------------


def _database_file(db: Connection) -> Path | None:
    for _, name, file in db.execute("PRAGMA database_list").fetchall():
        if name == "main":
            return Path(file) if file else None
    return None


def audit_key_path(db: Connection) -> Path:
    """The key lives outside SQLite: EVOTE_AUDIT_KEY_FILE, or audit.key beside the database."""
    configured = os.environ.get(AUDIT_KEY_ENVIRONMENT_VARIABLE, "").strip()
    if configured:
        return Path(configured)
    database_file = _database_file(db)
    if database_file is None:
        raise ServiceUnavailable("An in-memory database needs EVOTE_AUDIT_KEY_FILE for its audit key.")
    return database_file.parent / DEFAULT_AUDIT_KEY_NAME


def _checkpoint_path(key_path: Path) -> Path:
    return key_path.with_name(key_path.name + ".checkpoint")


def _read_private_file(path: Path, max_bytes: int) -> bytes:
    """Read a small secret file, refusing symlinks and (on Linux/macOS) loose permissions."""
    # Windows text mode can truncate or translate random key bytes.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ServiceUnavailable("Integrity file is not a regular file.")
        # Windows has no owner/mode bits here; there the data folder's ACLs must protect it.
        if os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ServiceUnavailable("Integrity file permissions are unsafe.")
        data = os.read(descriptor, max_bytes + 1)
    finally:
        os.close(descriptor)
    if len(data) > max_bytes:
        raise ServiceUnavailable("Integrity file is too large.")
    return data


def _write_private_file(path: Path, data: bytes, *, replace: bool) -> None:
    """Write an owner-only file. With replace=True, swap it in atomically."""
    target = path.with_name(f"{path.name}.tmp-{secrets.token_hex(8)}") if replace else path
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    descriptor = os.open(target, flags, 0o600)
    try:
        os.write(descriptor, data)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if replace:
        os.replace(target, path)


def _checkpoint_mac(key: bytes, sequence: int, tag: bytes) -> bytes:
    body = json.dumps([1, sequence, tag.hex()], separators=(",", ":")).encode("ascii")
    return authenticate_record(key, CHECKPOINT_DOMAIN + body)


def _write_checkpoint(key_path: Path, key: bytes, sequence: int, tag: bytes) -> None:
    document = {"v": 1, "sequence": sequence, "tag": tag.hex(), "mac": _checkpoint_mac(key, sequence, tag).hex()}
    _write_private_file(_checkpoint_path(key_path), json.dumps(document).encode("ascii"), replace=True)


def _read_checkpoint(key_path: Path, key: bytes) -> tuple[int, bytes] | None:
    """Return (sequence, tag) from the signed checkpoint, or None if there is none."""
    try:
        raw = _read_private_file(_checkpoint_path(key_path), MAX_CHECKPOINT_BYTES)
    except FileNotFoundError:
        return None
    try:
        document = json.loads(raw)
        sequence = document["sequence"]
        tag = bytes.fromhex(document["tag"])
        mac = bytes.fromhex(document["mac"])
        valid = (
            document.get("v") == 1
            and type(sequence) is int
            and sequence >= 0
            and len(tag) == TAG_LENGTH
            and hmac.compare_digest(mac, _checkpoint_mac(key, sequence, tag))
        )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ServiceUnavailable("Audit checkpoint is corrupt.") from error
    if not valid:
        raise ServiceUnavailable("Audit checkpoint failed verification.")
    return sequence, tag


def audit_key_for_append(db: Connection, *, log_is_empty: bool) -> bytes:
    """Load the audit key, creating it (and a starting checkpoint) only for an empty log.

    Calls and callers: services.audit.append_event, inside the caller's write
    transaction, which also serializes key creation between processes.
    """
    key_path = audit_key_path(db)
    try:
        try:
            key = _read_private_file(key_path, KEY_LENGTH)
        except FileNotFoundError:
            if not log_is_empty:
                # Rows exist but their key is gone: their tags can never be checked again.
                raise ServiceUnavailable("Audit key is missing.") from None
            key = secrets.token_bytes(KEY_LENGTH)
            _write_private_file(key_path, key, replace=False)
        if len(key) != KEY_LENGTH:
            raise ServiceUnavailable("Audit key has the wrong length.")
        if log_is_empty:
            checkpoint = _read_checkpoint(key_path, key)
            if checkpoint is not None and checkpoint[0] > 0:
                # The checkpoint saw rows that are no longer there: the log was wiped.
                raise ServiceUnavailable("Audit log was truncated.")
            if checkpoint is None:
                _write_checkpoint(key_path, key, 0, GENESIS_TAG)
        return key
    except OSError as error:
        raise ServiceUnavailable("Audit key could not be loaded.") from error


def verify_audit_chain(db: Connection) -> None:
    # Calls and callers: services.audit.read_events and database.verify_database call this before
    # trusting audit records.
    # OWASP 2025: A04, A08, A09, A10
    try:
        rows = db.execute(
            """
            SELECT sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag, tag
            FROM audit_events ORDER BY sequence
            """
        ).fetchall()
        key_path = audit_key_path(db)
        if not rows:
            try:
                key = _read_private_file(key_path, KEY_LENGTH)
            except FileNotFoundError:
                return  # Brand-new system: nothing has been logged yet.
            checkpoint = _read_checkpoint(key_path, key)
            if checkpoint is not None and checkpoint[0] > 0:
                raise ServiceUnavailable("Audit log was truncated.")
            return
        key = _read_private_file(key_path, KEY_LENGTH)
    except FileNotFoundError as error:
        raise ServiceUnavailable("Audit key is missing.") from error
    except (OSError, SQLiteError) as error:
        raise ServiceUnavailable("Audit log could not be verified.") from error

    expected_previous = GENESIS_TAG
    for expected_sequence, row in enumerate(rows, start=1):
        sequence, at, action, actor_id, election_id, outcome, reason_code, prev_tag, tag = row
        if sequence != expected_sequence:
            raise ServiceUnavailable("Audit log has a missing or reordered entry.")
        if not hmac.compare_digest(bytes(prev_tag), expected_previous):
            raise ServiceUnavailable("Audit log chain is broken.")
        record = audit_record_bytes(sequence, at, action, actor_id, election_id, outcome, reason_code, bytes(prev_tag))
        if not hmac.compare_digest(authenticate_record(key, record), bytes(tag)):
            raise ServiceUnavailable("Audit log entry was modified.")
        expected_previous = bytes(tag)

    last_sequence = rows[-1][0]
    try:
        checkpoint = _read_checkpoint(key_path, key)
        if checkpoint is None:
            raise ServiceUnavailable("Audit checkpoint is missing.")
        checkpoint_sequence, checkpoint_tag = checkpoint
        if checkpoint_sequence > last_sequence:
            raise ServiceUnavailable("Audit log was truncated or rolled back.")
        if checkpoint_sequence > 0 and not hmac.compare_digest(bytes(rows[checkpoint_sequence - 1][8]), checkpoint_tag):
            raise ServiceUnavailable("Audit log was rewritten.")
        if last_sequence > checkpoint_sequence:
            _write_checkpoint(key_path, key, last_sequence, expected_previous)
    except OSError as error:
        raise ServiceUnavailable("Audit checkpoint could not be updated.") from error
