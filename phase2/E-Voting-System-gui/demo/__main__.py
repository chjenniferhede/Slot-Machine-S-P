"""Start the E-Voting demo in one step, with the demo accounts ready.

    python -m demo              start; create the demo accounts first if needed
    python -m demo --fresh      set the old data aside and start clean
    python -m demo --password "a shared demo password"

On Windows, double-click Start-Demo.cmd (or Start-Fresh-Demo.cmd) instead.

It uses the program's normal database (--db, else $EVOTE_DB, else
evote-data/evote.db), so `python -m evote web` and `python -m evote run` see
the same accounts and elections. In order:

1. With --fresh, the database and its key files move into a backup-<time>
   folder beside them. Nothing is deleted.
2. If the database has no accounts yet, the demo accounts are created (see
   demo/seed_accounts.py) and saved to demo-accounts.txt beside it.
3. The demo accounts are printed and the browser interface starts.
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from demo.seed_accounts import ACCOUNTS_FILE, _shared_password, create_demo_accounts, write_accounts_file
from evote import cli
from evote.errors import RejectedAction, ServiceUnavailable
from evote.store import database, integrity


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m demo", description="Start the E-Voting demo with the demo accounts ready.")
    parser.add_argument(
        "--db",
        type=cli._local_database_path,
        default=None,
        help=f"database file (default: ${cli.DATABASE_ENVIRONMENT_VARIABLE} or {cli.DEFAULT_DATABASE_PATH})",
    )
    parser.add_argument("--fresh", action="store_true", help="move the existing data to a backup folder and start with new demo accounts")
    parser.add_argument("--password", type=_shared_password, help="one password for every new demo account (at least 10 characters)")
    parser.add_argument("--port", type=cli._port, default=cli.DEFAULT_WEB_PORT, help=f"port for the browser interface (default: {cli.DEFAULT_WEB_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def data_files(db_path: Path) -> list[Path]:
    """The database and every file the program keeps with it."""
    folder = db_path.parent
    return [
        db_path,  # First: if a running server still holds it, nothing has moved yet.
        *(db_path.with_name(db_path.name + suffix) for suffix in ("-wal", "-shm", "-journal", ".ballot-key")),
        folder / integrity.DEFAULT_AUDIT_KEY_NAME,
        folder / f"{integrity.DEFAULT_AUDIT_KEY_NAME}.checkpoint",
        folder / ACCOUNTS_FILE,
    ]


def set_aside(db_path: Path) -> Path | None:
    """Move the data into backup-<time>/ beside it; return that folder, or None if there was no data.

    All or nothing: if one file cannot move, the ones already moved go back.
    """
    present = [file for file in data_files(db_path) if file.exists()]
    if not present:
        return None
    backup = db_path.parent / f"backup-{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(mode=0o700)
    moved: list[Path] = []
    try:
        for file in present:
            file.rename(backup / file.name)
            moved.append(file)
    except OSError:
        for file in reversed(moved):
            (backup / file.name).rename(file)
        backup.rmdir()
        raise
    return backup


def count_accounts(db_path: Path) -> int:
    db = database.open_database(db_path)
    try:
        database.migrate(db)
        database.verify_database(db)
        return db.execute("SELECT count(*) FROM accounts").fetchone()[0]
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        path = arguments.db
        if path is None:
            path = cli._local_database_path(os.environ.get(cli.DATABASE_ENVIRONMENT_VARIABLE, cli.DEFAULT_DATABASE_PATH))
    except argparse.ArgumentTypeError as error:
        print(f"Configuration problem: {error}.")
        return 2
    accounts_file = path.expanduser().absolute().parent / ACCOUNTS_FILE

    if arguments.fresh:
        if os.environ.get(integrity.AUDIT_KEY_ENVIRONMENT_VARIABLE, "").strip():
            print(f"--fresh cannot move the audit key named by ${integrity.AUDIT_KEY_ENVIRONMENT_VARIABLE}. Unset it, or use a new --db path.")
            return 2
        try:
            backup = set_aside(path.expanduser().absolute())
        except OSError:
            print("Could not move the old demo data, so nothing was changed. If the E-Voting server is still")
            print("running, stop it first (Ctrl-C in its window), then try again.")
            return 1
        if backup is not None:
            print(f"Old data moved to {backup} (nothing was deleted).")

    try:
        if count_accounts(path) == 0:
            rows = create_demo_accounts(path, arguments.password)
            write_accounts_file(accounts_file, rows, path, shared=arguments.password is not None)
            print(f"Created {len(rows)} demo accounts.")
        elif arguments.password is not None:
            print("Note: --password only applies to new accounts; the existing ones keep their passwords. Add --fresh to start over.")
    except RejectedAction as error:
        print(error.args[0] if error.args else "That was not allowed.")
        return 1
    except ServiceUnavailable:
        print("The demo data failed its integrity checks, so the demo did not start.")
        print("Start over with --fresh (on Windows: Start-Fresh-Demo.cmd); the old data is kept in a backup folder.")
        return 1

    print()
    if accounts_file.exists():
        print(accounts_file.read_text(encoding="utf-8").split("\n\nStart the browser")[0])
    else:
        print("This database already has accounts that the demo tool did not create, so there is no")
        print(f"{ACCOUNTS_FILE}. Log in with those accounts, or add --fresh for the demo accounts.")
    print()

    command = ["--db", str(path), "web", "--port", str(arguments.port)]
    if arguments.no_browser:
        command.append("--no-browser")
    sys.stdout.flush()  # Show the accounts now, even when output goes to a file or pipe.
    return cli.main(command)


if __name__ == "__main__":
    sys.exit(main())
