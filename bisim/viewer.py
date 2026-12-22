"""A single-project HTTP UI. Static shell, authenticated JSON, no file serving."""

import json
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .registry import RegistryError
from .review import RUN_ID, Review
from .source import ConfigurationError, project_root

ASSETS = {
    "index.html": "text/html; charset=utf-8",
    "viewer.js": "text/javascript",
    "styles.css": "text/css",
}
WEB = Path(__file__).with_name("web")
SESSION_SECONDS = 8 * 3600
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; img-src data:; font-src data:; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'; object-src 'none'"
)


class Server(ThreadingHTTPServer):
    def __init__(self, root: Path | None, *, providers=(), record=None, repository=None):
        if sum(x is not None for x in (root, record, repository)) != 1:
            raise ConfigurationError("Open one project or one record.")
        self.accounts = None
        if hasattr(repository, "automatic"):
            from .local_accounts import Accounts

            self.accounts = Accounts()
        self.repository = repository
        self.review = Review(root, providers=providers) if root is not None else None
        self.record = record
        self.rehearsal_lock = threading.Lock()
        self.discovery_session = None
        self.folder_lock = threading.Lock()
        self.children = []
        self.session = secrets.token_urlsafe(32)
        self.deadline = time.monotonic() + SESSION_SECONDS
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"

    def folder(self):
        if not self.folder_lock.acquire(blocking=False):
            raise ConfigurationError("A folder chooser is already open.")
        try:
            root = choose_folder()
            if root is None or root == self.review.root:
                return {"opened": False}
            # A new origin, capability and registry keep the old tab pinned.
            child = Server(root, providers=self.review.repairs.providers)
            if not webbrowser.open(child.link() + "project"):
                child.server_close()
                raise ConfigurationError("No local browser available.")
            self.children.append(child)
            threading.Thread(target=child.serve_forever, daemon=True).start()
            return {"opened": True}
        finally:
            self.folder_lock.release()

    def server_close(self):
        if self.review:
            self.review.repairs.closed.set()
            self.review.applications.close()
        for child in self.children:
            child.shutdown()
            child.server_close()
        self.children.clear()
        if self.accounts:
            self.accounts.close()
        super().server_close()

    def link(self, run_id=None, flow=None):
        if run_id and not re.fullmatch(RUN_ID, run_id):
            raise ConfigurationError("Expected a run ID.")
        if flow and (not run_id or flow not in ("wholesale", "retail")):
            raise ConfigurationError("Choose a run and a checkout flow.")
        target = f"run/{run_id}" if run_id else ""
        if flow:
            target += "/" + flow
        return f"{self.origin}/#session={self.session}&open={target}"

    def handle_error(self, *args):
        # A dropped client must not write request data to the terminal.
        pass


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def reply(self, code, payload, kind="application/json"):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "microphone=(), camera=(), geolocation=()")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        name = "index.html" if self.path == "/" else self.path[1:]
        if self.path not in (
            "/",
            "/index.html",
            "/viewer.js",
            "/styles.css",
        ) or self.headers.get_all("Host") != [self.server.host]:
            return self.reply(404, {})
        try:
            asset = (WEB / name).read_bytes()
        except OSError:
            return self.reply(503, {"error": "Build the viewer first."})
        self.reply(200, asset, ASSETS[name])

    def reject(self, code, message):
        self.reply(code, {"error": message})
        # Windows can reset a connection with a request body still in flight,
        # hiding the denial from the viewer. Discard small bodies without parsing.
        length = self.headers.get("Content-Length", "")
        if re.fullmatch(r"[0-9]{1,5}", length) and int(length) <= 16384:
            self.connection.settimeout(0.25)
            try:
                self.rfile.read(int(length))
            except OSError:
                pass

    def do_POST(self):
        headers = self.headers
        token = headers.get("X-Bisim-Session", "")
        if (
            headers.get_all("Host") != [self.server.host]
            or headers.get_all("Origin") != [self.server.origin]
            or headers.get_all("X-Bisim-Session") != [token]
            or not token.isascii()
            or not secrets.compare_digest(token, self.server.session)
            or time.monotonic() >= self.server.deadline
        ):
            command = "bisim repo view" if self.server.repository else "bisim view"
            return self.reject(403, f"Session unavailable. Reopen with {command}.")
        length = headers.get("Content-Length", "")
        repository = self.server.repository
        maximum = 2**20 if repository and self.path == "/api/repo" else 8192
        if (
            not re.fullmatch(r"/api/[a-z]+", self.path)
            or headers.get_all("Content-Type") != ["application/json"]
            or headers.get_all("Content-Length") != [length]
            or "Transfer-Encoding" in headers
            or not re.fullmatch("[0-9]{1,7}", length)
            or int(length) > maximum
        ):
            return self.reject(400, "Invalid request.")
        try:
            body = self.rfile.read(int(length))
            if repository is not None:
                if self.path in ("/api/auto", "/api/connection") and self.server.accounts:
                    from .auto_agents import AgentError
                    from .inventory import _json
                    from .repo_store import Denied

                    try:
                        accounts = self.server.accounts
                        data = _json(body)
                        if self.path == "/api/connection":
                            return self.reply(200, accounts.change(data))
                        return self.reply(200, accounts.request(repository, data))
                    except (Denied, AgentError) as exc:
                        return self.reply(
                            409 if str(exc) == "stale_revision" else 422,
                            {"error": str(exc).replace("_", " ")},
                        )
                    except (KeyError, AttributeError):
                        return self.reply(400, {"error": "Invalid request."})
                if self.path != "/api/repo":
                    return self.reply(403, {"error": "Repository session only."})
                from .inventory import _json

                return self.reply(200, repository.request(_json(body)))
            if self.path in ("/api/discovery", "/api/data", "/api/application", "/api/transfer"):
                from .inventory import _json

                payload = _json(body)
            else:
                payload = json.loads(body)
            if self.server.record is not None:
                if self.path != "/api/record" or payload != {}:
                    return self.reply(403, {"error": "Read-only session."})
                result = self.server.record
            elif self.path in ("/api/rehearsal", "/api/data"):
                if not self.server.rehearsal_lock.acquire(blocking=False):
                    return self.reply(409, {"error": "A rehearsal is already running."})
                try:
                    if self.path == "/api/data":
                        from .data_demo import viewer_action

                        result = viewer_action(payload)
                    else:
                        from .rehearsal import viewer_action

                        result = viewer_action(self.server.review.root, payload)
                finally:
                    self.server.rehearsal_lock.release()
            elif self.path == "/api/discovery":
                if not self.server.rehearsal_lock.acquire(blocking=False):
                    return self.reply(409, {"error": "Another local rehearsal is running."})
                try:
                    from .discovery import ViewerSession

                    if self.server.discovery_session is None:
                        self.server.discovery_session = ViewerSession(self.server.review.root)
                    result = self.server.discovery_session.dispatch(payload)
                finally:
                    self.server.rehearsal_lock.release()
            elif self.path == "/api/folder" and payload == {}:
                result = self.server.folder()
            else:
                result = self.server.review.dispatch(self.path[5:], payload)
        except (ConfigurationError, RegistryError) as exc:
            return self.reply(422, {"error": str(exc)})
        except (ValueError, RecursionError, TypeError):
            return self.reply(400, {"error": "Invalid input."})
        except Exception:  # noqa: BLE001 - no tracebacks or inputs on this boundary
            return self.reply(500, {"error": "Check the local verifier and retry."})
        self.reply(200, result)


def choose_folder(*, repository=False):
    try:
        import tkinter
        from tkinter.filedialog import askdirectory

        window = tkinter.Tk()
        try:
            window.withdraw()
            selected = askdirectory(
                parent=window,
                title="Choose a local folder" if repository else "Choose a trusted Git project",
                mustexist=True,
            )
        finally:
            window.destroy()
    except Exception:  # noqa: BLE001 - desktop and Tcl failures must not expose paths
        raise ConfigurationError(
            "Folder chooser unavailable. Use bisim --project PATH view."
        ) from None
    if not selected:
        return None
    return Path(selected) if repository else project_root(Path(selected))


def serve_record(record):
    """One capability, one immutable projection. No project or registry access."""
    if not all((WEB / name).is_file() for name in ASSETS):
        raise ConfigurationError("Build and install the viewer first.")
    with Server(None, record=record) as server:
        _open(server, server.link() + "record")


def _open(server, link):
    if not webbrowser.open(link):
        raise ConfigurationError("No local browser available.")
    print("Bisim is open in your browser. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def serve(root: Path, run_id=None, flow=None, *, providers=()):
    if not all((WEB / name).is_file() for name in ASSETS):
        raise ConfigurationError(
            "Build the viewer with npm ci --prefix viewer and npm run build --prefix viewer before installing Bisim."
        )
    try:
        root = project_root(root)
    except ConfigurationError:
        if run_id:
            raise
        root = choose_folder()
        if root is None:
            return 0
    with Server(root, providers=providers) as server:
        _open(server, server.link(run_id, flow))
    return 0
