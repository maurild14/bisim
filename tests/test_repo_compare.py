"""Composite rule behavior, lifecycle and immutable scope at the public boundary."""

import json
from unittest.mock import patch

from test_repo import Workspace as Base

from bisim import repo_driver


def pack():
    side = {"image": "sha256:" + "1" * 64, "invoke": ["python", "main.py"]}
    return {"schema": "runner-profile/v1", "release": "2" * 64, "source": side, "target": side}


def scope():
    cases = []
    for kind, v in (("control", 0), ("counterexample", 1), ("challenge", 2)):
        command = {"channel": "cli", "argv": [str(v)]}
        cases.append(
            {
                "id": kind,
                "kind": kind,
                "actor": "operator",
                "entity": "row",
                "steps": [{"id": "read", "source": command, "target": command}],
                "rules": [
                    {
                        "id": "output",
                        "step": "read",
                        "at": "response",
                        "path": "/stdout",
                        "expected": str(v),
                    },
                    {
                        "id": "status",
                        "step": "read",
                        "at": "response",
                        "path": "/exit",
                        "expected": 0,
                    },
                ],
            }
        )
    return {
        "schema": "scope/v1",
        "selected": ["read"],
        "operations": [{"schema": "operation/v3", "id": "read", "cases": cases}],
    }


def observe(profile, path, role, case, **kwargs):
    value = case["steps"][0]["source"]["argv"][0]
    return {
        "generation": repo_driver.uid(),
        "reset": repo_driver.uid(),
        "artifact": "1" * 64,
        "facts": {"read": {"response": {"stdout": value, "exit": 0}}},
        "gaps": [],
    }


class CompareTests(Base):
    def start(self, doc=None):
        key = self.opened()["id"]
        self.install(key, doc or scope())
        return key

    def install(self, key, doc):
        for op, value in (("profile", pack()), ("plan", doc)):
            path = self.root / op
            path.write_text(json.dumps(value))
            self.cli(op, key, "--import", path)
        self.cli("capture", key, "--confirm")
        plan = self.cli("plan", key)
        self.cli("approve", key, "--confirm", "--digest", plan["digest"])

    def test_strict_profile_denies_forgery(self):
        key = self.opened()["id"]
        path = self.root / "profile"
        for data in ['{"schema":1,"schema":2}', json.dumps(dict(pack(), shell=True))]:
            path.write_text(data)
            self.cli("profile", key, "--import", path, code=3)
        self.cli("doctor", key, code=2)

    def test_worker_interruption_fences_grant(self):
        with patch.object(repo_driver, "observe", observe):
            key = self.start()
        with patch.object(repo_driver, "observe", side_effect=KeyboardInterrupt):
            self.cli("run", key, "--confirm", code=5)
        state = self.cli("status", key)
        self.assertEqual(state["reason"], "worker_interrupted")
        self.assertEqual(state["state"], "needs-input")
        self.cli("resume", key, "--confirm", code=3)

    def test_controls_replay_and_stale(self):
        with patch.object(repo_driver, "observe", observe):
            key = self.start()
            clean = self.cli("run", key, "--confirm")
            self.assertEqual(clean["verdict"], "pass")
            self.assertFalse(clean["project_verified"])
            self.cli("ci", clean["id"], "--project", code=2)
            self.assertEqual(self.cli("show", clean["id"])["digest"], clean["digest"])
            replay = self.cli("replay", clean["id"], "--case", "control", "--confirm")
            self.assertNotEqual(replay["id"], clean["id"])
            self.cli("accept", replay["id"], "--digest", replay["digest"], "--confirm", code=3)
            changed = scope()
            changed["operations"][0]["cases"][0]["rules"][0]["expected"] = "changed"
            file = self.root / "scope"
            file.write_text(json.dumps(changed))
            self.cli("plan", key, "--import", file)
            self.cli("ci", clean["id"], code=2)

    def test_correct_response_wrong_commit_other_gap(self):
        def wrong(profile, path, role, case, **kwargs):
            data = observe(profile, path, role, case)
            data["facts"]["read"].update(
                before={"owner": [[0, 0]]}, commit={"owner": [[int(role != "T"), 0]]}
            )
            if role == "T":
                del data["facts"]["read"]["response"]["exit"]
            return data

        doc = scope()
        for case in doc["operations"][0]["cases"]:
            for at, v in (("before", 0), ("commit", 1)):
                case["rules"].append(
                    {"id": at, "step": "read", "at": at, "path": "/owner/0/0", "expected": v}
                )
        with patch.object(repo_driver, "observe", wrong):
            key = self.start(doc)
            failed = self.cli("run", key, "--confirm", code=1)
            self.assertFalse(failed["coverage"]["complete"])
            self.assertEqual(failed["first_difference"]["at"], "commit")
            self.cli("ci", failed["id"], code=1)
            self.cli("accept", failed["id"], "--digest", failed["digest"], "--confirm", code=3)
