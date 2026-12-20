import json
import os
from unittest.mock import patch

import test_repo
import test_repo_compare as compare

from bisim import repo_intake
from scripts.qualification_pack import generate


class QualificationTests(test_repo.Workspace):
    def test_migration_requires_matching_accepted_delivery(self):
        inputs = {
            "mode": "migrate",
            "language": "python",
            "source": "https://github.com/example/synthetic",
            "source_ref": "a" * 40,
        }

        def synthetic(url, dest, **kwargs):
            return repo_intake_local(str(self.source), dest) | {
                "origin": "github",
                "project": "example/synthetic",
                "revision": kwargs["ref"],
            }

        repo_intake_local = repo_intake.snapshot
        with patch.object(repo_intake, "snapshot", synthetic):
            key = self.cli(
                "open",
                "--mode",
                "migrate",
                "--source",
                inputs["source"],
                "--source-ref",
                inputs["source_ref"],
                "--language",
                "python",
                "--fetch",
            )["id"]
        doc = compare.scope()
        doc["tasks"] = [{"id": "app", "files": ["main.py"], "operations": ["read"]}]
        path = self.root / "pack.json"
        with patch("bisim.repo_driver.observe", compare.observe):
            compare.CompareTests.install(self, key, doc)
            approved = self.cli("status", key)
            authorization = {"workspace": key, "digest": approved["digest"], "delivery": "b" * 32}
            trial = {
                "open": inputs,
                "plan": doc,
                "profile": compare.pack(),
                "approval": authorization,
            }

            def qualify(code):
                path.write_text(
                    json.dumps({"schema": "qualification/v1", "trials": {"example": trial}})
                )
                return self.cli(
                    "qualify", "--case", "example", "--import", path, "--confirm", code=code
                )

            qualify(3)
            self.assertNotIn("task", self.cli("status", key))
            task = self.cli("run", key, "--confirm")["task"]
            proposal = {
                "schema": "proposal/v1",
                "base": task["base"],
                "changes": [
                    {"path": "main.py", "action": "create", "preimage": None, "content": "pass"}
                ],
            }
            with patch.dict(os.environ, BISIM_REPO_TASK=task["id"]):
                self.cli("task", "submit", stdin=json.dumps(proposal))
            run = self.cli("resume", key, "--confirm")
            self.cli("accept", run["id"], "--digest", run["digest"], "--confirm")
            out = self.root / "delivery"
            authorization["delivery"] = self.cli("export", run["id"], "--out", out)["id"]
            inputs["source_component"] = "other"
            qualify(3)
            del inputs["source_component"]
            result = qualify(0)
            self.assertNotEqual(result["id"], run["id"])
            self.assertEqual(result["verdict"], "pass")
            self.assertFalse(result["project_verified"])
            (out / "main.py").write_text("modified")
            qualify(3)

    def test_no_implied_authority_or_substitution(self):
        path = self.root / "pack.json"
        pack = generate()
        name = next(iter(pack["trials"]))
        path.write_text(json.dumps(pack))
        with patch("bisim.repo_intake.snapshot") as probe:
            self.cli("qualify", "--case", name, "--import", path, code=3)
            self.cli("qualify", "--case", "other", "--import", path, "--confirm", code=3)
            self.cli("qualify", "--case", name, "--confirm", code=2)
            self.assertFalse(probe.called)
