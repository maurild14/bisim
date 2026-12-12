"""Use both installed clients with a synthetic upstream, never a hosted account."""

import json
import secrets
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
from threading import Thread

from live_claude import _events
from live_dialogue import ModelServer

from bisim.repair_providers import NativeProvider


def _responses(answer, tool):
    item = (
        {"type": "function_call", "name": "shell", "arguments": "{}"}
        if tool
        else {
            "type": "message",
            "id": "msg_checkout",
            "role": "assistant",
            "content": [{"type": "output_text", "text": answer}],
        }
    )
    yield {"type": "response.output_item.done", "item": item}
    usage = {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}
    yield {
        "type": "response.completed",
        "response": {"id": "fixture", "status": "completed", "output": [item], "usage": usage},
    }


@contextmanager
def scripted(provider, path, content, *, status=200, tool=False, truncated=False, hold=None):
    """Replace only the external HTTPS connection. The CLI and relay are real."""
    key = secrets.token_hex(32)
    requests = []
    answer = json.dumps({"path": path, "content": content})

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            codex = provider == "codex"
            route = "/v1/responses" if codex else "/v1/messages"
            credential = self.headers.get("Authorization" if codex else "x-api-key")
            if self.path != route or credential != ("Bearer " if codex else "") + key:
                self.server.failed = True
                self.send_error(403)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(request)
            if hold:
                hold.wait(15)
                return
            if status != 200:
                self.send_response(status)
                self.send_header("Location", "/unexpected")
                self.end_headers()
                return
            if codex:
                stream = _responses(answer, tool)
            else:
                stream = _events(request["model"], "shell" if tool else None, {}, answer=answer)
            events = list(stream)
            if truncated:
                events.pop()
            data = "".join(
                f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (ConnectionResetError, BrokenPipeError):
                pass

    with ModelServer(("127.0.0.1", 0), Upstream) as server:

        class OfflineProvider(NativeProvider):
            def __init__(self):
                pass

            @staticmethod
            def _key(name):
                return key if name == provider else None

            @staticmethod
            def _connection(name):
                if name != provider:
                    raise AssertionError("Unexpected repair provider.")
                return HTTPConnection("127.0.0.1", server.server_port, timeout=20)

        native = OfflineProvider()
        native.requests = requests
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield native
        finally:
            if hold:
                hold.set()
            server.shutdown()
            thread.join()
        if server.failed:
            raise AssertionError("Unexpected upstream repair request.")
