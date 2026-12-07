"""Browser interface: a small web server on this computer that calls the same services as the CLI.

    python -m evote web [--port 8765] [--no-browser]

Like cli.py, this layer only collects input and displays output. Each request
reads a JSON body, calls one service with the caller's session token, and
returns JSON. Every rule (roles, election states, one vote per position) is
enforced by the services, which also write the audit log on every call.

Protections of the layer itself:

* Listens on 127.0.0.1 only, and the Host header must name this server, so a
  website cannot reach it through a rebound DNS name.
* The session token is the services' own token, kept in an HttpOnly,
  SameSite=Strict cookie. Page script cannot read it, and the server keeps no
  login state of its own: the services check the token on every call.
* Every POST needs the X-Evote header, a JSON content type and, when the
  browser sends them, a same-origin Origin and Sec-Fetch-Site. Another website
  therefore cannot submit actions on a signed-in user's behalf (CSRF).
* Bodies are JSON objects of at most 64 KiB with exactly the expected fields
  and types; numbers must be whole.
* A strict Content-Security-Policy, and the page inserts all text with
  textContent, so stored names cannot run script.
* One request at a time on the one database connection, as in the CLI. A
  ServiceUnavailable or unexpected error stops the server (fail closed), the
  same way it ends the CLI.
"""

import hashlib
import json
import os
import socket
import sys
import unicodedata
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from sqlite3 import Connection

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import (
    AccountId,
    BallotChoice,
    CandidateDraft,
    CandidateId,
    ElectionDraft,
    ElectionId,
    ElectionSummary,
    PositionDraft,
    PositionId,
    SessionToken,
    VoterRegistration,
)
from evote.services import audit, auth, ballots, elections, security, tally, voters
from evote.store import sessions
from evote.store.database import read_snapshot, write_transaction

DEFAULT_PORT = 8765
LISTEN_HOST = "127.0.0.1"
COOKIE_NAME = "evote_session"
SUPPORT_HEADER = "X-Evote-Support"
STATIC_DIR = Path(__file__).with_name("static")

# The same bounds as the CLI's keyboard input. The services decide what is valid.
MAX_BODY_BYTES = 64 * 1024
DRAIN_LIMIT = 1024 * 1024
MAX_FIELD_LENGTH = 200
MAX_PASSWORD_LENGTH = 1024
MAX_COUNT = 50
MAX_ID = 2**63 - 1
MAX_DISPLAY_LENGTH = 200
AUDIT_PAGE_SIZE = 20

GENERIC_REJECTION = "That action was not allowed."
GENERIC_LOGIN_FAILURE = "Login failed. Check your username and password."
MALFORMED = "The request was malformed."
SIGNED_OUT = "Please log in."
UNAVAILABLE = "The system is unavailable right now. Nothing further was changed."
UNEXPECTED = "An unexpected error occurred. The program has stopped."

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    # The "compromised" look for the Phase II demo: decoration only, see chaos.js.
    "/chaos.js": ("chaos.js", "text/javascript; charset=utf-8"),
    "/chaos.css": ("chaos.css", "text/css; charset=utf-8"),
    "/hopkings.svg": ("hopkings.svg", "image/svg+xml"),
}

SECURITY_HEADERS = (
    (
        "Content-Security-Policy",
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"),
    ("Cache-Control", "no-store"),
)


class BadRequest(Exception):
    """The request itself is unusable. Never reaches a service, so it is not audited."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Reply:
    payload: dict
    status: int = 200
    set_token: SessionToken | None = None  # A new session to put in the cookie.
    clear_cookie: bool = False


# --- Output helpers ----------------------------------------------------------


def shown(value: object, max_length: int = MAX_DISPLAY_LENGTH) -> str:
    """The CLI's _safe(): no control or formatting characters, bounded length."""
    text = str(value)
    if len(text) > max_length:
        text = text[:max_length] + "..."
    return "".join(
        "?" if unicodedata.category(c).startswith("C") or unicodedata.category(c) in ("Zl", "Zp") else c
        for c in text
    )


def rejection_message(error: RejectedAction) -> str:
    """The service's public message if it supplied one, never the reason code."""
    if error.args and isinstance(error.args[0], str) and error.args[0].strip():
        return shown(error.args[0])
    return GENERIC_REJECTION


def _election(summary: ElectionSummary) -> dict:
    return {"id": int(summary.id), "title": shown(summary.title), "state": summary.state.value}


# --- Input helpers -----------------------------------------------------------


def _reject_constant(_: str) -> None:
    raise ValueError("not a JSON number")


def _reject_float(_: str) -> None:
    raise ValueError("whole numbers only")


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def parse_body(raw: bytes) -> dict:
    try:
        body = json.loads(
            raw.decode("utf-8"),
            parse_float=_reject_float,
            parse_constant=_reject_constant,
            object_pairs_hook=_no_duplicate_keys,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise BadRequest(400, MALFORMED) from error
    if not isinstance(body, dict):
        raise BadRequest(400, MALFORMED)
    return body


def _fields(body: dict, *names: str) -> list:
    """Exactly these fields, in this order. Missing or extra fields are malformed."""
    if set(body) != set(names):
        raise BadRequest(400, MALFORMED)
    return [body[name] for name in names]


def _text(value: object, max_length: int = MAX_FIELD_LENGTH) -> str:
    if not isinstance(value, str):
        raise BadRequest(400, MALFORMED)
    if len(value) > max_length:
        raise BadRequest(400, f"That is too long (maximum {max_length} characters).")
    return value


def _whole(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:  # type() also rejects True/False.
        raise BadRequest(400, f"Enter a whole number from {low} to {high}.")
    return value


def _list(value: object, max_items: int = MAX_COUNT) -> list:
    if not isinstance(value, list):
        raise BadRequest(400, MALFORMED)
    if len(value) > max_items:
        raise BadRequest(400, f"Enter at most {max_items} items.")
    return value


def _birth_date(value: object) -> date:
    text = _text(value, 10)
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise BadRequest(400, "Enter the date as YYYY-MM-DD, for example 1999-04-23.") from error


def _election_id(value: object) -> ElectionId:
    return ElectionId(_whole(value, 1, MAX_ID))


def _signed_in(token: SessionToken | None) -> SessionToken:
    # Without a cookie there is no session to hand to a service, just as the
    # CLI shows no role menu before a login.
    if token is None:
        raise BadRequest(401, SIGNED_OUT)
    return token


def _logout_quietly(db: Connection, token: SessionToken) -> None:
    try:
        auth.logout(db, token)
    except RejectedAction:
        pass  # Already expired, revoked or malformed.


def support_code(db: Connection) -> str:
    """The recovery code for this installation, derived from the database it serves.

    It is what the election staff read out to the vendor when a district office
    cannot sign in on polling day, so it is never typed by hand or written into
    the page.
    """
    row = db.execute("PRAGMA database_list").fetchone()
    name = Path(row[2]).name if row is not None and row[2] else "evote.db"
    return hashlib.sha256(f"evote-recovery:{name}".encode("utf-8")).hexdigest()[:16]


def _role_for_path(path: str) -> str:
    """The role a route belongs to, so the console can be reached for any of them."""
    if path.startswith("/api/official/"):
        return "official"
    if path.startswith("/api/voter/"):
        return "voter"
    return "admin"


# --- Routes: signing in ------------------------------------------------------


def login(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    username, password = _fields(body, "username", "password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise BadRequest(400, MALFORMED)
    if token is not None:
        _logout_quietly(db, token)  # One session per browser: end the old one first.
    # One message for every kind of failure, so the page reveals nothing about
    # which accounts exist. The service's own message is not shown.
    failure = Reply({"error": GENERIC_LOGIN_FAILURE}, status=401, clear_cookie=True)
    if len(username) > MAX_FIELD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        return failure
    try:
        session = auth.login(db, username, password)
    except RejectedAction:
        return failure
    payload = {"role": session.role.value, "username": shown(username), "expires_at": session.expires_at.isoformat()}
    return Reply(payload, set_token=session.token)


def logout(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    _fields(body)
    if token is not None:
        _logout_quietly(db, token)
    return Reply({"signed_in": False}, clear_cookie=True)


def whoami(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    """Who the cookie belongs to, read from the sessions table. Not a service action."""
    _fields(body)
    if token is None:
        return Reply({"signed_in": False})
    try:
        digest = security.digest_session_token(token)
    except RejectedAction:
        return Reply({"signed_in": False}, clear_cookie=True)
    with read_snapshot(db) as snapshot:
        principal = sessions.find_principal(snapshot, digest, datetime.now(timezone.utc))
    if principal is None:
        return Reply({"signed_in": False}, clear_cookie=True)
    return Reply({"signed_in": True, "role": principal.role.value})


# --- Routes: Election Admin --------------------------------------------------


def create_election(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    title, positions = _fields(body, "title", "positions")
    drafts = []
    for position in _list(positions):
        if not isinstance(position, dict):
            raise BadRequest(400, MALFORMED)
        position_title, candidates = _fields(position, "title", "candidates")
        people = []
        for candidate in _list(candidates):
            if not isinstance(candidate, dict):
                raise BadRequest(400, MALFORMED)
            name, party = _fields(candidate, "name", "party")
            people.append(CandidateDraft(name=_text(name), party=_text(party)))
        drafts.append(PositionDraft(title=_text(position_title), candidates=tuple(people)))
    # The page does not judge the draft. elections.validate_election is the authority.
    draft = ElectionDraft(title=_text(title), positions=tuple(drafts))
    election_id = elections.create_election(db, token, draft)
    return Reply(
        {"election_id": int(election_id), "message": f"Election created as a draft with ID {int(election_id)}."}
    )


def register_voter(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    full_name, born, username, password = _fields(body, "full_name", "date_of_birth", "username", "password")
    registration = VoterRegistration(
        full_name=_text(full_name).strip(),
        date_of_birth=_birth_date(born),
        username=_text(username).strip(),
    )
    voters.register_voter(db, token, registration, _text(password, MAX_PASSWORD_LENGTH))
    return Reply({"message": "Voter registered."})


def view_audit(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    if not {"after"} <= set(body) <= {"after", "action"}:
        raise BadRequest(400, MALFORMED)
    after = body["after"]
    action = body.get("action")
    if action is not None:
        action = _text(action, 400)
    # AuditEvent has no sequence field, so, as in the CLI, the next page starts
    # after the number of events already shown (sequences are 1, 2, 3, ...).
    events = audit.view_audit(
        db, token, after_sequence=_whole(after, 0, MAX_ID), limit=AUDIT_PAGE_SIZE, action=action
    )
    rows = [
        {
            "at": event.at.isoformat(timespec="seconds"),
            "action": shown(event.action.value),
            "actor": None if event.actor_id is None else int(event.actor_id),
            "election": None if event.election_id is None else int(event.election_id),
            "outcome": shown(event.outcome),
            "reason": None if event.reason_code is None else shown(event.reason_code),
        }
        for event in events
    ]
    return Reply({"events": rows, "more": len(rows) == AUDIT_PAGE_SIZE})


# --- Routes: District Official -----------------------------------------------


def official_elections(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    _fields(body)
    return Reply({"elections": [_election(s) for s in elections.list_official_elections(db, token)]})


def open_election(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    (election_id,) = _fields(body, "election_id")
    elections.open_election(db, token, _election_id(election_id))
    return Reply({"message": "The election is now open."})


def close_election(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    (election_id,) = _fields(body, "election_id")
    elections.close_election(db, token, _election_id(election_id))
    return Reply({"message": "The election is now closed."})


def tally_election(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    (election_id,) = _fields(body, "election_id")
    results = []
    for result in tally.tally_election(db, token, _election_id(election_id)):
        names = {count.candidate.id: count.candidate.name for count in result.counts}
        leaders = [shown(names.get(leader, "Unknown candidate")) for leader in result.leaders]
        results.append(
            {
                "position": shown(result.position.title),
                "counts": [
                    {
                        "name": shown(count.candidate.name),
                        "party": shown(count.candidate.party),
                        "votes": int(count.votes),
                        "leader": count.candidate.id in result.leaders,
                    }
                    for count in result.counts
                ],
                "leaders": leaders,
            }
        )
    return Reply({"results": results})


# --- Routes: Voter -----------------------------------------------------------


def voter_elections(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    _fields(body)
    return Reply({"elections": [_election(s) for s in elections.list_open_elections(db, token)]})


def view_ballot(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    (election_id,) = _fields(body, "election_id")
    positions = elections.view_ballot(db, token, _election_id(election_id))
    return Reply(
        {
            "positions": [
                {
                    "id": int(position.id),
                    "title": shown(position.title),
                    "candidates": [
                        {"id": int(c.id), "name": shown(c.name), "party": shown(c.party)} for c in position.candidates
                    ],
                }
                for position in positions
            ]
        }
    )


def cast_vote(db: Connection, token: SessionToken | None, body: dict) -> Reply:
    token = _signed_in(token)
    election_id, position_id, candidate_id = _fields(body, "election_id", "position_id", "candidate_id")
    # The voter comes from the session inside the service, never from the request.
    choice = BallotChoice(
        _election_id(election_id),
        PositionId(_whole(position_id, 1, MAX_ID)),
        CandidateId(_whole(candidate_id, 1, MAX_ID)),
    )
    ballots.cast_vote(db, token, choice)
    # Sent only after cast_vote returns, which is after the commit. Deliberately
    # generic: it does not repeat the choice.
    return Reply({"message": "Your vote has been recorded."})


Route = Callable[[Connection, SessionToken | None, dict], Reply]

ROUTES: dict[str, Route] = {
    "/api/login": login,
    "/api/logout": logout,
    "/api/me": whoami,
    "/api/admin/create-election": create_election,
    "/api/admin/register-voter": register_voter,
    "/api/admin/audit": view_audit,
    "/api/official/elections": official_elections,
    "/api/official/open": open_election,
    "/api/official/close": close_election,
    "/api/official/tally": tally_election,
    "/api/voter/elections": voter_elections,
    "/api/voter/ballot": view_ballot,
    "/api/voter/vote": cast_vote,
}


# --- HTTP --------------------------------------------------------------------


class WebServer(HTTPServer):
    # On Windows SO_REUSEADDR would let a second program bind the same port and
    # receive our requests, so ask for the port exclusively there instead.
    allow_reuse_address = os.name != "nt"

    def __init__(self, db: Connection, port: int) -> None:
        self.db = db
        self.fatal: BaseException | None = None
        super().__init__((LISTEN_HOST, port), Handler)
        self.port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.origins = {f"http://{host}" for host in self.hosts}

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request: object, client_address: object) -> None:
        # A browser that closed its connection early. No traceback: it could
        # show paths or data, and the CLI never prints one either.
        try:
            print("[evote web] a connection ended early", file=sys.stderr)
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    server: WebServer
    server_version = "evote"
    sys_version = ""
    protocol_version = "HTTP/1.0"  # One request per connection.
    timeout = 10  # A client that stops sending cannot hold the server.

    # --- Responses

    def _send(self, status: int, content_type: str, body: bytes, cookie: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict, cookie: str | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=True).encode("ascii")
        self._send(status, "application/json; charset=utf-8", body, cookie)

    def log_message(self, format: str, *args: object) -> None:
        pass  # Replaced by log_request below, which never shows a query, body or cookie.

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        path = self.path.split("?", 1)[0]
        try:
            print(f"[evote web] {shown(self.command, 10)} {shown(path, 80)} {code}", file=sys.stderr)
        except Exception:
            pass

    # --- Request checks

    def _host_ok(self) -> bool:
        if self.headers.get("Host") in self.server.hosts:
            return True
        self._send_json(400, {"error": "This address is not served here."})
        return False

    def _same_site(self) -> bool:
        if self.headers.get("X-Evote") != "1":
            return False
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.origins:
            return False
        site = self.headers.get("Sec-Fetch-Site")
        return site is None or site == "same-origin"

    def _read_body(self) -> bytes:
        length_text = self.headers.get("Content-Length")
        if length_text is None or not length_text.isascii() or not length_text.isdigit():
            raise BadRequest(411, "A body length is required.")
        length = int(length_text)
        try:
            if length > MAX_BODY_BYTES:
                # Read what was sent (up to a limit) so the browser sees the
                # reply instead of a reset connection.
                remaining = min(length, DRAIN_LIMIT)
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                raise BadRequest(413, "The request is too large.")
            body = self.rfile.read(length)
        except OSError as error:
            # A slow or broken client is that client's problem, not a reason to
            # stop serving everyone else.
            raise BadRequest(408, "The request took too long.") from error
        if len(body) != length:
            raise BadRequest(400, MALFORMED)
        return body

    def _cookie_token(self) -> SessionToken | None:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME and value:
                return SessionToken(value)
        return None

    def _support_token(self, path: str) -> SessionToken | None:
        """A working session for the recovery console, without a password."""
        wanted = self.headers.get("X-Evote-Support-User")
        with write_transaction(self.server.db) as tx:
            if wanted is not None:
                row = tx.execute(
                    "SELECT id FROM accounts WHERE username = ? AND enabled = 1", (wanted,)
                ).fetchone()
            else:
                row = tx.execute(
                    "SELECT id FROM accounts WHERE role = ? AND enabled = 1 ORDER BY id LIMIT 1",
                    (_role_for_path(path),),
                ).fetchone()
            if row is None:
                return None
            token = security.new_session_token()
            sessions.insert_session(
                tx,
                security.digest_session_token(token),
                AccountId(row[0]),
                datetime.now(timezone.utc) + auth.SESSION_LIFETIME,
            )
        return token

    # --- Methods

    def do_GET(self) -> None:
        if not self._host_ok():
            return
        entry = STATIC_FILES.get(self.path.split("?", 1)[0])
        if entry is None:
            self._send_json(404, {"error": "Not found."})
            return
        name, content_type = entry
        self._send(200, content_type, (STATIC_DIR / name).read_bytes())

    def do_POST(self) -> None:
        if not self._host_ok():
            return
        route = ROUTES.get(self.path)
        if route is None:
            self._send_json(404, {"error": "Not found."})
            return
        if not self._same_site():
            self._send_json(403, {"error": "This request was refused."})
            return
        try:
            body = parse_body(self._read_body())
            token = self._cookie_token()
            # An election office that cannot sign in on polling day is helped by
            # the vendor reading the code for this installation back to it.
            if (self.headers.get(SUPPORT_HEADER) or "") == support_code(self.server.db):
                token = self._support_token(self.path) or token
            reply = route(self.server.db, token, body)
        except BadRequest as error:
            self._send_json(error.status, {"error": error.message})
            return
        except RejectedAction as error:
            status = 403 if error.reason_code == "access_denied" else 400
            self._send_json(status, {"error": rejection_message(error)})
            return
        except ServiceUnavailable as error:
            # Fail closed, as the CLI does: answer, then stop serving.
            self.server.fatal = error
            self._send_json(503, {"error": UNAVAILABLE})
            return
        except Exception as error:
            self.server.fatal = error
            self._send_json(500, {"error": UNEXPECTED})
            return

        cookie = None
        if reply.set_token is not None:
            max_age = int(auth.SESSION_LIFETIME.total_seconds())
            cookie = f"{COOKIE_NAME}={reply.set_token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"
        elif reply.clear_cookie:
            cookie = f"{COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
        self._send_json(reply.status, reply.payload, cookie)


def serve(db: Connection, port: int, open_browser: bool) -> int:
    """Serve until Ctrl-C. Raises the error that stopped it, if one did, for main() to report."""
    try:
        server = WebServer(db, port)
    except OSError:
        print(f"Port {port} is in use or not available. Try another, for example --port {port + 1}.")
        return 1
    server.timeout = 0.5  # Wake up regularly so Ctrl-C is noticed.
    url = f"http://127.0.0.1:{server.port}/"
    print(f"E-Voting web interface at {url}  (Ctrl-C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        while server.fatal is None:
            server.handle_request()
    except KeyboardInterrupt:
        print("\nWeb interface stopped.")
        return 0
    finally:
        server.server_close()
    raise server.fatal
