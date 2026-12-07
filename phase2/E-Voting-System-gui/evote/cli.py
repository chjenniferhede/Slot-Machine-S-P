"""Command-line interface: login screen, role menus and the local seed command.

    python -m evote                      Start the interactive login screen.
    python -m evote seed --role admin --username NAME
                                         Create an Admin or District Official account.
    python -m evote web [--port 8765] [--no-browser]
                                         Start the browser interface (evote/web/server.py).
    All accept --db PATH (or the EVOTE_DB environment variable).

This layer only collects input and displays output. It makes no election
decisions: every rule is enforced by the services, which the CLI calls with
the session token. No database transaction is ever open while waiting for the
user, because services open and finish their own transactions per call.

Text that came from users or the database is passed through _safe() before it
is printed, so stored terminal escape sequences cannot affect the screen.
"""

import argparse
import getpass
import os
import sys
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from sqlite3 import Connection

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import (
    BallotChoice,
    CandidateDraft,
    ElectionDraft,
    ElectionId,
    ElectionSummary,
    PositionDraft,
    PositionResult,
    Role,
    Session,
    VoterRegistration,
)
from evote.services import audit, auth, ballots, elections, tally, voters
from evote.store import database

DEFAULT_DATABASE_PATH = "evote-data/evote.db"
DATABASE_ENVIRONMENT_VARIABLE = "EVOTE_DB"
DEFAULT_WEB_PORT = 8765

# Input bounds. These only keep keyboard input a sane size; the services
# decide what is actually valid.
MAX_FIELD_LENGTH = 200
MAX_PASSWORD_LENGTH = 1024
MAX_COUNT = 50
MAX_ELECTION_ID = 2**63 - 1
MAX_PROMPT_ATTEMPTS = 3
MAX_LOGIN_ATTEMPTS = 5
AUDIT_PAGE_SIZE = 20
MAX_DISPLAY_LENGTH = 200

CANCEL_WORD = "cancel"
GENERIC_REJECTION = "That action was not allowed."
GENERIC_LOGIN_FAILURE = "Login failed. Check your username and password."


class _Cancelled(Exception):
    """The user typed 'cancel' or ran out of attempts at a prompt."""


# --- Output helpers ----------------------------------------------------------


def _safe(value: object, max_length: int = MAX_DISPLAY_LENGTH) -> str:
    """Make text safe to print: no control or formatting characters, bounded length."""
    text = str(value)
    if len(text) > max_length:
        text = text[:max_length] + "..."
    cleaned = []
    for character in text:
        category = unicodedata.category(character)
        # "C*" covers escape sequences, newlines and invisible direction overrides.
        cleaned.append("?" if category.startswith("C") or category in ("Zl", "Zp") else character)
    return "".join(cleaned)


def _rejection_message(error: RejectedAction) -> str:
    """Show the service's public message if it supplied one, never the reason code."""
    if error.args and isinstance(error.args[0], str) and error.args[0].strip():
        return _safe(error.args[0])
    return GENERIC_REJECTION


def _report_operational_failure(where: str, error: BaseException) -> None:
    """Redacted sink: the fixed location and the exception type only, never its text."""
    try:
        print(f"[evote] operational failure during {where}: {type(error).__name__}", file=sys.stderr)
    except Exception:
        pass


# --- Input helpers -----------------------------------------------------------


def _ask(label: str, *, required: bool = True, max_length: int = MAX_FIELD_LENGTH) -> str:
    """Read one bounded line. Typing 'cancel' raises _Cancelled."""
    for _ in range(MAX_PROMPT_ATTEMPTS):
        text = input(label)
        if len(text) > max_length:
            print(f"That is too long (maximum {max_length} characters).")
            continue
        text = text.strip()
        if text.lower() == CANCEL_WORD:
            raise _Cancelled
        if required and not text:
            print(f"This cannot be empty. Type '{CANCEL_WORD}' to go back.")
            continue
        return text
    print("Too many invalid entries.")
    raise _Cancelled


def _ask_number(label: str, low: int, high: int) -> int:
    for _ in range(MAX_PROMPT_ATTEMPTS):
        text = _ask(label, max_length=20)
        if text.isascii() and text.isdigit() and low <= int(text) <= high:
            return int(text)
        print(f"Enter a whole number from {low} to {high}.")
    print("Too many invalid entries.")
    raise _Cancelled


def _ask_date(label: str) -> date:
    for _ in range(MAX_PROMPT_ATTEMPTS):
        text = _ask(label, max_length=10)
        try:
            return date.fromisoformat(text)
        except ValueError:
            print("Enter the date as YYYY-MM-DD, for example 1999-04-23.")
    print("Too many invalid entries.")
    raise _Cancelled


def _ask_password(label: str) -> str:
    """Read a password without showing it on screen."""
    password = getpass.getpass(label)
    if len(password) > MAX_PASSWORD_LENGTH:
        print("That password is too long.")
        raise _Cancelled
    return password


def _ask_new_password() -> str:
    """Read a new password twice and require both entries to match."""
    for _ in range(MAX_PROMPT_ATTEMPTS):
        first = _ask_password("Password: ")
        second = _ask_password("Confirm password: ")
        if first == second:
            return first
        print("The passwords did not match.")
    print("Too many invalid entries.")
    raise _Cancelled


def _confirm(question: str) -> bool:
    return _ask(f"{question} Type YES to confirm: ", required=False).lower() == "yes"


def _session_expired(session: Session) -> bool:
    expires_at = session.expires_at
    now = datetime.now(timezone.utc)
    if expires_at.tzinfo is None:  # Stored as naive UTC.
        now = now.replace(tzinfo=None)
    return now >= expires_at


def _print_elections(summaries: tuple[ElectionSummary, ...]) -> None:
    if not summaries:
        print("  (none)")
    for summary in summaries:
        print(f"  ID {int(summary.id)}: {_safe(summary.title)} [{_safe(summary.state.value)}]")


def _menu_loop(title: str, session: Session, options: tuple[tuple[str, object], ...]) -> None:
    """Show a numbered menu until the user logs out. The last option is always logout."""
    while True:
        if _session_expired(session):
            print("Your session has expired. Please log in again.")
            return
        print(f"\n=== {title} ===")
        for number, (label, _) in enumerate(options, start=1):
            print(f"  {number}) {label}")
        try:
            choice = _ask("Choose an option: ", required=False, max_length=20)
        except _Cancelled:
            continue
        if not (choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(options)):
            print("That is not one of the options.")
            continue
        action = options[int(choice) - 1][1]
        if action is None:  # Logout.
            return
        try:
            action()
        except _Cancelled:
            print("Cancelled. Nothing was changed.")
        except RejectedAction as error:
            print(_rejection_message(error))
        # ServiceUnavailable and unexpected errors are not handled here on
        # purpose: they end the program in main() so nothing continues in an
        # unknown state (fail closed).


# --- Admin -------------------------------------------------------------------


def prompt_election_draft() -> ElectionDraft:
    """Collect an election definition. No database access happens here."""
    print(f"Type '{CANCEL_WORD}' at any prompt to stop without saving.")
    title = _ask("Election title: ")
    position_count = _ask_number("How many positions (at least 3)? ", 1, MAX_COUNT)
    positions = []
    for position_number in range(1, position_count + 1):
        position_title = _ask(f"Position {position_number} title: ")
        candidate_count = _ask_number("  How many candidates (at least 2)? ", 1, MAX_COUNT)
        candidates = []
        for candidate_number in range(1, candidate_count + 1):
            name = _ask(f"  Candidate {candidate_number} name: ")
            party = _ask(f"  Candidate {candidate_number} party: ")
            candidates.append(CandidateDraft(name=name, party=party))
        positions.append(PositionDraft(title=position_title, candidates=tuple(candidates)))
    # The CLI does not judge the draft. elections.validate_election is the authority.
    return ElectionDraft(title=title, positions=tuple(positions))


def _show_audit_log(db: Connection, session: Session) -> None:
    # AuditEvent has no sequence field, so the next page starts after the number
    # of events already shown. This relies on audit sequences being 1, 2, 3, ...
    # with no gaps, which the audit chain is specified to guarantee.
    after_sequence = 0
    while True:
        events = audit.view_audit(db, session.token, after_sequence=after_sequence, limit=AUDIT_PAGE_SIZE)
        if not events:
            print("No more audit events.")
            return
        for event in events:
            actor = "-" if event.actor_id is None else int(event.actor_id)
            election = "-" if event.election_id is None else int(event.election_id)
            reason = "-" if event.reason_code is None else _safe(event.reason_code)
            print(
                f"  {_safe(event.at.isoformat(timespec='seconds'))}  {_safe(event.action.value):<16}"
                f"  actor={actor}  election={election}  outcome={_safe(event.outcome)}  reason={reason}"
            )
        after_sequence += len(events)
        if len(events) < AUDIT_PAGE_SIZE:
            print("End of audit log.")
            return
        if _ask("Press Enter for more, or type 'cancel' to stop: ", required=False):
            return


def run_admin_menu(db: Connection, session: Session) -> None:
    def create_election() -> None:
        draft = prompt_election_draft()
        election_id = elections.create_election(db, session.token, draft)
        print(f"Election created as a draft with ID {int(election_id)}.")

    def register_voter() -> None:
        print(f"Type '{CANCEL_WORD}' at any prompt to stop without saving.")
        registration = VoterRegistration(
            full_name=_ask("Voter full name: "),
            date_of_birth=_ask_date("Date of birth (YYYY-MM-DD): "),
            username=_ask("Username for the voter: "),
        )
        print("Set the voter's initial password.")
        password = _ask_new_password()
        voters.register_voter(db, session.token, registration, password)
        print("Voter registered.")

    _menu_loop(
        "Election Admin",
        session,
        (
            ("Create an election", create_election),
            ("Register a voter", register_voter),
            ("View the audit log", lambda: _show_audit_log(db, session)),
            ("Log out", None),
        ),
    )


# --- District Official -------------------------------------------------------


def show_results(results: tuple[PositionResult, ...]) -> None:
    if not results:
        print("This election has no positions.")
        return
    for result in results:
        print(f"\n{_safe(result.position.title)}")
        names = {}
        for count in result.counts:
            names[count.candidate.id] = count.candidate.name
            print(f"  {_safe(count.candidate.name)} ({_safe(count.candidate.party)}): {int(count.votes)}")
        leaders = [_safe(names.get(leader, "Unknown candidate")) for leader in result.leaders]
        if not leaders:
            print("  Result: no votes were cast, so there is no winner.")
        elif len(leaders) == 1:
            print(f"  Winner: {leaders[0]}")
        else:
            print(f"  Result: tie between {', '.join(leaders)}")


def run_official_menu(db: Connection, session: Session) -> None:
    def list_elections() -> None:
        print("Elections:")
        _print_elections(elections.list_official_elections(db, session.token))

    def ask_election_id() -> ElectionId:
        list_elections()
        return ElectionId(_ask_number("Election ID: ", 1, MAX_ELECTION_ID))

    def open_election() -> None:
        election_id = ask_election_id()
        if not _confirm(f"Open election {int(election_id)} for voting?"):
            raise _Cancelled
        elections.open_election(db, session.token, election_id)
        print("The election is now open.")

    def close_election() -> None:
        election_id = ask_election_id()
        if not _confirm(f"Close election {int(election_id)}? This cannot be undone."):
            raise _Cancelled
        elections.close_election(db, session.token, election_id)
        print("The election is now closed.")

    def tally_election() -> None:
        election_id = ask_election_id()
        show_results(tally.tally_election(db, session.token, election_id))

    _menu_loop(
        "District Official",
        session,
        (
            ("List elections", list_elections),
            ("Open an election", open_election),
            ("Close an election", close_election),
            ("Tally a closed election", tally_election),
            ("Log out", None),
        ),
    )


# --- Voter -------------------------------------------------------------------


def run_voter_menu(db: Connection, session: Session) -> None:
    def vote() -> None:
        print("Open elections:")
        open_elections = elections.list_open_elections(db, session.token)
        _print_elections(open_elections)
        if not open_elections:
            return
        election_id = ElectionId(_ask_number("Election ID: ", 1, MAX_ELECTION_ID))
        positions = elections.view_ballot(db, session.token, election_id)

        for position in positions:
            print(f"\n{_safe(position.title)}")
            for number, candidate in enumerate(position.candidates, start=1):
                print(f"  {number}) {_safe(candidate.name)} ({_safe(candidate.party)})")
            print("  0) Skip this position")
            pick = _ask_number("Your choice: ", 0, len(position.candidates))
            if pick == 0:
                print("Skipped.")
                continue
            candidate = position.candidates[pick - 1]
            if not _confirm(f"Vote for {_safe(candidate.name)} as {_safe(position.title)}? This is final."):
                print("Not recorded. You can vote for this position later.")
                continue
            try:
                ballots.cast_vote(db, session.token, BallotChoice(election_id, position.id, candidate.id))
            except RejectedAction as error:
                # For example: already voted for this position, or the election
                # closed while choosing. Carry on with the remaining positions.
                print(_rejection_message(error))
                continue
            # Printed only after cast_vote returns, which is after the commit.
            # Deliberately generic: it does not repeat the choice.
            print("Your vote has been recorded.")

    _menu_loop("Voter", session, (("Vote in an open election", vote), ("Log out", None)))


# --- Login -------------------------------------------------------------------

_ROLE_MENUS = {
    Role.ADMIN: run_admin_menu,
    Role.OFFICIAL: run_official_menu,
    Role.VOTER: run_voter_menu,
}


def _logout_quietly(db: Connection, session: Session) -> None:
    """Best-effort session cleanup. Never raises, so it is safe in a finally block."""
    try:
        auth.logout(db, session.token)
    except RejectedAction:
        pass  # Already expired or revoked.
    except Exception as error:
        _report_operational_failure("logout", error)


def run_login_screen(db: Connection) -> None:
    failures = 0
    while True:
        print("\n=== E-Voting System ===")
        print("  1) Log in")
        print("  2) Exit")
        try:
            choice = _ask("Choose an option: ", required=False, max_length=20)
        except _Cancelled:
            continue
        if choice == "2":
            return
        if choice != "1":
            print("That is not one of the options.")
            continue

        username = input("Username: ")
        password = getpass.getpass("Password: ")
        if len(username) > MAX_FIELD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
            session = None
        else:
            try:
                session = auth.login(db, username, password)
            except RejectedAction:
                session = None
        del password

        if session is None:
            # One message for every kind of failure (unknown user, wrong
            # password, locked, disabled), so the screen reveals nothing about
            # which accounts exist. The service's own message is not shown.
            print(GENERIC_LOGIN_FAILURE)
            failures += 1
            if failures >= MAX_LOGIN_ATTEMPTS:
                print("Too many failed attempts. Exiting.")
                return
            continue

        failures = 0
        # The token lives only in this variable, never on disk or on screen.
        try:
            menu = _ROLE_MENUS.get(session.role)
            if menu is None:
                print("This account cannot use the system.")
            else:
                menu(db, session)
        finally:
            # Runs on logout, errors, Ctrl+C and end of input alike.
            _logout_quietly(db, session)
        print("Logged out.")


# --- Program entry -----------------------------------------------------------


def _local_database_path(text: str) -> Path:
    """Accept a plain local file path only. No URLs, no SQLite URI options."""
    lowered = text.strip().lower()
    if not lowered or len(text) > 1024 or "\x00" in text:
        raise argparse.ArgumentTypeError("the database path is not valid")
    if "://" in lowered or lowered.startswith(("file:", "\\\\", "//")) or "?" in lowered:
        raise argparse.ArgumentTypeError("the database must be a local file path, not a URL or network location")
    return Path(text.strip())


def _port(text: str) -> int:
    if not (text.isascii() and text.isdigit() and 1024 <= int(text) <= 65535):
        raise argparse.ArgumentTypeError("the port must be a whole number from 1024 to 65535")
    return int(text)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evote", description="Zero Trust e-voting system.")
    parser.add_argument(
        "--db",
        type=_local_database_path,
        default=None,
        help=f"local database file (default: ${DATABASE_ENVIRONMENT_VARIABLE} or {DEFAULT_DATABASE_PATH})",
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="start the interactive login screen (default)")
    seed = commands.add_parser("seed", help="create an Admin or District Official account on this machine")
    seed.add_argument("--role", required=True, choices=(Role.ADMIN.value, Role.OFFICIAL.value))
    seed.add_argument("--username", required=True)
    web = commands.add_parser("web", help="start the browser interface on this computer")
    web.add_argument("--port", type=_port, default=DEFAULT_WEB_PORT, help=f"port on 127.0.0.1 (default {DEFAULT_WEB_PORT})")
    web.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    return parser


def _stdin_is_interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _run_seed(db: Connection, role: Role, username: str) -> int:
    if not _stdin_is_interactive():
        print("The seed command must be run from an interactive terminal.")
        return 1
    if len(username) > MAX_FIELD_LENGTH:
        print("That username is too long.")
        return 1
    print(f"Creating a new {role.value} account.")
    try:
        password = _ask_new_password()
    except _Cancelled:
        print("Cancelled. No account was created.")
        return 1
    auth.seed_privileged_account(db, username, password, role)
    print("Account created.")
    return 0


def main(argv: list[str] | None = None) -> int:
    arguments = _build_parser().parse_args(argv)  # Exits with status 2 on unknown commands.

    db = None
    try:
        path = arguments.db
        if path is None:
            path = _local_database_path(os.environ.get(DATABASE_ENVIRONMENT_VARIABLE, DEFAULT_DATABASE_PATH))

        db = database.open_database(path)
        database.migrate(db)
        database.verify_database(db)

        if arguments.command == "seed":
            return _run_seed(db, Role(arguments.role), arguments.username)
        if arguments.command == "web":
            from evote.web import server as web_server  # Loaded only for this command.

            return web_server.serve(db, arguments.port, open_browser=not arguments.no_browser)
        run_login_screen(db)
        return 0
    except argparse.ArgumentTypeError as error:
        print(f"Configuration problem: {_safe(error)}.")
        return 2
    except (EOFError, KeyboardInterrupt):
        print("\nInput ended. Exiting.")
        return 130
    except RejectedAction as error:
        print(_rejection_message(error))
        return 1
    except ServiceUnavailable as error:
        _report_operational_failure("service call", error)
        print("The system is unavailable right now. Nothing further was changed.")
        return 1
    except Exception as error:
        # Never print the exception text or a traceback: either can leak paths,
        # SQL or data. Only the exception type goes to the redacted sink.
        _report_operational_failure("unexpected error", error)
        print("An unexpected error occurred. The program has stopped.")
        return 1
    finally:
        if db is not None:
            try:
                db.close()
            except Exception as error:
                _report_operational_failure("database close", error)

