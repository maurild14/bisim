"""HTTP boundary for the managed control plane. No repository execution happens here."""

from __future__ import annotations

import http.client
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .control_objects import CHUNK, Transfers
from .inventory import _json
from .repo_store import Denied, require

LIMIT = 4 * 1024 * 1024
STATUS = {
    401: {"sign_in", "invalid_worker"},
    403: {
        "not_authorized",
        "repository_not_authorized",
        "private_code_disclosure",
        "automatic_starts_disabled",
        "tenant_disabled",
        "grant_expired",
    },
    404: {"record_unavailable", "artifact_unavailable", "not_found"},
    409: {"key_conflict", "stale_revision", "lease_lost", "duplicate_dispatch", "uncertain_start"},
    429: {"queue_full", "daily_start_limit", "busy"},
}
JOB = re.compile(r"/v1/jobs/([0-9a-f]{32})(?:/(events|commands|bundle))?")


def status_for(reason):
    return next((code for code, names in STATUS.items() if reason in names), 422)


class Handler(BaseHTTPRequestHandler):
    server_version = "bisim"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *args):
        pass

    def _answer(self, code, value):
        raw = type(value) is bytes
        data = value if raw else json.dumps(value, allow_nan=False, default=float).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream" if raw else "application/json")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        for key, text in getattr(self, "extra", {}).items():
            self.send_header(key, text)
        if code == 429:
            self.send_header("Retry-After", "5")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self):
        self.extra = {}
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= LIMIT or self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                raise Denied("input_limit")
            body = self.rfile.read(size)
            auth = self.headers.get("Authorization", "")
            code, value = self._route(auth.removeprefix("Bearer "), body)
        except Denied as error:
            code, value = status_for(str(error)), {"error": str(error)}
        except (ValueError, KeyError, TypeError, AttributeError):
            code, value = 422, {"error": "invalid_input"}
        except Exception:  # noqa: BLE001 - never expose database or storage diagnostics
            code, value = 503, {"error": "control_unavailable"}
        try:
            self._answer(code, value)
        except ConnectionError:
            self.close_connection = True  # The decision is already committed.

    do_GET = do_POST = do_PUT = _handle

    def _route(self, token, body):
        control, url = self.server.control, urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        path, key = url.path, self.headers.get("Idempotency-Key", "")
        if self.command == "PUT" and path == "/v1/worker/chunk":
            fence = _json(self.headers.get("X-Fence", "").encode())
            number = int(query["n"])
            return 200, control.chunk(token, fence, query["digest"], number, body)
        data = _json(body) if self.command == "POST" else None
        if path == "/v1/jobs":
            if self.command == "POST":
                return 202, control.submit(token, key, data)
            return 200, control.recent(token)
        if path.startswith("/v1/worker/") and self.command == "POST":
            return self._work(control, token, path.rpartition("/")[2], data)
        match = JOB.fullmatch(path)
        require(match, "not_found")
        job, part = match.groups()
        if self.command == "POST":
            require(part == "commands", "not_found")
            return 202, control.command(token, job, key, int(self.headers["If-Match"]), data)
        if part == "events":
            return 200, control.events(token, job, int(query.get("after", 0)))
        if part == "bundle":
            return 200, control.download(token, job, int(query["revision"]))
        require(part is None, "not_found")
        return 200, control.view(token, job)

    def _work(self, control, token, name, data):
        if name == "claim":
            return 200, {"lease": control.claim(token, data.get("engine"), data.get("catalog"))}
        fence = data.pop("fence")
        if name == "sync":
            return 200, control.sync(token, fence, **data)
        if name == "finish":
            return 200, control.finish(token, fence, data["report"])
        if name == "offer":
            return 200, control.offer(token, fence, data["kind"], data["digest"], data["size"])
        if name == "fetch":
            found = control.fetch(token, fence, data["digest"], data["n"])
            self.extra = {"X-Chunks": str(found["chunks"])}
            return 200, found["data"]
        require(name == "source-token", "not_found")
        require(self.server.issuer, "private_sources_disabled")
        return 200, self.server.issuer(**control.installation(token, fence))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, control, address=("127.0.0.1", 0), issuer=None):
        self.control, self.issuer = control, issuer
        super().__init__(address, Handler)


class Client(Transfers):
    """Outbound-only worker and automation client. Plain HTTP is limited to loopback."""

    def __init__(self, origin):
        url = urlsplit(origin)
        local = url.hostname in ("127.0.0.1", "localhost")
        require(url.scheme == "https" or (url.scheme == "http" and local), "https_origin_required")
        require(not url.path.strip("/") and not url.query, "https_origin_required")
        self.url, self.local = url, threading.local()

    def request(self, method, path, token, body=b"", headers=None):
        data = body if type(body) is bytes else json.dumps(body, allow_nan=False).encode()
        headers = {"Authorization": "Bearer " + token, **(headers or {})}
        reused = getattr(self.local, "link", None) is not None
        try:
            status, kind, chunks, raw = self._exchange(method, path, data, headers)
        except (http.client.HTTPException, OSError) as error:
            self.close()
            if not reused:
                raise ConnectionError("control plane unavailable") from error
            # The server closed an idle connection. Every operation is safe to repeat.
            return self.request(method, path, token, data, headers)
        # A busy service has decided nothing, so callers retry it like a lost connection.
        if status >= 500 or (status == 429 and _json(raw).get("error") == "busy"):
            raise ConnectionError("control plane unavailable")
        if status >= 400:
            raise Denied(str(_json(raw).get("error", "refused")))
        if kind == "application/octet-stream":
            return {"data": raw, "chunks": int(chunks or 1)}
        return _json(raw)

    def _exchange(self, method, path, data, headers):
        """One persistent connection per thread, so polling does not exhaust local ports."""
        link = getattr(self.local, "link", None)
        if link is None:
            secure = self.url.scheme == "https"
            kind = http.client.HTTPSConnection if secure else http.client.HTTPConnection
            link = self.local.link = kind(self.url.hostname, self.url.port, timeout=30)
        link.request(method, path, data, headers)
        response = link.getresponse()
        raw = response.read(LIMIT + CHUNK + 1)
        if len(raw) > LIMIT + CHUNK:
            self.close()
            raise Denied("response_limit")
        head = response.getheader
        return response.status, head("Content-Type"), head("X-Chunks"), raw

    def close(self):
        if link := getattr(self.local, "link", None):
            link.close()
        self.local.link = None

    def _work(self, name, token, **data):
        return self.request("POST", "/v1/worker/" + name, token, data)

    def submit(self, token, key, request):
        return self.request("POST", "/v1/jobs", token, request, {"Idempotency-Key": key})

    def view(self, token, job):
        return self.request("GET", "/v1/jobs/" + job, token)

    def events(self, token, job, after=0):
        return self.request("GET", f"/v1/jobs/{job}/events?after={after}", token)

    def command(self, token, job, key, revision, body):
        headers = {"Idempotency-Key": key, "If-Match": str(revision)}
        return self.request("POST", f"/v1/jobs/{job}/commands", token, body, headers)

    def download(self, token, job, revision):
        path = f"/v1/jobs/{job}/bundle?revision={revision}"
        return self.request("GET", path, token)["data"]

    def claim(self, token, engine=None, catalog=None):
        return self._work("claim", token, engine=engine, catalog=catalog)["lease"]

    def sync(self, token, fence, **batch):
        return self._work("sync", token, fence=fence, **{k: v for k, v in batch.items() if v})

    def finish(self, token, fence, report):
        return self._work("finish", token, fence=fence, report=report)

    def offer(self, token, fence, kind, digest, size):
        return self._work("offer", token, fence=fence, kind=kind, digest=digest, size=size)

    def chunk(self, token, fence, digest, number, data):
        path = "/v1/worker/chunk?" + urlencode({"digest": digest, "n": number})
        return self.request("PUT", path, token, data, {"X-Fence": json.dumps(fence)})

    def fetch(self, token, fence, digest, number):
        return self._work("fetch", token, fence=fence, digest=digest, n=number)

    def source_token(self, token, fence):
        return self._work("source-token", token, fence=fence)
