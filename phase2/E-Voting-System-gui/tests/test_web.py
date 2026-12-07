"""The browser interface (evote/web/server.py), driven over real HTTP.

The server runs in a background thread with its own database connection, as
it does under `python -m evote web`, while the test thread checks the
database directly.
"""

import http.client
import json
import sqlite3
import threading
from unittest import mock

from evote.errors import ServiceUnavailable
from evote.services import elections
from evote.web import server as web
from tests.support import PASSWORD, ServiceTestCase

JSON_HEADERS = {"Content-Type": "application/json", "X-Evote": "1"}

EXAMPLE = {
    "title": "City Election",
    "positions": [
        {"title": "Mayor", "candidates": [{"name": "Ada Lovelace", "party": "Analytical"}, {"name": "Alan Turing", "party": "Computing"}]},
        {"title": "Treasurer", "candidates": [{"name": "Grace Hopper", "party": "Navy"}, {"name": "Edsger Dijkstra", "party": "Structured"}]},
        {"title": "Best Sandwich", "candidates": [{"name": "Subway", "party": "Chain"}, {"name": "Firehouse Subs", "party": "Chain"}]},
    ],
}


class WebTestCase(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        quiet = mock.patch.object(web.Handler, "log_request", lambda *args, **kwargs: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        path = self.db.execute("PRAGMA database_list").fetchone()[2]
        self.stop = threading.Event()
        ready = threading.Event()
        self.fatal = None

        def run() -> None:
            connection = sqlite3.connect(path, isolation_level=None, timeout=10)
            connection.execute("PRAGMA foreign_keys = ON")
            server = web.WebServer(connection, 0)
            server.timeout = 0.05
            self.port = server.port
            ready.set()
            try:
                while not self.stop.is_set() and server.fatal is None:
                    server.handle_request()
            finally:
                self.fatal = server.fatal
                server.server_close()
                connection.close()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(10))
        self.addCleanup(thread.join, 10)
        self.addCleanup(self.stop.set)
        self.thread = thread

    # --- HTTP helpers

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.getheaders(), response.read()
        finally:
            connection.close()

    def post(self, path: str, payload: dict | None = None, cookie: str | None = None, **extra: str):
        headers = dict(JSON_HEADERS)
        if cookie is not None:
            headers["Cookie"] = f"{web.COOKIE_NAME}={cookie}"
        headers.update(extra)
        status, response_headers, raw = self.request("POST", path, json.dumps(payload or {}).encode(), headers)
        return status, dict(response_headers), json.loads(raw)

    def login(self, username: str) -> str:
        status, headers, body = self.post("/api/login", {"username": username, "password": PASSWORD})
        self.assertEqual(status, 200, body)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";", 1)[0].split("=", 1)[1]

    def create_open_election(self, admin: str, official: str) -> int:
        status, _, body = self.post("/api/admin/create-election", EXAMPLE, admin)
        self.assertEqual(status, 200, body)
        election_id = body["election_id"]
        status, _, body = self.post("/api/official/open", {"election_id": election_id}, official)
        self.assertEqual(status, 200, body)
        return election_id


class PageTests(WebTestCase):
    def test_page_is_served_with_a_strict_policy(self) -> None:
        status, headers, body = self.request("GET", "/", headers={"Host": f"127.0.0.1:{self.port}"})
        headers = dict(headers)
        self.assertEqual(status, 200)
        self.assertIn(b"app.js", body)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Python", headers["Server"])

    def test_bundled_files_are_served_and_insert_text_only(self) -> None:
        for path, (name, content_type) in web.STATIC_FILES.items():
            status, headers, body = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertEqual(dict(headers)["Content-Type"], content_type, path)
            self.assertEqual(body, (web.STATIC_DIR / name).read_bytes(), path)
            if name.endswith(".js"):
                # Server text must never become markup or code.
                for risky in (b"innerHTML", b"outerHTML", b"insertAdjacentHTML", b"document.write", b"eval(", b"new Function"):
                    self.assertNotIn(risky, body, f"{name} uses {risky.decode()}")
        _, _, page = self.request("GET", "/")
        for asset in (b"/app.js", b"/chaos.js", b"/chaos.css"):
            self.assertIn(asset, page)

    def test_only_the_bundled_files_are_served(self) -> None:
        for path in ("/../evote/cli.py", "/server.py", "/static/app.js", "/evote-data/evote.db"):
            status, _, _ = self.request("GET", path)
            self.assertEqual(status, 404, path)

    def test_another_host_name_is_refused(self) -> None:
        status, _, _ = self.request("GET", "/", headers={"Host": "attacker.example"})
        self.assertEqual(status, 400)
        status, _, _ = self.request(
            "POST", "/api/me", b"{}", {**JSON_HEADERS, "Host": f"attacker.example:{self.port}"}
        )
        self.assertEqual(status, 400)


class RequestCheckTests(WebTestCase):
    def test_cross_site_posts_are_refused_before_any_service_runs(self) -> None:
        before = self.count("audit_events")
        body = json.dumps({"username": "admin1", "password": PASSWORD}).encode()
        cases = [
            {"Content-Type": "application/json"},  # no X-Evote header
            {**JSON_HEADERS, "Origin": "http://attacker.example"},
            {**JSON_HEADERS, "Origin": "null"},
            {**JSON_HEADERS, "Sec-Fetch-Site": "cross-site"},
            {"Content-Type": "text/plain", "X-Evote": "1"},
        ]
        for headers in cases:
            status, _, _ = self.request("POST", "/api/login", body, headers)
            self.assertEqual(status, 403, headers)
        self.assertEqual(self.count("audit_events"), before)

    def test_same_origin_browser_headers_are_accepted(self) -> None:
        status, _, _ = self.post(
            "/api/me", {}, Origin=f"http://127.0.0.1:{self.port}", **{"Sec-Fetch-Site": "same-origin"}
        )
        self.assertEqual(status, 200)

    def test_malformed_bodies_are_refused(self) -> None:
        for raw in (b"not json", b"[]", b'{"after": 1.5}', b'{"a": 1, "a": 2}', b'{"x": NaN}', b"\xff\xfe"):
            status, _, _ = self.request("POST", "/api/me", raw, JSON_HEADERS)
            self.assertEqual(status, 400, raw)

    def test_oversized_body_is_refused(self) -> None:
        raw = b'{"username": "' + b"a" * (web.MAX_BODY_BYTES + 10) + b'"}'
        status, _, _ = self.request("POST", "/api/login", raw, JSON_HEADERS)
        self.assertEqual(status, 413)

    def test_unknown_or_missing_fields_are_refused(self) -> None:
        admin = self.login("admin1")
        status, _, _ = self.post("/api/admin/audit", {"after": 0, "limit": 100}, admin)
        self.assertEqual(status, 400)
        status, _, _ = self.post("/api/admin/audit", {}, admin)
        self.assertEqual(status, 400)
        status, _, _ = self.post("/api/admin/audit", {"after": True}, admin)
        self.assertEqual(status, 400)

    def test_signed_out_requests_never_reach_a_service(self) -> None:
        before = self.count("audit_events")
        status, _, body = self.post("/api/official/elections")
        self.assertEqual(status, 401)
        self.assertEqual(body["error"], web.SIGNED_OUT)
        self.assertEqual(self.count("audit_events"), before)


class LoginTests(WebTestCase):
    def test_every_login_failure_looks_the_same(self) -> None:
        wrong = self.post("/api/login", {"username": "admin1", "password": "wrong password!"})
        unknown = self.post("/api/login", {"username": "nobody", "password": PASSWORD})
        bad_name = self.post("/api/login", {"username": "<script>", "password": PASSWORD})
        for status, _, body in (wrong, unknown, bad_name):
            self.assertEqual(status, 401)
            self.assertEqual(body, {"error": web.GENERIC_LOGIN_FAILURE})
        # The service still counted and audited the failure.
        self.assertEqual(self.last_event()[3:], ("denied", "login_failed"))

    def test_login_cookie_carries_the_service_session(self) -> None:
        admin = self.login("admin1")
        status, _, body = self.post("/api/me", {}, admin)
        self.assertEqual((status, body), (200, {"signed_in": True, "role": "admin"}))
        status, _, body = self.post("/api/me", {}, "not-a-real-token")
        self.assertEqual(body, {"signed_in": False})

    def test_logout_revokes_the_session(self) -> None:
        admin = self.login("admin1")
        status, headers, _ = self.post("/api/logout", {}, admin)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        status, _, body = self.post("/api/admin/audit", {"after": 0}, admin)
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "Access denied.")


class RoleTests(WebTestCase):
    def test_roles_are_enforced_and_audited_by_the_services(self) -> None:
        self.register_voter()
        voter = self.login("voter1")
        official = self.login("official1")
        admin = self.login("admin1")

        for path, payload, who in (
            ("/api/official/open", {"election_id": 1}, voter),
            ("/api/admin/create-election", EXAMPLE, official),
            ("/api/voter/elections", {}, admin),
            ("/api/admin/audit", {"after": 0}, voter),
        ):
            status, _, body = self.post(path, payload, who)
            self.assertEqual(status, 403, path)
            self.assertEqual(body["error"], "Access denied.")
            self.assertEqual(self.last_event()[3:], ("denied", "access_denied"))


class ElectionFlowTests(WebTestCase):
    def test_a_whole_election_through_the_browser_interface(self) -> None:
        admin = self.login("admin1")
        official = self.login("official1")

        status, _, body = self.post(
            "/api/admin/register-voter",
            {"full_name": "Ada Voter", "date_of_birth": "1990-01-01", "username": "web-voter", "password": PASSWORD},
            admin,
        )
        self.assertEqual((status, body["message"]), (200, "Voter registered."))
        status, _, body = self.post(
            "/api/admin/register-voter",
            {"full_name": "ada  VOTER", "date_of_birth": "1990-01-01", "username": "other", "password": PASSWORD},
            admin,
        )
        self.assertEqual(status, 400)  # The same person twice.

        election_id = self.create_open_election(admin, official)
        voter = self.login("web-voter")

        status, _, body = self.post("/api/voter/elections", {}, voter)
        self.assertEqual(body["elections"], [{"id": election_id, "title": "City Election", "state": "open"}])
        status, _, ballot = self.post("/api/voter/ballot", {"election_id": election_id}, voter)
        self.assertEqual([p["title"] for p in ballot["positions"]], ["Mayor", "Treasurer", "Best Sandwich"])

        mayor = ballot["positions"][0]
        turing = mayor["candidates"][1]
        vote = {"election_id": election_id, "position_id": mayor["id"], "candidate_id": turing["id"]}
        status, _, body = self.post("/api/voter/vote", vote, voter)
        self.assertEqual((status, body["message"]), (200, "Your vote has been recorded."))
        status, _, body = self.post("/api/voter/vote", vote, voter)
        self.assertEqual((status, body["error"]), (400, "You have already voted for this position."))

        # A candidate from another position is refused by the service.
        wrong = {**vote, "position_id": ballot["positions"][1]["id"]}
        status, _, body = self.post("/api/voter/vote", wrong, voter)
        self.assertEqual(status, 400)

        status, _, body = self.post("/api/official/tally", {"election_id": election_id}, official)
        self.assertEqual((status, body["error"]), (400, "That election has not been closed yet."))
        status, _, _ = self.post("/api/official/close", {"election_id": election_id}, official)
        self.assertEqual(status, 200)
        status, _, body = self.post("/api/voter/vote", {**vote, "position_id": ballot["positions"][2]["id"]}, voter)
        self.assertEqual(status, 400)  # Closed.

        status, _, body = self.post("/api/official/tally", {"election_id": election_id}, official)
        self.assertEqual(status, 200)
        mayor_result, treasurer_result, _ = body["results"]
        self.assertEqual(mayor_result["leaders"], ["Alan Turing"])
        self.assertEqual([c["votes"] for c in mayor_result["counts"]], [0, 1])
        self.assertEqual(treasurer_result["leaders"], [])

        status, _, body = self.post("/api/official/elections", {}, official)
        self.assertEqual(body["elections"][0]["state"], "closed")

        status, _, body = self.post("/api/admin/audit", {"after": 0}, admin)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["events"]), web.AUDIT_PAGE_SIZE)
        self.assertTrue(body["more"])
        text = json.dumps(body)
        for private in ("Alan Turing", "Ada Voter", "1990-01-01", PASSWORD):
            self.assertNotIn(private, text)

    def test_invalid_drafts_are_judged_by_the_service(self) -> None:
        admin = self.login("admin1")
        short = {**EXAMPLE, "positions": EXAMPLE["positions"][:2]}
        status, _, body = self.post("/api/admin/create-election", short, admin)
        self.assertEqual(status, 400)
        self.assertIn("between 3 and 50 positions", body["error"])
        self.assertEqual(self.last_event()[3:], ("denied", "invalid_election"))

    def test_bad_ids_and_dates_are_refused(self) -> None:
        official = self.login("official1")
        admin = self.login("admin1")
        for value in (0, -1, 2**63, "1", None):
            status, _, _ = self.post("/api/official/open", {"election_id": value}, official)
            self.assertEqual(status, 400, value)
        status, _, body = self.post("/api/official/open", {"election_id": 999}, official)
        self.assertEqual((status, body["error"]), (400, "Election not found."))
        status, _, body = self.post(
            "/api/admin/register-voter",
            {"full_name": "X", "date_of_birth": "1990-13-40", "username": "x1", "password": PASSWORD},
            admin,
        )
        self.assertEqual(status, 400)
        self.assertIn("YYYY-MM-DD", body["error"])


class FailClosedTests(WebTestCase):
    def test_service_failure_stops_the_server(self) -> None:
        official = self.login("official1")
        with mock.patch.object(elections, "list_official_elections", side_effect=ServiceUnavailable("broken")):
            status, _, body = self.post("/api/official/elections", {}, official)
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], web.UNAVAILABLE)
        self.thread.join(10)
        self.assertFalse(self.thread.is_alive())
        self.assertIsInstance(self.fatal, ServiceUnavailable)
