"""Exercise the broker through an independent, temporary protocol implementation.

The protocol simulator only echoes input bytes. No candidate commands are executed.
"""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import repo_driver
from bisim.repo_store import Denied

_SIMULATOR = r"""
import json, sys, time
def mark(action):
    with open(log,"a",encoding="ascii") as f:
        print(action,file=f)
if len(sys.argv)>1:
    assert sys.argv[1]=="--reclaim"
    mark("reclaim")
    sys.exit(1 if fault=="reclaim" else 0)
previous=None
for line in sys.stdin.buffer:
    response=json.loads(line)
    action=response["action"]
    mark(action)
    inputs=response.pop("input")
    caps={"protocols":["driver/v1"],"channels":["cli"],"effects":[],
          "reset":"fresh","isolation":"runsc"}
    response.update(status="ok",observed_refs={},capabilities=caps,gaps=[],receipt="5"*64)
    if action=="invoke":
        response["observed_refs"]={"exit":0,"stdout":inputs.get("stdin","")}
    if action=="describe":
        if fault=="unsupported": caps["channels"]=["file"]
        if fault=="substring": caps["channels"]="cli"
        if fault=="malformed": response["job"]="untrusted"
    if action=="provision":
        if fault=="replay": response=previous
        if fault=="cancel": time.sleep(10)
    if action=="dispose" and fault in ("reclaim","dispose"):
        response["status"]="gap"
        response["gaps"]=["synthetic-private-marker"]
    if action==fault:
        response["status"]="gap"
        response["gaps"]=["synthetic-private-marker"]
    print(json.dumps(response),flush=True)
    previous=response
"""


class ExternalDriverTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.path = self.root / "tree"
        self.path.mkdir()
        (self.path / "main").write_text("never execute")
        self.log = self.root / "events"
        self.script = self.root / "independent.py"
        env = patch.dict(
            os.environ, BISIM_REPO_DRIVER=str(self.script), BISIM_REPO_ISOLATION="runsc"
        )
        env.start()
        self.addCleanup(env.stop)

    def observe(self, fault="", cancel=lambda: False, rules=None):
        self.log.write_text("")
        self.script.write_text(
            "log=" + ascii(str(self.log)) + "\nfault=" + repr(fault) + "\n" + _SIMULATOR
        )
        release = hashlib.sha256(self.script.read_bytes()).hexdigest()
        env = {"locks": {}, "readers": []}
        profile = {"source": env, "target": env, "release": release}
        case = {
            "id": "case",
            "rules": rules or [],
            "steps": [{"id": "check", "source": {"channel": "cli", "stdin": "δ"}, "capture": {}}],
        }
        with patch.dict(os.environ, BISIM_REPO_RELEASE=release):
            return repo_driver.observe(profile, self.path, "R1", case, cancel=cancel)

    def actions(self):
        return self.log.read_text().splitlines()

    def test_independent_driver_fresh_generations(self):
        first = self.observe()
        self.assertEqual(first["facts"]["check"]["response"], {"stdout": "δ", "exit": 0})
        second = self.observe()
        self.assertNotEqual(first["generation"], second["generation"])
        self.assertNotEqual(first["reset"], second["reset"])
        self.assertEqual(self.actions()[-2:], ["stop", "dispose"])

    def test_absent_initial_observation_stops_before_invoke(self):
        rules = [{"at": "before", "step": "check", "path": "/items", "expected": [[1]]}]
        result = self.observe(rules=rules)
        self.assertTrue(result["gaps"])
        self.assertNotIn("invoke", self.actions())
        self.assertEqual(self.actions()[-2:], ["stop", "dispose"])

    def test_malformed_replayed_and_unsupported_replies(self):
        for fault in ("malformed", "replay", "substring", "unsupported", "build"):
            with self.subTest(fault=fault):
                with self.assertRaises(Denied) as exc:
                    self.observe(fault)
                self.assertNotIn("synthetic-private-marker", str(exc.exception))
                self.assertEqual(self.actions()[-2:], ["stop", "dispose"])

    def test_late_loss_and_cleanup_denial(self):
        for fault in ("invoke", "await_completion", "observe_after", "collect"):
            with self.subTest(fault=fault):
                result = self.observe(fault)
                self.assertTrue(result["gaps"])
                self.assertNotIn("synthetic-private-marker", json.dumps(result))
                self.assertEqual(self.actions()[-2:], ["stop", "dispose"])
        for fault in ("stop", "dispose", "reclaim"):
            with self.subTest(fault=fault):
                with self.assertRaises(Denied):
                    self.observe(fault)
                self.assertIn("stop", self.actions())
                self.assertIn("dispose", self.actions())
                if fault != "stop":
                    self.assertIn("reclaim", self.actions())

    def test_cancelled_worker_reclaimed(self):
        with self.assertRaisesRegex(Denied, "cancelled"):
            self.observe("cancel", lambda: "provision" in self.actions())
        self.assertEqual(self.actions(), ["describe", "provision", "reclaim"])
