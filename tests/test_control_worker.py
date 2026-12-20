"""S01 and S02 end to end: HTTP control, managed workers, recovery and Temporal waits."""

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from control_fixture import ROOT
from test_auto_jobs import JobsTests
from test_control import Plane, migration

from bisim import auto_agents, control_http, github_app, repo_intake
from bisim.control_worker import Session, Worker, import_checkpoint
from bisim.repo_store import Denied, uid

with contextlib.suppress(ImportError):
    from temporalio import workflow as _workflow

    @_workflow.defn(name="bisim-job-v1", sandboxed=False)
    class Changed:
        """A new version that forgot the first database read."""

        @_workflow.signal
        def wake(self):
            pass

        @_workflow.run
        async def run(self, tenant: str, job: str) -> str:
            await _workflow.sleep(5)
            return "changed"


class Killed(BaseException):
    """The process disappears: no handler, cleanup or further message."""


class InstallationTokens(unittest.TestCase):
    """The exchange runs against a local stand-in that verifies the real signature."""

    @classmethod
    def setUpClass(cls):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(65537, 2048)
        cls.pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cls.public = key.public_key()

    def serve(self, **answer):
        from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
        from cryptography.hazmat.primitives.hashes import SHA256

        test = self

        class Api(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                import base64

                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                signed, _, mark = self.headers["Authorization"][7:].rpartition(".")
                raw = base64.urlsafe_b64decode(mark + "==")
                test.public.verify(raw, signed.encode(), PKCS1v15(), SHA256())
                test.seen = (self.path, body)
                until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3000))
                data = {
                    "token": "synthetic",
                    "expires_at": until,
                    "permissions": body["permissions"],
                    "repositories": [{"full_name": "demo/app"}],
                    **answer,
                }
                self.send_response(201)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

        server = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return github_app.issuer(5, self.pem, api=f"http://127.0.0.1:{server.server_port}")

    def test_token_is_limited_to_one_repository_and_read_access(self):
        found = self.serve()("demo/app", 7)
        self.assertEqual(found["token"], "synthetic")
        self.assertEqual(
            self.seen,
            (
                "/app/installations/7/access_tokens",
                {"repositories": ["app"], "permissions": {"contents": "read"}},
            ),
        )

    def test_broader_or_longer_grants_are_refused(self):
        for answer in (
            {"permissions": {"contents": "write"}},
            {"permissions": {"contents": "read", "issues": "read"}},
            {"repositories": [{"full_name": "demo/other"}]},
            {"expires_at": "2099-01-01T00:00:00Z"},
        ):
            with self.assertRaisesRegex(Denied, "unexpected_grant"):
                self.serve(**answer)("demo/app", 7)

    def test_intake_sends_the_token_only_to_github_and_never_on_redirect(self):
        seen = []

        class Opener:
            def open(self, request, timeout):
                seen.append(request.get_header("Authorization"))
                raise OSError

        token = repo_intake.TOKEN.set("synthetic")
        self.addCleanup(repo_intake.TOKEN.reset, token)
        with patch("urllib.request.build_opener", return_value=Opener()):
            for url in ("https://api.github.com/x", "https://example.test/x"):
                with self.assertRaises(ValueError):
                    repo_intake._get(url, 10)
        self.assertEqual(seen, ["Bearer synthetic", None])
        moved = repo_intake._Redirect().redirect_request(
            None, None, 302, "", {}, "https://codeload.github.com/x"
        )
        self.assertIsNone(moved.get_header("Authorization"))


@unittest.skipUnless(os.getenv("BISIM_CONTROL_E2E") == "1", "requires Docker PostgreSQL 17")
class Managed(JobsTests):
    """The scripted library journey runs through HTTP with no paid session."""

    setUpClass = classmethod(Plane.setUpClass.__func__)

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.lab = Plane.make(self)
        self.user = self.lab.users["north"]
        self.server = control_http.Server(self.lab.control, issuer=lambda **_: {"token": "t"})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.api = control_http.Client(self.origin)
        self.addCleanup(self.api.close)
        for item in (
            patch.object(auto_agents, "unchanged", return_value=True),
            # Engine changes have their own controls. Keep edits elsewhere out of this suite.
            patch("bisim.auto_flow.engine", return_value="e1"),
            patch("bisim.control_worker.engine", return_value="e1"),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.worker = Worker(self.api, self.lab.worker(), heartbeat=1)

    def start(self, **over):
        body = {k: v for k, v in self.request.items() if k not in ("action", "key")}
        self.key = uid()
        return self.api.submit(self.user, self.key, {**body, **over})

    def work(self, launch=None):
        with patch.object(auto_agents, "launch", side_effect=launch or self.launch):
            return self.worker.once()

    def charges(self):
        rows = self.lab.sql("SELECT state FROM bisim_control.charges ORDER BY at, attempt")
        return [r[0] for r in rows]

    def test_url_to_download_through_separate_processes_boundaries(self):
        job = self.start()
        self.assertEqual(job["state"], "queued")
        self.assertTrue(self.work())
        view = self.api.view(self.user, job["id"])
        self.assertEqual((view["state"], view["eligibility"]), ("completed", "verified"))
        data = self.api.download(self.user, job["id"], view["revision"])
        self.assertTrue(data.startswith(b"PK"))
        self.assertEqual(view["report"]["id"], job["id"])
        self.assertEqual(self.charges(), ["settled"] * 3)
        # Repeating the original request changes nothing and starts nothing.
        body = {k: v for k, v in self.request.items() if k not in ("action", "key")}
        self.assertEqual(self.api.submit(self.user, self.key, body)["id"], job["id"])
        self.assertFalse(self.work())
        self.assertEqual(self.roles, ["analyst", "author", "reviewer"])
        rows = self.api.events(self.user, job["id"])["events"]
        self.assertGreater(len(rows), 8)
        # The managed copy never outlives the lease.
        left = list((self.jobs.store.root.parent).glob("managed-*"))
        self.assertEqual(left, [])

    def test_observations_and_local_conflicts_reach_the_decision_service(self):
        from test_phase1_evidence import Streaming

        item = patch("bisim.auto_library.Worker", side_effect=lambda d, c, seen: Streaming(seen))
        item.start()
        self.addCleanup(item.stop)
        job, inserted = self.start(), []
        real = Session.push

        def push(session, record, **kw):
            if record["step"] == "compare" and not inserted:
                inserted.append(1)
                with session.jobs.store.transaction() as tx:
                    tx.db.execute(
                        "INSERT INTO automatic_outbox_v1(job,kind,body) VALUES(?,?,?)",
                        (record["id"], "conflict", "[]"),
                    )
            real(session, record, **kw)

        with patch.object(Session, "push", push):
            self.work()
        found = self.lab.sql("SELECT count(*) FROM bisim_control.observations")[0][0]
        self.assertGreater(found, 3)
        view = self.api.view(self.user, job["id"])
        self.assertEqual(
            (view["eligibility"], view["download"]), ("disputed", False), view["reason"]
        )

    def test_short_connection_loss_does_not_stop_a_job(self):
        job, failures = self.start(), iter([ConnectionError, ConnectionError])
        real = self.api.sync

        def flaky(*args, **kw):
            if error := next(failures, None):
                raise error
            return real(*args, **kw)

        with patch.object(self.api, "sync", flaky):
            self.work()
        self.assertEqual(self.api.view(self.user, job["id"])["eligibility"], "verified")

    def kill_after(self, message):
        """Stop the worker between two effects, as a power loss would."""
        real = Session.push

        def push(session, job, **kw):
            real(session, job, **kw)
            if job["operation"] == message:
                raise Killed

        return patch.object(Session, "push", push)

    def test_replacement_worker_continues_without_repeating_a_paid_start(self):
        job = self.start()
        with self.kill_after("Testing the submitted package"), contextlib.suppress(Killed):
            self.work()
        before = list(self.roles)
        self.assertEqual(before, ["analyst", "author"])
        self.lab.control.offset += 61
        self.lab.control.coordinate()
        self.worker = Worker(self.api, self.lab.worker(), heartbeat=1)
        self.assertTrue(self.work())
        view = self.api.view(self.user, job["id"])
        self.assertEqual(view["eligibility"], "verified", view["reason"])
        self.assertEqual(len(self.roles), 3, (before, self.roles))
        self.assertEqual(self.charges(), ["settled"] * 3)

    def test_worker_lost_during_a_paid_start_waits_for_the_owner(self):
        job = self.start()

        def vanish(role, *args, **kw):
            self.roles.append(role)
            raise Killed

        with contextlib.suppress(Killed):
            self.work(vanish)
        self.assertEqual(self.charges(), ["dispatched"])
        self.lab.control.offset += 61
        self.lab.control.coordinate()
        view = self.api.view(self.user, job["id"])
        self.assertEqual((view["state"], view["reason"]), ("waiting", "uncertain_start"))
        self.assertFalse(self.work())
        self.roles.clear()
        body = {"action": "resume", "acknowledge": True}
        self.api.command(self.user, job["id"], uid(), view["revision"], body)
        self.assertTrue(self.work())
        view = self.api.view(self.user, job["id"])
        self.assertEqual(view["eligibility"], "verified", view["reason"])
        self.assertEqual(sorted(self.charges()), ["settled"] * 3 + ["uncertain"])
        self.assertEqual(view["report"]["starts"], 4)

    def test_late_acknowledgement_continues_the_job_with_a_new_limit(self):
        job = self.start()

        def vanish(role, *args, **kw):
            raise Killed

        with contextlib.suppress(Killed):
            self.work(vanish)
        self.lab.control.offset += 61
        self.lab.control.coordinate()
        view = self.api.view(self.user, job["id"])
        real = time.time
        with patch("time.time", lambda: real() + 3600):
            body = {"action": "resume", "acknowledge": True}
            self.api.command(self.user, job["id"], uid(), view["revision"], body)
            self.assertTrue(self.work())
        view = self.api.view(self.user, job["id"])
        self.assertEqual(view["eligibility"], "verified", view["reason"])

    def test_overloaded_service_is_retried_and_not_a_decision(self):
        with (
            patch.object(self.lab.control, "claim", side_effect=Denied("busy")),
            self.assertRaises(ConnectionError),
        ):
            self.api.claim(self.worker.token)

    def test_worker_deletes_abandoned_copies_while_it_runs(self):
        from bisim import control_worker

        stop, calls = threading.Event(), []

        def sweep():
            calls.append(1)
            if len(calls) == 2:
                stop.set()

        with (
            patch.object(control_worker, "sweep_orphans", sweep),
            patch.object(control_worker, "ORPHAN_SWEEP", 0),
            patch.object(self.worker, "once", return_value=False),
        ):
            self.worker.serve(stop, idle=0.01)
        self.assertEqual(len(calls), 2)

    def test_cancelled_worker_stops_before_the_next_effect(self):
        job = self.start()

        def cancel(role, settings, view, **options):
            state = self.api.view(self.user, job["id"])
            self.api.command(self.user, job["id"], uid(), state["revision"], {"action": "stop"})
            return self.launch(role, settings, view, **options)

        self.work(cancel)
        view = self.api.view(self.user, job["id"])
        self.assertEqual((view["state"], view["download"]), ("stopped", False))
        self.assertEqual(self.roles, ["analyst"])
        self.assertEqual(self.charges(), ["uncertain"])

    def test_daily_limit_stops_before_a_client_starts(self):
        self.lab.sql("UPDATE bisim_control.tenants SET max_daily_starts=0")
        job = self.start()
        self.work()
        view = self.api.view(self.user, job["id"])
        self.assertEqual((view["state"], self.roles), ("waiting", []))
        self.assertIn("aily start limit", view["reason"])
        self.assertNotIn("dispatched", self.charges())

    def test_resume_reaches_the_replacement_with_the_owner_command(self):
        self.lab.sql("UPDATE bisim_control.tenants SET max_daily_starts=0")
        job = self.start()
        self.work()
        view = self.api.view(self.user, job["id"])
        self.lab.sql("UPDATE bisim_control.tenants SET max_daily_starts=9")
        self.api.command(self.user, job["id"], uid(), view["revision"], {"action": "resume"})
        self.work()
        view = self.api.view(self.user, job["id"])
        self.assertEqual(view["eligibility"], "verified", view["reason"])

    def test_checkpoint_cannot_write_outside_its_job(self):
        import io
        import zipfile

        for name in ("files/../../escape", "/files/x", "files/C:x", "other/x"):
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as z:
                z.writestr("record.json", json.dumps({"job": {"id": "a" * 32}, "rows": {}}))
                z.writestr(name, "x")
            with self.assertRaises(Denied), tempfile.TemporaryDirectory() as state:
                from bisim.auto_jobs import Jobs

                with patch.dict(os.environ, BISIM_STATE_HOME=os.path.realpath(state)):
                    import_checkpoint(Jobs(namespace="other"), raw.getvalue(), "a" * 32, [])

    def test_operator_commands_provision_and_revoke_without_printing_verifiers(self):
        import io

        from bisim.cli import main

        env = {
            "BISIM_CONTROL_OWNER_URL": self.lab.owner,
            "DATABASE_URL": self.lab.dsn,
            "BISIM_OBJECTS": os.path.realpath(self.folder),
            "BISIM_TENANT_KEYS": json.dumps(self.lab.keys),
        }

        def ask(*args):
            out = io.StringIO()
            with patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                code = main(["control", *args])
            return code, json.loads(out.getvalue())

        self.assertEqual(ask("tenant", "east", "--queued", "1"), (0, {"tenant": "east"}))
        _, grant = ask("grant", "east", "person", "--scope", "read", "--scope", "start")
        self.assertEqual(set(grant), {"grant", "token"})
        self.assertEqual(self.api.request("GET", "/v1/jobs", grant["token"])["jobs"], [])
        with self.assertRaisesRegex(Denied, "not_authorized"):
            self.api.command(grant["token"], "a" * 32, uid(), 1, {"action": "stop"})
        self.assertEqual(ask("revoke", grant["grant"])[0], 0)
        with self.assertRaises(Denied):
            self.api.request("GET", "/v1/jobs", grant["token"])
        self.assertEqual(ask("revoke", grant["grant"])[0], 3)
        runtime = ("--runtime", "runsc", "--capability", "inspect")
        _, worker = ask("worker", *runtime)
        self.assertIsNone(self.api.claim(worker["token"], "e1"))
        self.assertIn("alerts", ask("metrics")[1])
        env.pop("DATABASE_URL")
        with patch.dict(os.environ):
            os.environ.pop("DATABASE_URL", None)
            self.assertEqual(ask("metrics"), (3, {"error": "Set DATABASE_URL"}))

    def test_funnel_counts_every_input_and_blocker(self):
        self.start()
        self.work()
        self.lab.sql("UPDATE bisim_control.tenants SET max_daily_starts=0")
        self.start()
        self.work()
        self.start()
        from bisim.control_cli import funnel

        rows = funnel(self.lab.owner)
        self.assertEqual(rows["inputs"], 3)
        self.assertEqual(rows["successes"], 1)
        self.assertEqual(sum(r["jobs"] for r in rows["outcomes"]), 3)
        self.assertIn("queued", [r["state"] for r in rows["outcomes"]])

    def test_disabling_new_jobs_keeps_receipts_and_downloads(self):
        job = self.start()
        self.work()
        with patch.dict(os.environ, BISIM_AUTONOMOUS="0"):
            with self.assertRaisesRegex(Denied, "automatic_starts_disabled"):
                self.start()
            view = self.api.view(self.user, job["id"])
            self.assertEqual(view["report"]["receipt"]["accepted_by"], "policy")
            data = self.api.download(self.user, job["id"], view["revision"])
            self.assertTrue(data.startswith(b"PK"))

    def test_http_statuses_distinguish_conflict_denial_and_backpressure(self):
        job = self.start()
        with self.assertRaisesRegex(Denied, "key_conflict"):
            self.api.submit(self.user, self.key, migration())
        import http.client

        def code(method, path, token, body=b"", **headers):
            link = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
            link.request(method, path, body, {"Authorization": "Bearer " + token, **headers})
            answer = link.getresponse()
            answer.read()
            link.close()
            return answer.status

        good = json.dumps(migration()).encode()
        path = "/v1/jobs/" + job["id"]
        south = self.lab.users["south"]
        self.assertEqual(
            code("POST", "/v1/jobs", self.user, good, **{"Idempotency-Key": uid()}), 202
        )
        self.assertEqual(
            code("POST", "/v1/jobs", self.user, good, **{"Idempotency-Key": self.key}), 409
        )
        self.assertEqual(code("GET", path, self.user), 200)
        self.assertEqual(code("GET", path, south), 404)
        self.assertEqual(code("GET", path, "guess"), 401)
        self.assertEqual(code("GET", "/v1/metrics", self.user), 404)
        self.lab.sql("UPDATE bisim_control.tenants SET max_queued=0")
        self.assertEqual(
            code("POST", "/v1/jobs", self.user, good, **{"Idempotency-Key": uid()}), 429
        )
        stop = json.dumps({"action": "stop"}).encode()
        headers = {"Idempotency-Key": uid(), "If-Match": "99"}
        self.assertEqual(code("POST", path + "/commands", self.user, stop, **headers), 409)

    def test_hosted_viewer_actions_read_the_managed_decision(self):
        import base64
        import http.client
        from http.server import ThreadingHTTPServer

        from api import auto as hosted
        from bisim.auto_relay import fingerprint

        password = uid() * 2
        accounts = {"demo": {"password_hash": fingerprint(password), "grant": self.user}}
        site = ThreadingHTTPServer(("127.0.0.1", 0), hosted.handler)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        env = {
            "BISIM_MANAGED": "1",
            "BISIM_PRIVATE_PREVIEW": "1",
            "BISIM_ORIGIN": "https://lab.example.test",
            "BISIM_RELAY_ACCOUNTS": json.dumps(accounts),
        }
        self.worker.catalog = lambda: {"enabled": True, "providers": [], "languages": []}

        def ask(secret=password, origin=env["BISIM_ORIGIN"], **body):
            sign = base64.b64encode(f"demo:{secret}".encode()).decode()
            link = http.client.HTTPConnection("127.0.0.1", site.server_port)
            headers = {
                "Content-Type": "application/json",
                "Authorization": "Basic " + sign,
                "Origin": origin,
            }
            link.request("POST", "/api/auto", json.dumps(body).encode(), headers)
            answer = link.getresponse()
            data = json.loads(answer.read())
            link.close()
            return answer.status, data

        with patch.dict(os.environ, env), patch.object(hosted, "PLANE", [self.lab.control]):
            self.assertEqual(ask(action="recent", secret="x" * 64)[0], 403)
            self.assertEqual(ask(action="recent", origin="https://other.example.test")[0], 403)
            self.assertFalse(ask(action="capabilities")[1]["online"])
            start = dict(self.request, key=uid())
            status, queued = ask(**start)
            self.assertEqual((status, queued["state"]), (200, "queued"))
            self.assertEqual(ask(**start)[1]["id"], queued["id"])
            self.work()
            self.assertTrue(ask(action="capabilities")[1]["online"])
            done = ask(action="status", id=queued["id"])[1]
            self.assertEqual((done["state"], done["download"]), ("verified", True))
            self.assertEqual(done["receipt"]["accepted_by"], "policy")
            rows = ask(action="recent")[1]["jobs"]
            self.assertEqual([r["state"] for r in rows], ["verified"])
            packed = ask(action="download", id=done["id"], revision=done["revision"])[1]["zip"]
            self.assertTrue(base64.b64decode(packed).startswith(b"PK"))

    def test_client_survives_a_connection_the_server_closed(self):
        job = self.start()
        self.api.local.link.sock.close()
        self.assertEqual(self.api.view(self.user, job["id"])["id"], job["id"])

    def test_plain_http_is_refused_outside_loopback(self):
        with self.assertRaisesRegex(Denied, "https"):
            control_http.Client("http://control.example.test")


@unittest.skipUnless(os.getenv("BISIM_CONTROL_E2E") == "1", "requires Docker PostgreSQL 17")
class Processes(unittest.TestCase):
    """S01 with real processes. The lease expires in real time, so this takes over a minute."""

    setUpClass = classmethod(Plane.setUpClass.__func__)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.lab = Plane.make(self)
        self.log = Path(self.folder) / "launches.log"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.env = os.environ | {
            "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "tests")]),
            "DATABASE_URL": self.lab.dsn,
            "BISIM_OBJECTS": os.path.realpath(self.folder),
            "BISIM_TENANT_KEYS": json.dumps(self.lab.keys),
            "BISIM_DRILL_LOG": str(self.log),
        }

    def spawn(self, *args, **env):
        process = subprocess.Popen(
            [sys.executable, *args],
            env=self.env | env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def until(self, check, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with contextlib.suppress(OSError):
                if check():
                    return
            time.sleep(0.3)
        self.fail("condition not reached")

    def test_killed_service_coordinator_and_worker_lose_and_repeat_nothing(self):
        cli = ("-m", "bisim", "control")
        origin = f"http://127.0.0.1:{self.port}"
        serve = (*cli, "serve", "--port", str(self.port))
        server, coordinator = self.spawn(*serve), self.spawn(*cli, "coordinate")
        api, user = control_http.Client(origin), self.lab.users["north"]
        self.addCleanup(api.close)
        key, body = (
            uid(),
            {
                "source": "https://github.com/demo/synthetic",
                "mode": "migrate",
                "language": "python",
                "export": True,
            },
        )
        self.until(lambda: api.submit(user, key, body), 30)
        job = api.submit(user, key, body)["id"]
        child = str(ROOT / "tests/control_child.py")
        worker = self.spawn(
            child, origin, BISIM_WORKER_TOKEN=self.lab.worker(), BISIM_DRILL_HOLD="2"
        )
        self.until(self.log.with_suffix(".held").exists, 60)
        before = self.lab.sql("SELECT count(*) FROM bisim_control.events")[0][0]
        for process in (worker, coordinator, server):
            process.kill()
            process.wait()
        with self.assertRaises(ConnectionError):
            api.view(user, job)

        self.spawn(*serve)
        self.until(lambda: api.submit(user, key, body)["id"] == job, 30)
        self.assertEqual(api.view(user, job)["state"], "running")
        self.lab.sql("UPDATE bisim_control.outbox SET delivered=NULL")
        self.spawn(*cli, "coordinate")
        self.spawn(child, origin, BISIM_WORKER_TOKEN=self.lab.worker())
        self.until(lambda: api.view(user, job)["state"] == "completed", 150)

        view = api.view(user, job)
        self.assertEqual(view["eligibility"], "verified", view["reason"])
        self.assertEqual(self.log.read_text().split(), ["analyst", "author", "reviewer"])
        charges = self.lab.sql("SELECT state FROM bisim_control.charges")
        self.assertEqual([c[0] for c in charges], ["settled"] * 3)
        self.assertGreater(self.lab.sql("SELECT count(*) FROM bisim_control.events")[0][0], before)
        self.assertEqual(self.lab.sql("SELECT count(*) FROM bisim_control.jobs")[0][0], 1)
        self.assertTrue(api.download(user, job, view["revision"]).startswith(b"PK"))


# These inherited journeys belong to the local suite.
for _name in [n for n in dir(JobsTests) if n.startswith("test")]:
    if _name not in Managed.__dict__:
        setattr(Managed, _name, None)


TEMPORAL = os.getenv(
    "BISIM_TEMPORAL_IMAGE",
    "temporalio/temporal@sha256:6a61f3ebaed5f315cec908d140fc2837d2f81ff8bacd006cbbcb9ad7285ed1fa",
)


@unittest.skipUnless(os.getenv("BISIM_TEMPORAL_E2E") == "1", "requires the Temporal dev server")
class Orchestration(unittest.TestCase):
    setUpClass = classmethod(Plane.setUpClass.__func__)
    make, submit, lease = Plane.make, Plane.submit, Plane.lease

    def setUp(self):
        from control_fixture import docker

        Plane.setUp(self)
        self.cid = docker(
            *("run", "-d", "--rm", "--pull=never", "--label=org.bisim.control=1"),
            *("--memory=300m", "-p", "127.0.0.1::7233", TEMPORAL),
            *("server", "start-dev", "--headless", "--ip", "0.0.0.0"),
        )
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", self.cid], capture_output=True)
        port = docker("port", self.cid, "7233/tcp").splitlines()[0].rsplit(":", 1)[1]
        self.address = "127.0.0.1:" + port

    @contextlib.contextmanager
    def coordinator(self):
        from bisim.control_temporal import orchestrate

        stop, failure = threading.Event(), []

        def run():
            for _ in range(60):
                try:
                    return asyncio.run(orchestrate(self.lab.control, self.address, stop, idle=0.1))
                except RuntimeError as error:  # the dev server is still starting
                    failure[:] = [error]
                    time.sleep(0.5)

        thread = threading.Thread(target=run)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(30)
            self.assertFalse(thread.is_alive(), failure)

    def until(self, check, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if check():
                return
            time.sleep(0.2)
        self.fail("condition not reached")

    def state(self, job):
        return self.lab.control.view(self.lab.users["north"], job["id"])["state"]

    def test_coordinator_and_worker_loss_recover_one_job_once(self):
        job = self.submit()
        with self.coordinator():
            self.until(
                lambda: (
                    not self.lab.sql("SELECT 1 FROM bisim_control.outbox WHERE delivered IS NULL")
                )
            )
            self.assertIsNotNone(self.lease())
        # Both the coordinator and the worker are gone. The lease runs out meanwhile.
        self.lab.control.offset += 61
        self.assertEqual(self.state(job), "running")
        # Redeliver every request, as a lost acknowledgement would.
        self.lab.sql("UPDATE bisim_control.outbox SET delivered=NULL")
        with self.coordinator():
            self.until(lambda: self.state(job) == "queued")
            lease = self.lease()
            self.assertEqual(lease["generation"], 2)
            self.lab.control.finish(self.token, lease["fence"], {"state": "inspected"})
            asyncio.run(self.history(job))
        rows = self.lab.sql("SELECT kind FROM bisim_control.events ORDER BY seq")
        self.assertEqual([r[0] for r in rows], ["submit", "claim", "recover", "claim", "finish"])

    async def history(self, job):
        """One workflow finished, and its history replays without executing an activity."""
        from temporalio import workflow
        from temporalio.client import Client
        from temporalio.worker import Replayer

        from bisim.control_temporal import JobWorkflow

        client = await Client.connect(self.address)
        handle = client.get_workflow_handle("north-" + job["id"])
        self.assertEqual(await handle.result(), "completed")
        found = [w async for w in client.list_workflows()]
        self.assertEqual({w.id for w in found}, {"north-" + job["id"]})
        history = await handle.fetch_history()
        await Replayer(workflows=[JobWorkflow]).replay_workflow(history)
        self.assertNotIn("demo/app", history.to_json())

        # An incompatible new version is caught before it can take over running work.
        with self.assertRaises(workflow.NondeterminismError):
            await Replayer(workflows=[Changed]).replay_workflow(history)


if __name__ == "__main__":
    unittest.main()
