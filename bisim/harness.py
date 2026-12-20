"""Trusted synthetic observations. Inventory data cannot select a destination or executable."""

import csv
import hashlib
import json
import secrets
import tempfile
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .sandbox import _FLAGS, Sandbox
from .source import ConfigurationError

_SCRIPT = Path(__file__).with_name("harness_data") / "availability.cjs"
_LOOPBACK = "127.0.0.1"


def _prepare(channel: str, side: str, write: bool) -> tuple[str, Sandbox | None, bytes]:
    if channel not in ("file", "http", "image", "browser") or side not in ("source", "target"):
        raise ValueError("Unsupported fixture.")
    if type(write) is not bool or (write and channel != "http"):
        raise ValueError("Writes require a synthetic HTTP tenant.")
    try:
        runner = Sandbox() if channel in ("image", "browser") else None
        script = _SCRIPT.read_bytes() if runner else b""
        digest = hashlib.sha256(Path(__file__).read_bytes())
        digest.update(f"/{channel}/{side}/{write}/".encode())
        if runner:
            digest.update(runner.image.encode("ascii"))
            digest.update(script)
        return digest.hexdigest(), runner, script
    except (ConfigurationError, OSError):
        raise ValueError("Check the installed fixture and local pilot runtime.") from None


def fingerprint(channel: str, side: str, *, allow_write: bool = False) -> str:
    """Resolve the approved local fixture before freezing a plan."""
    return _prepare(channel, side, allow_write)[0]


def _file(side: str) -> int:
    # Each pass starts with new input and output files. Neither path is caller-controlled.
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        if side == "source":
            source = folder / "copies.csv"
            source.write_bytes(b"branch,loaned\nnorth,0\nsouth,0\nnorth,1\n")
            with source.open(encoding="ascii", newline="") as stream:
                count = sum(
                    row["branch"] == "north" and row["loaned"] == "0"
                    for row in csv.DictReader(stream)
                )
        else:
            source = folder / "inventory.json"
            source.write_bytes(b'{"north":{"total":2,"active":1},"south":{"total":1,"active":0}}')
            branch = json.loads(source.read_bytes())["north"]
            count = branch["total"] - branch["active"]
        artifact = folder / "available.txt"
        with artifact.open("xb") as output:
            output.write(str(count).encode("ascii"))
        with artifact.open("rb") as result:
            return _parse(result.read(2))


def _parse(raw: bytes) -> int:
    if raw not in (b"0", b"1", b"2"):
        raise ValueError("Invalid availability observation.")
    return int(raw)


class _Tenant(HTTPServer):
    """One fresh in-memory tenant. Handle one bounded request per driver call."""

    allow_reuse_address = False
    timeout = 2

    def __init__(self, side: str, release: str, write: bool):
        self.side = side
        self.release = release
        self.tenant = secrets.token_hex(16)
        self.receipt = secrets.token_hex(16) if write else None
        self.active = int(write)
        super().__init__((_LOOPBACK, 0), _Handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(self.timeout)
        return connection, address

    def handle_error(self, request, client_address):
        # Do not print private requests or traces. The driver fails on a missing response.
        pass


class _Handler(BaseHTTPRequestHandler):
    server: _Tenant

    def log_message(self, *args):
        pass

    def _serve(self):
        server = self.server
        if (
            self.headers.get_all("Host") != [f"{_LOOPBACK}:{server.server_port}"]
            or self.headers.get_all("X-Tenant") != [server.tenant]
            or self.headers.get_all("If-Match") != [server.release]
        ):
            self.send_error(403)
            return
        check = self.command == "GET" and self.path == "/release"
        if self.command == "POST":
            if (
                self.path != "/return"
                or not server.receipt
                or self.headers.get_all("X-Reset") != [server.receipt]
                or self.headers.get_all("Content-Length") != ["0"]
                or "Transfer-Encoding" in self.headers
            ):
                self.send_error(403)
                return
            server.receipt = None
            server.active -= 1
        elif not check and self.path != "/availability":
            self.send_error(404)
            return
        if server.side == "source":
            count = 1 - server.active
        else:
            count = int(server.active == 0)
        body = b"ready" if check else str(count).encode("ascii")
        self.send_response_only(200)
        self.send_header("ETag", server.release)
        self.send_header("X-Tenant", server.tenant)
        if check and server.receipt:
            self.send_header("X-Reset", server.receipt)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _serve


def _request(
    server: _Tenant, release: str, path: str, receipt: str | None = None
) -> tuple[bytes, str | None]:
    # No proxy, URL parsing, redirect handling or automatic retry. Only this listening socket.
    headers = {"X-Tenant": server.tenant, "If-Match": release}
    if receipt:
        headers["X-Reset"] = receipt
    with closing(HTTPConnection(_LOOPBACK, server.server_port, timeout=2)) as client:
        client.request("POST" if path == "/return" else "GET", path, headers=headers)
        server.handle_request()
        with client.getresponse() as response:
            if (
                response.status != 200
                or response.getheader("Location") is not None
                or response.getheader("ETag") != release
                or response.getheader("X-Tenant") != server.tenant
                or response.length not in (1, 5)
            ):
                raise ValueError("Endpoint pin or authorization check failed.")
            return response.read(6), response.getheader("X-Reset")


def _http(side: str, release: str, write: bool) -> int:
    with _Tenant(side, release, write) as server:
        health, receipt = _request(server, release, "/release")
        if health != b"ready" or (write and (not receipt or receipt != server.receipt)):
            raise ValueError("Missing tenant reset receipt.")
        result, _ = _request(server, release, "/return" if write else "/availability", receipt)
        if _request(server, release, "/release") != (b"ready", None):
            raise ValueError("Release changed or reset receipt was not consumed.")
        return _parse(result)


def _container(runner: Sandbox, channel: str, side: str, release: str, script: bytes) -> int:
    name = "bisim-" + secrets.token_hex(16) + "-" + secrets.token_hex(8)
    try:
        result = runner._run(
            "run",
            "-i",
            *_FLAGS,
            "--name",
            name,
            "--network=none",
            "--memory=1g",
            "--workdir=/opt/bisim",
            runner.image,
            "timeout",
            "-s",
            "KILL",
            "15",
            "node",
            "-",
            channel,
            side,
            release,
            data=script,
        )
        return _parse(result.encode("ascii"))
    finally:
        runner._remove("container", name)


def run(
    channel: str, side: str, *, expected: str | None = None, allow_write: bool = False
) -> list[dict]:
    """Collect a single observation without ever accepting a caller-supplied URL or path."""
    if allow_write and not expected:
        raise ValueError("Writes require a pinned synthetic HTTP tenant.")
    release, runner, script = _prepare(channel, side, allow_write)
    if expected is not None and release != expected:
        raise ValueError("Fixture changed since the plan was frozen.")
    try:
        if runner:
            count = _container(runner, channel, side, release, script)
        elif channel == "http":
            count = _http(side, release, allow_write)
        else:
            count = _file(side)
    except (ConfigurationError, HTTPException, OSError, UnicodeError):
        raise ValueError("The isolated fixture could not complete.") from None
    return [{"rule": "available", "type": "integer", "value": count}]
