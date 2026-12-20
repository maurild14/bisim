"""X1. Offline component labels and safety controls for metadata inspection."""

import json
import os
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from bisim.inventory import FILE_BYTES, inspect

# Each entry supplies repository files and the owner's list of required components.
# Labels count multiplicity. Deliberately unsupported services remain in the denominator.
CORPUS = [
    ({"package.json": '{"scripts":{"start":"node server.js"}}'}, ["javascript"]),
    ({"pyproject.toml": '[project]\nname="demo"\nversion="1.0"'}, ["python"]),
    ({"pom.xml": "<project><artifactId>demo</artifactId></project>"}, ["jvm"]),
    ({"a.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web" />'}, ["dotnet"]),
    ({"composer.json": '{"require":{"laravel/framework":"*"}}'}, ["php"]),
    ({"go.mod": "module example.invalid/demo\ngo 1.24"}, ["go"]),
    ({"Gemfile": 'gem "rails"'}, ["ruby"]),
    ({"Cargo.toml": '[package]\nname="demo"\nversion="1.0.0"'}, ["rust"]),
    (
        {"ui/package.json": '{"name":"ui"}', "svc/requirements.txt": "flask"},
        ["javascript", "python"],
    ),
    ({"worker/requirements.txt": "celery", "api/go.mod": "module api"}, ["python", "go"]),
    ({"a/build.gradle": "apply plugin: 'java'", "b/Gemfile": "gem 'pg'"}, ["jvm", "ruby"]),
    ({"a/a.fsproj": "<Project/>", "b/b.csproj": "<Project/>"}, ["dotnet", "dotnet"]),
    (
        {"lib/composer.json": '{"name":"lib"}', "cli/Cargo.toml": '[package]\nname="cli"'},
        ["php", "rust"],
    ),
    ({"job/go.mod": "module demo", "tools/job/Makefile": "run:\n\tunknown"}, ["go", "custom"]),
    ({"Gemfile": "gem 'sidekiq'", "api/setup.py": "setup(name='api')"}, ["ruby", "python"]),
    (
        {"Cargo.toml": '[package]\nname="client"', "api/build.gradle.kts": "plugins { java }"},
        ["rust", "jvm"],
    ),
    ({"package.json": '{"main":"x"}', "vendor/go.mod": "module demo"}, ["javascript"]),
    ({"requirements.txt": "django", "docs/package.json": "{}"}, ["python"]),
    ({"pom.xml": "<project/>", "build/go.mod": "module x"}, ["jvm"]),
    ({"x.csproj": "<Project/>", "obj/y.csproj": "<Project/>"}, ["dotnet"]),
    ({"composer.json": '{"name":"demo"}', "docs/Gemfile": "# gem 'rails'"}, ["php"]),
    ({"go.mod": "module x", "pkg/CMakeLists.txt": "project(demo)"}, ["go", "native"]),
    ({"Gemfile": "gem 'rails'", "sample/pyproject.toml": "[tool.ruff]"}, ["ruby"]),
    ({"Cargo.toml": '[package]\nname="sample"', "demo/package.json": "{"}, ["rust"]),
]


class InventoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def write(self, files):
        for name, body in files.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(body, encoding="utf-8")

    def test_x1_frozen_synthetic_labels(self):
        hits = predictions = expected = 0
        self.assertEqual(len(CORPUS), 24)
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
            patch("socket.getaddrinfo", side_effect=AssertionError),
        ):
            for index, (files, labels) in enumerate(CORPUS):
                with self.subTest(repo=index):
                    self.write({f"{index}/{name}": body for name, body in files.items()})
                    result = inspect(self.root / str(index))
                    self.assertEqual(result["execution"], "blocked")
                    detected = Counter(
                        item["ecosystem"]
                        for item in result["components"]
                        if item["status"] == "detected"
                    )
                    hits += sum((Counter(labels) & detected).values())
                    predictions += sum(detected.values())
                    expected += len(labels)
        self.assertEqual((hits, predictions, expected), (31, 31, 33))
        self.assertGreaterEqual(hits / expected, 0.90)
        self.assertGreaterEqual(hits / predictions, 0.95)

    def test_x1_pinned_repositories_match_the_labeled_snapshots(self):
        for index, (files, _) in enumerate(CORPUS):
            with self.subTest(repo=index):
                self.write({f"{index}/{name}": body for name, body in files.items()})
                root = self.root / str(index)
                self.git("init", "-q", root=root)
                self.git("add", ".", root=root)
                self.git("commit", "-qm", "Synthetic", root=root)
                pin = self.git("rev-parse", "HEAD", root=root)
                # Poison the checkout config after constructing the fixture.
                self.write({f"{index}/.git/config": "invalid configuration\n"})
                snapshot = inspect(root)
                pinned = inspect(root, pin)
                for key in (
                    "components",
                    "edges",
                    "warnings",
                    "questions",
                    "lifecycle",
                    "execution",
                ):
                    self.assertEqual(pinned[key], snapshot[key])

    def test_graph_and_private_names(self):
        self.write(
            {
                "private-a/package.json": json.dumps(
                    {
                        "name": "private-demo",
                        "version": "1.4.2",
                        "engines": {"node": ">=24"},
                        "scripts": {
                            "start": "private-start",
                            "test": "private-test",
                            "postinstall": "private-hook",
                        },
                        "dependencies": {"private-lib": "workspace:*", "pg": "*", "bullmq": "*"},
                    }
                ),
                "private-b/package.json": '{"name":"private-lib","version":"1.1+private-build"}',
                "node_modules/package.json": '{"name":"private-plugin"}',
                "generated/package.json": '{"name":"private-build"}',
            }
        )
        report = inspect(self.root)
        self.assertEqual(report, inspect(self.root))
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual(report["edges"], [{"from": "c1", "to": "c2", "evidence": "package.json"}])
        first, second = report["components"]
        self.assertEqual(first["versions"], ["1.4.2"])
        self.assertEqual(first["runtime_versions"], [">=24"])
        self.assertEqual(first["stores"], ["postgres"])
        self.assertEqual(first["workers"], ["bullmq"])
        self.assertEqual(first["tests"], ["test"])
        self.assertFalse(second["versions"])
        scoped = inspect(self.root, component="private-a")
        self.assertEqual(scoped["components"], [first])
        self.assertNotIn("entrypoint", scoped["questions"])
        self.assertNotEqual(report["fingerprint"], scoped["fingerprint"])
        for scope in ("..", "../outside", "absent", "node_modules"):
            with self.assertRaises(ValueError):
                inspect(self.root, component=scope)

    def test_ambiguous_invalid_and_unsupported_inputs(self):
        self.write(
            {
                "package.json": '{"name":"a"}',
                "go.mod": "module b",
                "m/Makefile": "run:\n\tnever-run",
                "n/package.json": '{"name":"a","name":"b"}',
                "o/setup.py": "raise SystemExit()",
                "p/requirements.txt": "-r ../outside.txt",
            }
        )
        report = inspect(self.root)
        self.assertEqual(
            [c["status"] for c in report["components"]], ["conflict"] + ["unknown"] * 4
        )
        self.assertEqual(report["questions"], ["entrypoint", "dependencies", "reset", "readers"])

    def test_scan_limits_never_return_partial_inventories(self):
        self.write({"package.json": "x" * (FILE_BYTES + 1)})
        with self.assertRaises(ValueError):
            inspect(self.root)
        self.write({"package.json": "{}", "a/b/c/d/e/f/g/h/i/go.mod": "module x"})
        with self.assertRaises(ValueError):
            inspect(self.root)

    def test_remote_paths_fail_before_lookup(self):
        with patch("os.lstat", side_effect=AssertionError):
            for path in (
                "//example.invalid/share",
                r"\\example.invalid\share",
                "endpoint://example.invalid/file",
            ):
                with self.assertRaises(ValueError):
                    inspect(path)

    def test_links_are_never_manifests(self):
        self.write({"data": '{"name":"x"}'})
        try:
            os.link(self.root / "data", self.root / "package.json")
            self.assertEqual(inspect(self.root)["components"], [])
            (self.root / "Gemfile").symlink_to(self.root / "data")
            (self.root / "loop").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("Creating links requires OS permission")
        self.assertEqual(inspect(self.root)["components"], [])

    def git(self, *args, root=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return (
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    *args,
                ],
                env=env,
                cwd=root or self.root,
                check=True,
                capture_output=True,
                timeout=10,
            )
            .stdout.decode()
            .strip()
        )

    def test_initialized_submodule_is_not_a_component_in_either_mode(self):
        self.git("init", "-q")
        self.write({"go.mod": "module host"})
        self.git("add", "go.mod")
        self.git("commit", "-qm", "Host")
        commit = self.git("rev-parse", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{commit},child")
        self.git("commit", "-qm", "Gitlink")
        pin = self.git("rev-parse", "HEAD")
        self.write({"child/.git": "gitdir: ../.git/modules/child", "child/Gemfile": "gem 'rails'"})
        for revision in (pin, None):
            graph = inspect(self.root, revision)
            self.assertEqual([item["ecosystem"] for item in graph["components"]], ["go"])
            with self.assertRaises(ValueError):
                inspect(self.root, revision, "child")

    def test_pinned_git_ignores_checkout_and_config(self):
        git = self.git
        git("init", "-q")
        self.write({"worker/go.mod": "module demo", "api/Gemfile": "gem 'rails'"})
        git("add", ".")
        # Add a Git symlink without creating a host symlink or requiring OS privileges.
        oid = git("hash-object", "-w", "api/Gemfile")
        git("update-index", "--add", "--cacheinfo", f"120000,{oid},worker/Gemfile")
        git("commit", "-qm", "Synthetic")
        pin = git("rev-parse", "HEAD")
        git("gc", "--quiet")
        self.write({"worker/go.mod": "", ".git/config": "not a valid configuration\n"})
        result = inspect(self.root, pin, "worker")
        self.assertEqual(result["components"][0]["status"], "detected")
        self.assertEqual(len(result["components"]), 1)
        self.assertNotIn(pin, json.dumps(result))
        with self.assertRaises(ValueError):
            inspect(self.root, "HEAD")
        self.write({".git/objects/info/alternates": "../other"})
        with self.assertRaises(ValueError):
            inspect(self.root, pin)

    def test_operator_descriptors_are_inert_and_closed(self):
        digest = "sha256:" + "a" * 64
        file = self.root / "descriptor.json"
        with (
            patch("socket.getaddrinfo", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            self.write(
                {
                    file.name: json.dumps(
                        {"url": "https://private.invalid", "release": digest, "ecosystem": "go"}
                    )
                }
            )
            report = inspect(f"endpoint:{file}")
            self.assertNotIn("private", json.dumps(report))
            self.assertEqual(report["execution"], "blocked")
            self.assertEqual(report["components"][0]["status"], "declared")
            self.write({file.name: '{"url":"http://example.invalid"}'})
            self.assertIn("unpinned_release", inspect(f"endpoint:{file}")["warnings"])
            self.write({file.name: json.dumps({"digest": digest})})
            self.assertEqual(inspect(f"image:{file}"), inspect(f"image:{digest}"))
            for invalid in (
                '{"url":"https://example.invalid","shell":"private-command"}',
                '{"url":"https://private@example.invalid"}',
                '{"url":"file:///private"}',
                '{"url":"http://example.invalid","url":"http://duplicate.invalid"}',
            ):
                self.write({file.name: invalid})
                with self.assertRaises(ValueError) as error:
                    inspect(f"endpoint:{file}")
                self.assertNotIn("private", str(error.exception))
            with self.assertRaises(ValueError):
                inspect("image:demo:latest")
