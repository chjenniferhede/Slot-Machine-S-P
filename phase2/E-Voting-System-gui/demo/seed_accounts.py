"""Create a set of demo accounts in a new, empty database, for presentations.

    python -m demo.seed_accounts                 random passwords
    python -m demo.seed_accounts --password "a shared demo password"
    python -m demo.seed_accounts --db demo-data/evote.db

Creates one Election Admin, one District Official and four registered voters.
Every account is created through the system's own services, exactly as the
seed command and the Admin's "Register a voter" would create it, so the same
rules apply and every step appears in the audit log.

This is a demonstration tool, not part of the voting system:

* It uses the same database as the program (--db, else $EVOTE_DB, else
  evote-data/evote.db), so `python -m evote web` sees the accounts at once.
* It refuses a database that already has accounts, so accounts with known
  passwords are never added next to real ones.
* Passwords are random unless --password is given. They are printed once and
  written to demo-accounts.txt next to the database (ignored by Git).
"""

import argparse
import os
import secrets
import sys
from datetime import date, datetime
from pathlib import Path

from evote.cli import DATABASE_ENVIRONMENT_VARIABLE, DEFAULT_DATABASE_PATH, _local_database_path
from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import Role, VoterRegistration
from evote.services import auth, voters
from evote.services.security import MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH
from evote.store import database

ADMIN = ("demo-admin", Role.ADMIN)
OFFICIAL = ("demo-official", Role.OFFICIAL)
VOTERS = (
    ("alice", "Alice Chen", date(1990, 4, 12)),
    ("bob", "Bob Martinez", date(1985, 9, 30)),
    ("carol", "Carol Johnson", date(2001, 1, 15)),
    ("dave", "Dave Okafor", date(1978, 6, 2)),
)
ROLE_NAMES = {Role.ADMIN: "Election Admin", Role.OFFICIAL: "District Official", Role.VOTER: "Voter"}
ACCOUNTS_FILE = "demo-accounts.txt"

# No look-alike characters (0/O, 1/l/I), so a password can be read off a screen.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


def new_password() -> str:
    def chunk() -> str:
        return "".join(secrets.choice(_ALPHABET) for _ in range(4))

    return f"Demo-{chunk()}-{chunk()}"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m demo.seed_accounts", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--db",
        type=_local_database_path,
        default=None,
        help=f"database file (default: ${DATABASE_ENVIRONMENT_VARIABLE} or {DEFAULT_DATABASE_PATH})",
    )
    parser.add_argument(
        "--password", type=_shared_password, help="one password for every demo account (at least 10 characters)"
    )
    return parser


def _shared_password(text: str) -> str:
    # Checked up front so a bad password never leaves half the accounts created.
    if not (MIN_PASSWORD_LENGTH <= len(text) and len(text.encode("utf-8", "replace")) <= MAX_PASSWORD_BYTES):
        raise argparse.ArgumentTypeError(f"the password must have at least {MIN_PASSWORD_LENGTH} characters")
    return text


def write_accounts_file(path: Path, rows: list[tuple[str, str, str, str]], db_path: Path, shared: bool) -> None:
    width = max(len(username) for _, username, _, _ in rows) + 2
    secret = max(16, max(len(password) for _, _, password, _ in rows) + 2)
    lines = [
        "Demo accounts. For demonstrations only.",
        f"Database: {db_path}",
        f"Created:  {datetime.now().isoformat(timespec='seconds')}",
        "",
        f"{'Role':<19}{'Username':<{width}}{'Password':<{secret}}Registered as",
    ]
    lines += [f"{role:<19}{username:<{width}}{password:<{secret}}{detail}".rstrip() for role, username, password, detail in rows]
    if shared:
        lines += ["", "(All accounts share the password given with --password.)"]
    lines += ["", "Start the browser interface with the same database:", f"  python -m evote --db {db_path} web", ""]
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def create_demo_accounts(db_path: Path, shared_password: str | None = None) -> list[tuple[str, str, str, str]]:
    """Create the accounts; return (role, username, password, registered-as) rows."""
    db = database.open_database(db_path)
    try:
        database.migrate(db)
        database.verify_database(db)
        if db.execute("SELECT count(*) FROM accounts").fetchone()[0]:
            raise RejectedAction(
                "This database already has accounts. Demo accounts are only added to a new, empty "
                "database, so known demo passwords never sit next to real ones. Use a new --db path."
            )

        rows = []
        passwords = {}
        for username, role in (ADMIN, OFFICIAL):
            password = shared_password or new_password()
            auth.seed_privileged_account(db, username, password, role)
            passwords[username] = password
            rows.append((ROLE_NAMES[role], username, password, ""))

        # Voters are registered the way an Admin registers them: through a login.
        session = auth.login(db, ADMIN[0], passwords[ADMIN[0]])
        try:
            for username, full_name, born in VOTERS:
                password = shared_password or new_password()
                voters.register_voter(db, session.token, VoterRegistration(full_name, born, username), password)
                rows.append((ROLE_NAMES[Role.VOTER], username, password, f"{full_name}, born {born.isoformat()}"))
        finally:
            auth.logout(db, session.token)
        return rows
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        path = arguments.db
        if path is None:
            path = _local_database_path(os.environ.get(DATABASE_ENVIRONMENT_VARIABLE, DEFAULT_DATABASE_PATH))
        rows = create_demo_accounts(path, arguments.password)
    except argparse.ArgumentTypeError as error:
        print(f"Configuration problem: {error}.")
        return 2
    except RejectedAction as error:
        print(error.args[0] if error.args else "That was not allowed.")
        return 1
    except ServiceUnavailable:
        print("The system is unavailable right now. Nothing further was changed.")
        return 1

    accounts_file = path.expanduser().absolute().parent / ACCOUNTS_FILE
    write_accounts_file(accounts_file, rows, path, shared=arguments.password is not None)
    print(f"Created {len(rows)} demo accounts in {path}:\n")
    print(accounts_file.read_text(encoding="utf-8").split("\n\n", 1)[1])
    print(f"Saved to {accounts_file} (keep it private; it is ignored by Git).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
