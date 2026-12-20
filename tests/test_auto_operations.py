"""Exercise automatic non-library comparison without a manual grant or an author."""

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import auto_operations, repo_intake
from bisim.auto_jobs import Jobs, code
from bisim.repo_store import uid
from scripts.workbench import image_id

C = """
#include <stdlib.h>
#include <stdio.h>
int main(int argc, char **argv) {
    int units=atoi(argv[1]);
    printf("%d\\n", units >= 12 ? 90 : 100);
    return 0;
}
"""
CS = "int units=int.Parse(args[0]); System.Console.WriteLine(units >= 12 ? 90 : 100);"
BUILD = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>'


class Flow:
    def __init__(self, root, fault, fixture=None):
        self.root = root
        inputs = {}
        for side, files in (
            fixture
            or {
                "source": {"main.c": C},
                "target": {
                    "Program.cs": CS.replace(">=", ">") if fault else CS,
                    "App.csproj": BUILD,
                },
            }
        ).items():
            folder = root / (side + "-original")
            folder.mkdir(parents=True)
            for file, body in files.items():
                (folder / file).write_text(body, encoding="utf8")
            inputs[side] = repo_intake.snapshot(folder, root / side)
        self.job = {
            "id": uid(),
            "language": "csharp",
            "paths": {s: s for s in inputs},
            "inputs": inputs,
            "candidate": {"digest": inputs["target"]["digest"]},
            "attempts": [],
            "state": "running",
        }

    def cancelled(self):
        return False

    def observed(self, reading):
        self.job.setdefault("seen", []).append(reading)

    def conflicted(self):
        return False

    def save(self, message, step=None, state=None):
        if state:
            self.job["state"] = state

    def block(self, reason):
        self.job["state"] = "blocked"
        self.job["reason"] = reason


class OperationTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("BISIM_AUTO_HTTP_E2E") == "1", "requires Docker Python image")
    def test_real_pagination_and_json_faults(self):
        app = """
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        data = [{"id":1,"key":None}, {"number":9007199254740993}, {"items":[1]}]
        index = 1 if "page=2" in self.path else 2 if "page=0" in self.path else 0
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data[index]).encode())
HTTPServer(("127.0.0.1", 8131), Handler).serve_forever()
"""
        ignored = app.replace("data[index]", "data[0]")
        bad = (
            app.replace('{"id":1,"key":None}', '{"id":1}')
            .replace("9007199254740993", "9007199254740992")
            .replace("[1]", "1")
        )
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        image = image_id("python:3.12-slim")
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                BISIM_REPO_DRIVER=str(driver),
                BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
                BISIM_OBSERVER_IMAGE=image,
                BISIM_SOURCE_IMAGE=image,
                BISIM_TARGET_IMAGE=image,
            ),
        ):
            for source, target, state in (
                (ignored, ignored, "blocked"),
                (app, app, "matched"),
                (app, bad, "difference"),
            ):
                with self.subTest(state=state):
                    flow = Flow(
                        Path(folder).resolve() / state,
                        False,
                        {"source": {"server.py": source}, "target": {"server.py": target}},
                    )
                    flow.job["language"] = "python"
                    auto_operations.compare(flow)
                    self.assertEqual(flow.job["state"], state, flow.job.get("gaps"))
                    if state == "blocked":
                        self.assertIn("no_observable_input_effect", flow.job["gaps"])
                    if state == "difference":
                        self.assertEqual(flow.job["counts"]["differences"], 3)

    def test_browser_and_http(self):
        page = '<main><output data-testid="total">0</output><button>Add</button></main>'
        server = 'from http.server import HTTPServer\ndef do_GET(): pass\nHTTPServer(("localhost", int(sys.argv[1])), Handler)'

        def observe(profile, path, role, case, **options):
            request = case["steps"][0]["source"]
            if request["channel"] == "browser":
                value = len(request["body"]) - 1
                if fault and role == "T":
                    value *= 2
                body = [str(value)]
            else:
                body = {"page": "same" if fault else request["path"]}
            return {
                "generation": uid(),
                "reset": uid(),
                "artifact": "0" * 64,
                "gaps": [],
                "facts": {"step1": {"response": {"status": 200, "body": body, "has_body": True}}},
            }

        image = "sha256:" + "0" * 64
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                BISIM_SOURCE_IMAGE=image,
                BISIM_TARGET_IMAGE=image,
                BISIM_REPO_RELEASE="a" * 64,
            ),
            patch("bisim.repo_driver.observe", observe),
        ):
            for fixture, bad in [
                ({"index.html": page}, "difference"),
                ({"server.py": server}, "blocked"),
            ]:
                for fault in (True, False):
                    with self.subTest(fault=fault, bad=bad):
                        flow = Flow(
                            Path(folder).resolve() / bad / str(fault),
                            fault,
                            {"source": fixture, "target": fixture},
                        )
                        auto_operations.compare(flow)
                        self.assertEqual(
                            flow.job["state"], bad if fault else "matched", flow.job["gaps"]
                        )
                        if bad == "blocked" and fault:
                            self.assertIn("no_observable_input_effect", flow.job["gaps"])

    def controls(self, root):
        for fault in (True, False):
            with self.subTest(fault=fault):
                flow = Flow(root / str(fault), fault)
                auto_operations.compare(flow)
                job = flow.job
                self.assertEqual(job["state"], "difference" if fault else "matched", job["gaps"])
                self.assertEqual(job["counts"]["inputs"], 3)
                self.assertEqual(job["counts"]["assertions"], 9)
                self.assertEqual(len(job["seen"]), 15)
                if fault:
                    self.assertEqual(job["findings"][0]["args"], ["12"])
                    self.assertEqual(job["findings"][0]["expected"], "90\n")
                    self.assertEqual(job["findings"][0]["observed"], "100\n")
                else:
                    self.assertFalse(job["receipt"]["revoked"])

    def test_inferred_boundary(self):
        def observe(profile, path, role, case, **options):
            value = int(case["steps"][0]["source"]["argv"][0])
            strict = role == "T" and "True" in path.parts
            discounted = value > 12 if strict else value >= 12
            return {
                "generation": uid(),
                "reset": uid(),
                "artifact": "0" * 64,
                "gaps": [],
                "facts": {
                    "step1": {
                        "response": {
                            "exit": 0,
                            "stdout": "90\n" if discounted else "100\n",
                            "stderr": "",
                        }
                    }
                },
            }

        image = "sha256:" + "0" * 64
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                BISIM_SOURCE_IMAGE=image,
                BISIM_TARGET_IMAGE=image,
                BISIM_REPO_RELEASE="a" * 64,
            ),
            patch("bisim.repo_driver.observe", observe),
        ):
            self.controls(Path(folder).resolve())
            root = Path(folder).resolve()
            with patch.dict(
                os.environ,
                BISIM_STATE_HOME=str(root / "private"),
                BISIM_REPO_ISOLATION="runsc",
                BISIM_AUTONOMOUS="1",
                BISIM_REPO_WORKERS="2",
            ):
                jobs = Jobs()
                result = jobs.request(
                    {
                        "action": "start",
                        "mode": "compare",
                        "local": True,
                        "key": uid(),
                        "source": str(root / "False" / "source"),
                        "target": str(root / "False" / "target"),
                    },
                    local=True,
                    background=False,
                )
                self.assertEqual(result["state"], "matched", result.get("reason"))
                self.assertEqual(result["observations"], 15)
                self.assertEqual(code(result), 0)
                self.assertEqual(code(result, project=True), 2)
                self.assertFalse(result["project_verified"])
                self.assertEqual(jobs.status(result["id"])["receipt"], result["receipt"])

    @unittest.skipUnless(os.getenv("BISIM_BOUNDARY_E2E"), "requires pinned Docker toolchains")
    def test_real_c_and_csharp(self):
        driver = Path(__file__).resolve().parents[1] / "scripts/repository_driver.py"
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                BISIM_REPO_DRIVER=str(driver),
                BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
                BISIM_OBSERVER_IMAGE=image_id("python:3.12-slim"),
                BISIM_SOURCE_IMAGE=image_id("gcc:14"),
                BISIM_TARGET_IMAGE=image_id("mcr.microsoft.com/dotnet/sdk:10.0-alpine"),
            ),
        ):
            self.controls(Path(folder).resolve())
