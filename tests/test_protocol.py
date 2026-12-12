"""Exercise actual JSON-RPC framing with a private synthetic profile."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import __version__
from bisim.connections import Access, configure, revoke
from bisim.project import private_directory, save_profile
from bisim.protocol import Protocol, serve

MODERN = "2026-07-28"
META = {
    "io.modelcontextprotocol/protocolVersion": MODERN,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "synthetic", "version": "1"},
}


def message(method, params=None, task=1):
    doc = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if task is not None:
        doc["id"] = task
    return doc


def initialize(version):
    return message(
        "initialize",
        {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "synthetic", "version": "1"},
        },
    )


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.root = home / "repo"
        self.root.mkdir()
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(home / "state"))
        env.start()
        self.addCleanup(env.stop)
        save_profile(
            private_directory(self.root),
            {"reference": "1" * 40, "candidate": "2" * 40, "folder": "private-folder"},
        )
        configure(self.root, "codex", "mcp", confirm=True)
        self.pipe = Protocol(Access(self.root, "codex"))

    def test_handshake_clients_and_stateless_discovery(self):
        for version in ("2025-06-18", "2025-11-25", MODERN):
            pipe = Protocol(Access(self.root, "codex"))
            params = {}
            if version == MODERN:
                params["_meta"] = META
                discovery = pipe.reply(message("server/discover", params))["result"]
                self.assertIn(version, discovery["supportedVersions"])
            else:
                result = pipe.reply(initialize(version))["result"]
                self.assertEqual(result["protocolVersion"], version)
                self.assertIsNone(pipe.reply(message("notifications/initialized", task=None)))
            inventory = pipe.reply(message("tools/list", params))["result"]["tools"]
            self.assertEqual(len(inventory), 8)
            called = pipe.reply(message("tools/call", {**params, "name": "get_capabilities"}))
            content = json.loads(called["result"]["content"][0]["text"])
            self.assertEqual(content["engine"], __version__)
            self.assertNotIn("private-folder", str(called))

    def test_incompatible_or_uninitialized_requests_do_no_work(self):
        self.assertIn("error", self.pipe.reply(message("tools/list")))
        self.assertIn("error", self.pipe.reply(initialize("2099-01-01")))
        meta = {**META, "io.modelcontextprotocol/protocolVersion": "2099-01-01"}
        denied = self.pipe.reply(message("tools/call", {"_meta": meta, "name": "start_comparison"}))
        self.assertEqual(denied["error"]["code"], -32022)
        self.assertIn("result", self.pipe.reply(message("server/discover", {"_meta": META})))
        self.assertIn("error", self.pipe.reply(message("tools/list")))
        self.assertFalse((private_directory(self.root) / "runs.sqlite3").exists())

    def call(self, name, **arguments):
        return self.pipe.reply(
            message("tools/call", {"_meta": META, "name": name, "arguments": arguments})
        )

    def test_unauthorized_operations_bad_inputs_and_conflicting_revisions(self):
        for name, args in [
            ("approve", {}),
            ("list_runs", {"path": "private-marker"}),
            (
                "start_comparison",
                {"flows": ["wholesale"], "request_id": "k", "candidate": "3" * 40},
            ),
            ("start_comparison", {"flows": ["wholesale", "wholesale"], "request_id": "k"}),
            ("start_comparison", {"flows": ["wholesale"]}),
            ("get_status", {"run_id": "invalid"}),
            ("get_status", {"run_id": "0" * 32, "after": True}),
        ]:
            with self.subTest(name=name), patch("bisim.bridge.Sandbox") as sandbox:
                response = self.call(name, **args)
                self.assertNotIn("private-marker", str(response))
                self.assertTrue("error" in response or response["result"]["isError"])
                sandbox.assert_not_called()

    def test_read_only_and_in_flight_revocation(self):
        configure(self.root, "codex", "mcp", confirm=True, read_only=True)
        self.pipe = Protocol(Access(self.root, "codex"))
        response = self.call("start_comparison", request_id="a", flows=["wholesale"])
        self.assertTrue(response["result"]["isError"])
        self.assertIn("wholesale", str(self.call("list_flows")))
        revoke(self.root, "codex", confirm=True)
        for response in (
            self.call("list_flows"),
            self.pipe.reply(message("tools/list", {"_meta": META})),
        ):
            self.assertNotIn("wholesale", str(response))
            self.assertIn("error", response)

    def test_partial_modern_metadata_never_falls_back_to_legacy(self):
        self.pipe.reply(initialize("2025-11-25"))
        self.pipe.reply(message("notifications/initialized", task=None))
        partial = {"io.modelcontextprotocol/clientCapabilities": {}}
        result = self.pipe.reply(message("tools/list", {"_meta": partial}))
        self.assertEqual(result["error"]["code"], -32602)

    def test_invalid_and_oversized_frames_cannot_contaminate_stdout(self):
        bad = [b"x" * 70000, b"private-marker", b"[]", b'{"id":1,"id":2}', b'{"id":NaN}']
        good = json.dumps(message("tools/list", {"_meta": META})).encode()
        source = io.BytesIO(b"\n".join([*bad, good, b""]))
        sink = io.BytesIO()
        serve(self.pipe, source, sink)
        frames = sink.getvalue().splitlines()
        self.assertEqual(len(frames), len(bad) + 1)
        self.assertNotIn(b"private-marker", sink.getvalue())
        self.assertTrue(all("error" in json.loads(line) for line in frames[:-1]))
        self.assertLess(len(frames[-1]), 16384)
        self.assertEqual(len(json.loads(frames[-1])["result"]["tools"]), 8)
