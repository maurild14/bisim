"""Loopback preview fixture. PostgreSQL stays in a portless, ephemeral Linux namespace."""

import hashlib
import http.client
import json
import os
import secrets
import threading
from contextlib import contextmanager, nullcontext, suppress
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from api.auto import handler
from bisim import auto_runner, transfer_postgres
from bisim.repo_store import uid


class Website(handler):
    def do_GET(self):
        route = self.path.split("?")[0]
        name = "index.html" if route == "/" else route[1:]
        types = {
            "index.html": "text/html",
            "viewer.js": "text/javascript",
            "styles.css": "text/css",
        }
        if name not in types:
            return self.send_error(404)
        body = (Path("viewer/dist") / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types[name])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def lines(stream, output):
    # The original transfer fixture reads small records. Allow an encrypted ZIP on this pipe.
    try:
        while line := stream.readline(5_000_000):
            if not line.endswith(b"\n"):
                break
            output.put_nowait(line.rstrip(b"\r\n"))
    finally:
        output.put_nowait(b"")


@contextmanager
def preview(pin):
    from cryptography.fernet import Fernet

    gate = threading.Lock()

    class Connection:
        @contextmanager
        def transaction(self):
            with gate:
                pg.admin.call("BEGIN")
                try:
                    yield
                except BaseException:
                    pg.admin.call("ROLLBACK")
                    raise
                else:
                    pg.admin.call("COMMIT")

        def execute(self, statement, args=()):
            query = transfer_postgres._bind(statement.replace("%s", "?"), args)
            if query.startswith("SELECT") or "RETURNING" in query:
                query = "WITH r AS (" + query + ") SELECT row_to_json(r) FROM r"
            result = pg.admin.call(query)
            return SimpleNamespace(
                rowcount=result.rowcount, fetchone=lambda: next(iter(result.rows), None)
            )

    def local(host, timeout):
        assert host == endpoint
        return http.client.HTTPConnection(host, timeout=timeout)

    def fingerprint(value):
        return hashlib.sha256(value.encode()).hexdigest()

    code, password, invite, token = [secrets.token_hex(32) for _ in range(4)]
    account = {"password_hash": fingerprint(password), "enrollment_hash": fingerprint(invite)}
    identity = uid()
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Website) as site,
        patch.object(transfer_postgres, "_lines", lines),
        transfer_postgres.server() as pg,
    ):
        for name in ("relay.sql", "relay_cleanup.sql"):
            pg.admin.call(Path("scripts", name).read_text())
        endpoint = "127.0.0.1:" + str(site.server_port)
        origin = "http://" + endpoint
        device = auto_runner.Device(
            {
                "kind": "paired",
                "host": endpoint,
                "device": identity,
                "token": token,
                "allowed": [pin],
                "inference": True,
            }
        )
        # Patch only the runner's client. Keep HTTPS for real GitHub intake.
        transport = SimpleNamespace(client=SimpleNamespace(HTTPSConnection=local))
        with (
            patch.dict(
                os.environ,
                BISIM_PRIVATE_PREVIEW="1",
                BISIM_ORIGIN=origin,
                BISIM_RELAY_ACCOUNTS=json.dumps({"demo": account}),
                BISIM_RELAY_KEY=Fernet.generate_key().decode(),
                DATABASE_URL="fixture",
            ),
            patch("psycopg.connect", side_effect=lambda *a, **kw: nullcontext(Connection())),
            patch.object(auto_runner, "http", transport),
        ):
            done = threading.Event()

            def poll():
                while not done.wait(0.15):
                    # The real runner also keeps polling after a dropped connection.
                    with suppress(OSError, http.client.HTTPException):
                        device.poll()

            web = threading.Thread(target=site.serve_forever, daemon=True)
            worker = threading.Thread(target=poll, daemon=True)
            web.start()
            try:
                auto_runner.rpc(
                    endpoint,
                    {
                        "action": "enroll",
                        "account": "demo",
                        "invite": invite,
                        "device": identity,
                        "kind": "paired",
                        "challenge": fingerprint(code),
                        "verifier": fingerprint(token),
                    },
                )
                worker.start()
                yield (
                    device.jobs,
                    {"TEST_VIEW": origin, "TEST_CODE": code, "TEST_PASSWORD": password},
                )
            finally:
                done.set()
                if worker.is_alive():
                    worker.join(15)
                site.shutdown()
                web.join()
