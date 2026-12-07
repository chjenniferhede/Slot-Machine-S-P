from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from sqlite3 import Connection
import stat

from evote.errors import ServiceUnavailable
from evote.store import audit_schema, auth_schema, ballots, election_schema, integrity

SCHEMA_VERSION = 1


def _check_private_path(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected_type(info.st_mode):
        raise ServiceUnavailable("Unexpected database path type.")

    if os.name == "posix":
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ServiceUnavailable("Database path permissions are unsafe.")


def open_database(path: Path) -> Connection:
    path = path.expanduser().absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_private_path(path.parent, directory=True)

    # Create new database files with private permissions before SQLite opens them.
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(descriptor)

    _check_private_path(path)
    # SQLite sidecars can hold copies of database pages.
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            _check_private_path(path.with_name(path.name + suffix))
        except FileNotFoundError:
            pass

    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        # REPLACE must still run the append-only delete triggers.
        connection.execute("PRAGMA recursive_triggers = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise ServiceUnavailable("SQLite foreign keys are unavailable.")
    except BaseException:
        connection.close()
        raise
    return connection


def migrate(connection: Connection) -> None:
    with write_transaction(connection):
        # Check the version under the write lock so startups can safely overlap.
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            raise ServiceUnavailable("Unsupported database schema version.")

        auth_schema.create_auth_tables(connection)
        election_schema.create_election_tables(connection)
        audit_schema.create_audit_tables(connection)
        for statement in ballots.BALLOT_SCHEMA:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 1")
        _verify_schema(connection)


@contextmanager
def write_transaction(connection: Connection) -> Iterator[Connection]:
    # Take the write lock before checking conditions that another writer can change.
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.commit()
    except BaseException:
        if connection.in_transaction:
            connection.rollback()
        raise


@contextmanager
def read_snapshot(connection: Connection) -> Iterator[Connection]:
    # The first read fixes the snapshot until rollback releases it.
    connection.execute("BEGIN")
    try:
        yield connection
    finally:
        connection.rollback()


def _verify_schema(connection: Connection) -> None:
    # Compare definitions too, so a missing constraint or trigger fails startup.
    schema = dict(connection.execute("SELECT name, sql FROM sqlite_schema"))
    statements = (
        auth_schema.AUTH_SCHEMA + election_schema.ELECTION_SCHEMA
        + audit_schema.AUDIT_SCHEMA + ballots.BALLOT_SCHEMA
    )
    for statement in statements:
        expected = statement.replace(" IF NOT EXISTS", "", 1)
        name = expected.split()[2]
        if schema.get(name) != expected:
            raise ServiceUnavailable("Database schema does not match the bundled definitions.")


def verify_database(connection: Connection) -> None:
    # Audit verification may update its checkpoint. Serialize it with writers.
    with write_transaction(connection):
        _verify_schema(connection)
        if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ServiceUnavailable("SQLite integrity check failed.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ServiceUnavailable("Database contains broken references.")
        integrity.verify_ballots(connection)
        integrity.verify_audit_chain(connection)
