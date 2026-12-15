"""The viewer can read one authorized project and cannot serve arbitrary files."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim.project import make_plan, resolve
from bisim.review import Review
from bisim.source import ConfigurationError
from bisim.viewer import Server


class ViewerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(self.base / "state"))
        env.start()
        self.addCleanup(env.stop)
        project = self.base / "demo"
        project.mkdir()
        self.server = Server(project)
        t = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        t.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(t.join)
        self.addCleanup(self.server.shutdown)
        self.reg = self.server.review.registry

    def request(self, operation, data=None, code=200, **overrides):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=12)
        try:
            headers = {
                "Origin": self.server.origin,
                "X-Bisim-Session": self.server.session,
                "Content-Type": "application/json",
                **overrides,
            }
            conn.request("POST", "/api/" + operation, json.dumps(data or {}), headers)
            res = conn.getresponse()
            payload = res.read()
            self.assertEqual(res.status, code, payload[:80] if code != 200 else operation)
            self.assertEqual(res.getheader("Cache-Control"), "no-store")
            self.assertIsNone(res.getheader("Access-Control-Allow-Origin"))
            self.assertIn("frame-ancestors 'none'", res.getheader("Content-Security-Policy"))
            self.assertNotIn(self.server.session.encode(), payload)
            self.assertNotIn(b"private-marker", payload)
            return json.loads(payload)
        finally:
            conn.close()

    @patch("bisim.viewer.choose_folder", return_value=None)
    def test_authenticate_every_read_and_change(self, chooser):
        for bad in (
            {"Origin": "https://example.invalid"},
            {"Host": "example.invalid"},
            {"X-Bisim-Session": ""},
        ):
            for op in (
                "history",
                "start",
                "folder",
                "discovery",
                "repairstart",
                "repairapply",
                "migrationpreview",
                "migrationapprove",
                "migrationrun",
                "migrationstatus",
                "migrationaccept",
                "migrationreject",
            ):
                self.request(op, code=403, **bad)
        self.request("history", {"private-marker": "x" * 9000}, 400)
        self.request("history", {"project": "private-marker"}, 422)
        self.request("approve", code=422)
        self.request("history", code=400, **{"Content-Type": "text/plain"})
        self.server.deadline = 0
        self.request("history", code=403)
        chooser.assert_not_called()
        self.assertEqual(self.reg.list_runs(), [])

    def test_discovery_grants_are_explicit_and_scoped(self):
        self.request("discovery", {"operation": "inspect", "source": "private-marker"}, 400)
        self.request("discovery", {"operation": "explore", "write_budget": 32}, 400)
        self.request(
            "discovery",
            {
                "operation": "freeze",
                "confirm": True,
                "rule": "one_release_per_loan",
                "id": "a" * 64,
            },
            422,
        )

    def test_discovery_handoff_requires_current_session_approval(self):
        explore = {
            "operation": "explore",
            "confirm": True,
            "write_budget": 18,
            "recording_id": None,
            "criticality": {"retry": 3},
        }
        result = self.request("discovery", explore)
        freeze = {
            "operation": "freeze",
            "confirm": True,
            "id": result["id"],
            "rule": "one_release_per_loan",
        }
        contract = self.request("discovery", freeze)
        handoff = {"operation": "handoff", "id": contract["id"]}
        payload = self.request("discovery", handoff)
        self.assertEqual(len(payload["examples"]), 8)
        self.assertNotIn("challenge", json.dumps(payload))
        self.request("discovery", dict(handoff, id=result["id"]), 422)
        self.request("discovery", dict(explore, write_budget=0))
        self.request("discovery", freeze, 422)
        self.request("discovery", handoff, 422)

    def test_no_directory_or_cross_project_access(self):
        other = Review(self.base / "second")
        row, _ = other.registry.register({"flows": ["retail"]})
        for op in ("cancel", "read", "export"):
            self.request(op, {"id": row["id"]}, 422)
        conn = http.client.HTTPConnection(*self.server.server_address)
        try:
            conn.request("GET", "/../project.json")
            self.assertEqual(conn.getresponse().status, 404)
        finally:
            conn.close()
        self.assertEqual(other.registry.get(row["id"])["state"], "queued")

    def test_install_preview_is_bound_to_scope_and_current_changes(self):
        data = {
            "client": "codex",
            "methods": ["skill"],
            "remove": False,
            "shared": False,
            "read_only": False,
        }
        preview = self.request("plan", data)
        target = self.server.review.root / preview["changes"][0]["target"]
        self.assertFalse(target.exists())
        data["proof"] = preview["proof"]
        self.request("apply", {**data, "client": "claude"}, 422)
        self.request("apply", {**data, "proof": "invalid"}, 422)
        self.assertFalse(target.exists())
        self.request("apply", data)
        self.assertTrue(target.is_file())
        self.request("apply", data, 422)

    def test_privacy_failure_blocks_render_and_export(self):
        reg = self.reg
        sources = resolve(
            Path.cwd(), {"folder": "examples/store", "reference": "4968138", "candidate": "1c9ef49"}
        )
        plan = make_plan(
            sources,
            "examples/store",
            "compare",
            ["retail"],
            [],
            {
                "image": "sha256:" + "1" * 64,
                "node": "v24.0.1",
                "chromium": "154.0.2.3",
                "reader": "sqlite",
                "network": "loopback",
                "privileged": False,
            },
        )
        row, _ = reg.register(plan)
        key = row["id"]
        reg.claim(key)
        reg.finish(key, {"reason": "private-marker", "verdict": "inconclusive"}, 2)
        for op in ("read", "export"):
            self.request(op, {"id": key}, 422)
        self.assertEqual(reg.history(key)[-1]["action"], "deny")
        reg.purge(key)
        self.assertIn("removed", self.request("read", {"id": key}, 422)["error"])

    def test_resolve_before_enqueue_with_no_docker_or_profile_write(self):
        review = Review(Path.cwd())
        data = {
            "reference": "4968138",
            "candidate": "1c9ef49",
            "flows": ["wholesale"],
            "missing": ["candidate"],
        }
        preview = review.dispatch("preview", data)
        self.assertIsNone(preview["candidate"]["reader"])
        self.assertEqual(preview["reference"]["reader"], "sqlite")
        with self.assertRaises(ConfigurationError):
            review.dispatch("pin", data)
        with self.assertRaises(ConfigurationError):
            review.dispatch("start", {**data, "request": "1" * 32})
        self.assertFalse((review.directory / "project.json").exists())
        self.assertFalse(review.registry.list_runs())
