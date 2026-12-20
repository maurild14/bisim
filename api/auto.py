"""Authenticated private preview handler. No repository execution or provider access."""

import json
import os
from http.server import BaseHTTPRequestHandler

from bisim import auto_relay
from bisim.auto_relay import dispatch
from bisim.inventory import _json
from bisim.repo_store import Denied, require


def managed(body, auth, origin):
    """Managed mode keeps the same sign-in. The account names one tenant grant on the server."""
    from bisim.control_cli import control
    from bisim.control_viewer import browser

    require(origin and origin == os.environ["BISIM_ORIGIN"], "invalid_origin")
    token = auto_relay.account(auto_relay.sign_in(auth))["grant"]
    if not PLANE:
        PLANE.append(control())
    return browser(PLANE[0], token, body)


PLANE = []


class handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            import psycopg

            require(os.environ.get("BISIM_PRIVATE_PREVIEW") == "1", "preview_disabled")
            length = int(self.headers["Content-Length"])
            require(
                0 < length <= 3200000
                and self.headers.get_all("Content-Type") == ["application/json"]
            )
            body = _json(self.rfile.read(length))
            require(length <= 8192 or body["action"] == "complete")
            auth, origin = self.headers.get("Authorization", ""), self.headers.get("Origin", "")
            if os.environ.get("BISIM_MANAGED") == "1":
                result = managed(body, auth, origin)
            else:
                with psycopg.connect(
                    os.environ["DATABASE_URL"], autocommit=True, connect_timeout=4
                ) as db:
                    result = dispatch(db, body, auth, origin)
            code = (
                409
                if result.get("error") == "stale_revision"
                else 422
                if "error" in result
                else 200
            )
        except Denied as error:
            code, result = 403, {"error": str(error).replace("_", " ")}
        except Exception:  # noqa: BLE001 - never expose provider or database exceptions
            code, result = 503, {"error": "Check the private deployment and runner."}
        data = json.dumps(result, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        try:
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            # Reload can close a poll after the durable action was already committed.
            return
