"""Passive discovery and generated plans for both sides."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bisim import repo_intake, repo_profile
from bisim import repo_technologies as tech


class TechnologyTests(TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            BISIM_SOURCE_IMAGE="sha256:" + "1" * 64,
            BISIM_TARGET_IMAGE="sha256:" + "2" * 64,
            BISIM_REPO_RELEASE="a" * 64,
        )
        env.start()
        self.addCleanup(env.stop)

    def inspect(self, files):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name, text in files.items():
                path = root / "input" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            with patch("subprocess.Popen", side_effect=AssertionError):
                return repo_intake.snapshot(root / "input", root / "copy")

    def plan(self, left, right=None, language="python"):
        ws = {
            "mode": "compare" if right else "migrate",
            "inputs": {"source": left},
            "target": {"language": language, "data": "none"},
            "discoveries": [{"id": "cli.entry", "source": [{"path": left["files"][0]["path"]}]}],
        }
        if right:
            ws["inputs"]["target"] = right
        return ws, repo_profile.template(ws)

    def test_every_language_has_both_sides_and_a_migration_layout(self):
        entries = {
            "JavaScript": "index.js",
            "TypeScript": "index.ts",
            "Python": "main.py",
            "Go": "main.go",
            "Rust": "src/main.rs",
            "C": "main.c",
            "C++": "main.cpp",
            "C#": "Program.cs",
            "Java": "Main.java",
            "Kotlin": "Main.kt",
            "PHP": "index.php",
            "Ruby": "main.rb",
            "Swift": "main.swift",
            "Dart": "bin/main.dart",
        }
        self.assertLessEqual(set(map(tech.canonical, entries)), set(tech.languages()))
        sources = {lang: self.inspect({file: ""}) for lang, file in entries.items()}
        for source, left in sources.items():
            with self.subTest(source=source):
                self.assertEqual(tech.details(left)["language"], tech.canonical(source))
                for destination, right in sources.items():
                    _, compare = self.plan(left, right)
                    repo_profile.validate_profile(compare)
                    ws, migrate = self.plan(left, language=destination)
                    repo_profile.validate_profile(migrate)
                    self.assertEqual(compare["source"], migrate["source"])
                    draft = repo_profile.work_order(ws)
                    self.assertEqual(len(draft["tasks"]), 1)
                    self.assertIn(entries[destination], draft["tasks"][0]["files"])
                    self.assertFalse(draft["operations"])

    def test_node_bin_export_and_module_fallback(self):
        for attrs, entry, architecture in (
            ({"main": "./lib/start"}, "lib/start.js", "library"),
            ({"exports": {".": {"import": "./lib/api.mjs"}}}, "lib/api.mjs", "library"),
            ({"bin": {"tool": "./bin/tool.js"}}, "bin/tool.js", "cli"),
            ({}, "index.js", "library"),
        ):
            with self.subTest(entry=entry):
                data = self.inspect(
                    {
                        "package.json": json.dumps({"name": "example", **attrs}),
                        entry: "export default x => x",
                    }
                )
                result = tech.details(data)
                self.assertEqual(result["entrypoint"], entry)
                self.assertEqual(result["architecture"], architecture)
        python = self.inspect({"format_value.py": "def fmt(x): return str(x)"})
        self.assertEqual(tech.details(python)["architecture"], "library")

    def test_detect_service_and_storage_without_launcher(self):
        source = self.inspect(
            {"api.py": "from flask import Flask\nimport sqlite3\napp=Flask(__name__)"}
        )
        self.assertEqual(tech.details(source)["stores"], ["sqlite"])
        self.assertEqual(tech.details(source)["architecture"], "http")
        _, profile = self.plan(source, language="go")
        self.assertIn("flask", profile["source"]["start"])
        self.assertIn("PORT={port}", profile["target"]["start"])
        self.assertEqual(profile["target"]["build"][0][-1], ".")
        repo_profile.validate_profile(profile)

    def test_frameworks_use_the_nearest_manifest_and_locked_offline_install(self):
        service = self.inspect(
            {
                "api/package.json": json.dumps(
                    {
                        "dependencies": {"express": "1", "private-package": "1"},
                        "scripts": {"start": "unreviewed command"},
                    }
                ),
                "api/package-lock.json": "{}",
                "api/src/main.ts": "app.listen(process.env.PORT)",
            }
        )
        self.assertEqual(tech.details(service)["frameworks"], ["express"])
        self.assertNotIn("private-package", json.dumps(service))
        _, profile = self.plan(service)
        self.assertNotIn("unreviewed command", json.dumps(profile))
        source = profile["source"]
        self.assertEqual(source["root"], "api")
        self.assertIn("src/main.ts", source["start"])
        self.assertIn("--offline", source["build"][0])
        self.assertIn("--ignore-scripts", source["build"][0])
        self.assertIn("api/package-lock.json", source["locks"])

    def test_hostile_import_and_ambiguous_roots_cannot_choose_commands(self):
        info = self.inspect(
            {"package.json": '{"bin":"../not-admitted.js","scripts":{"start":"BAD"}}'}
        )
        _, profile = self.plan(info, language="unlisted")
        self.assertEqual(profile["source"]["invoke"], [])
        self.assertEqual(profile["target"]["invoke"], [])
        self.assertNotIn("BAD", json.dumps(profile))
        info = self.inspect({"one/main.py": "", "two/main.rb": ""})
        self.assertIn("select_component", tech.details(info)["warnings"])
        self.assertEqual(self.plan(info)[1]["source"]["invoke"], [])
        info = self.inspect({"-c.py": "import sys\nprint(sys.argv)"})
        self.assertEqual(self.plan(info)[1]["source"]["invoke"], ["python3", "./-c.py"])

    def test_framework_bootstraps_are_not_treated_as_command_line_programs(self):
        for framework, files, runner in (
            (
                "django",
                {"manage.py": "import django.core", "requirements.txt": "Django"},
                "runserver",
            ),
            ("fastapi", {"server.py": "from fastapi import FastAPI"}, "uvicorn"),
            (
                "spring-boot",
                {
                    "pom.xml": "<project><artifactId>spring-boot</artifactId></project>",
                    "src/main/java/Service.java": "public static void main(String[] args){}",
                },
                "mvn",
            ),
            (
                "ktor",
                {
                    "build.gradle.kts": "dependencies { }",
                    "src/main/kotlin/App.kt": "import io.ktor.server\nfun main() {}",
                },
                "gradle",
            ),
            (
                "aspnet",
                {"App.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>', "Program.cs": ""},
                "dotnet",
            ),
            (
                "laravel",
                {
                    "composer.json": '{"require":{"laravel/framework":"1"}}',
                    "artisan": "",
                    "public/index.php": "",
                },
                "artisan",
            ),
            ("rails", {"Gemfile": "gem 'rails'", "bin/rails": "", "config.ru": ""}, "bin/rails"),
            (
                "next",
                {"package.json": '{"dependencies":{"next":"1"}}', "app/page.tsx": ""},
                "./node_modules/.bin/next",
            ),
            (
                "gin",
                {
                    "go.mod": "module example\ngo 1.23\nrequire github.com/gin-gonic/gin v1.2.0",
                    "cmd/main.go": "",
                },
                "./application",
            ),
            (
                "axum",
                {
                    "Cargo.toml": '[package]\nname = "test"\n[dependencies]\naxum="1"',
                    "src/main.rs": "",
                },
                "cargo",
            ),
            ("vapor", {"Package.swift": "", "Sources/main.swift": "import Vapor"}, "swift"),
            ("shelf", {"pubspec.yaml": "dependencies:\n  shelf: any", "bin/main.dart": ""}, "dart"),
        ):
            with self.subTest(framework=framework):
                info = self.inspect(files)
                self.assertIn(framework, tech.details(info)["frameworks"])
                source = self.plan(info)[1]["source"]
                self.assertIn(runner, source["start"])
                self.assertFalse(source["invoke"])
                self.assertIn("{port}", " ".join(source["start"]))
