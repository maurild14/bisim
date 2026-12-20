"""Exercise generated launch profiles in real, isolated containers on explicit opt-in."""

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bisim import repo_driver, repo_intake, repo_profile
from scripts.workbench import image_id

PROBES = {
    "python": ("python:3.12-slim", {"main.py": 'print("OK")'}),
    "javascript": (
        "node:24-slim",
        {
            "index.js": 'console.log("OK")',
            "package.json": '{"name":"example","scripts":{"install":"exit 1"}}',
            "package-lock.json": '{"name":"example","lockfileVersion":3,"packages":{"":{}}}',
        },
    ),
    "http": (
        "python:3.12-slim",
        {
            "server.py": """
from http.server import HTTPServer,BaseHTTPRequestHandler
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(b'{"result":"OK"}')
HTTPServer(("127.0.0.1", 8131),Handler).serve_forever()
"""
        },
    ),
    "typescript": ("node:24-slim", {"index.ts": 'const s: string = "OK"; console.log(s)'}),
    "go": (
        "golang:1.25-alpine",
        {
            "main.go": 'package main\nimport "fmt"\nfunc main(){fmt.Println("OK")}',
            "go.mod": "module test.example\n\ngo 1.25",
        },
    ),
    "c": ("gcc:14", {"main.c": '#include <stdio.h>\nint main(){puts("OK");}'}),
    "cpp": ("gcc:14", {"main.cpp": '#include <iostream>\nint main(){std::cout << "OK\\n";}'}),
    "java": (
        "eclipse-temurin:21-jdk-alpine",
        {"Main.java": 'class Main{public static void main(String[] a){System.out.println("OK");}}'},
    ),
    "ruby": ("ruby:3.4-alpine", {"main.rb": 'puts "OK"'}),
    "kotlin": ("bisim-kotlin:2.2.21", {"Main.kt": 'fun main() { println("OK") }'}),
    "swift": ("swift:6.2-bookworm", {"main.swift": 'print("OK")'}),
    "php": ("php:8.4-cli-alpine", {"index.php": '<?php echo "OK\\n";'}),
    "csharp": (
        "mcr.microsoft.com/dotnet/sdk:10.0-alpine",
        {
            "Program.cs": 'System.Console.WriteLine("OK");',
            "App.csproj": '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>',
        },
    ),
    "dart": (
        "dart:stable",
        {
            "pubspec.yaml": "name: test\nenvironment:\n  sdk: ^3.0.0",
            "bin/main.dart": 'void main(){print("OK");}',
        },
    ),
    "rust": (
        "rust:1-alpine",
        {
            "src/main.rs": 'fn main(){println!("OK");}',
            "Cargo.toml": '[package]\nname="test"\nversion="0.1.0"',
        },
    ),
}


@unittest.skipUnless(os.getenv("BISIM_TOOLCHAIN_E2E"), "requires reviewed local Linux images")
class ToolchainTests(unittest.TestCase):
    def setUp(self):
        driver = Path(__file__).resolve().parents[1] / "scripts" / "repository_driver.py"
        env = patch.dict(
            os.environ,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_OBSERVER_IMAGE=image_id("python:3.12-slim"),
        )
        env.start()
        self.addCleanup(env.stop)

    def test_launch(self):
        selected = os.environ["BISIM_TOOLCHAIN_E2E"]
        for language in PROBES if selected == "all" else selected.split(","):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as folder:
                image, files = PROBES[language]
                root = Path(folder).resolve()
                for name, code in files.items():
                    path = root / "original" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(code, encoding="utf-8")
                info = repo_intake.snapshot(root / "original", root / "input")
                ws = {"inputs": {"source": info, "target": info}, "mode": "compare"}
                ref = image_id(image)
                with patch.dict(os.environ, BISIM_SOURCE_IMAGE=ref, BISIM_TARGET_IMAGE=ref):
                    profile = repo_profile.validate_profile(repo_profile.template(ws))
                binding = repo_profile.Binding(
                    channel="http" if language == "http" else "cli"
                ).export()
                step = {"id": "check", "source": binding, "target": binding, "capture": {}}
                case = {"id": "sample", "steps": [step], "rules": []}
                result = repo_driver.observe(
                    profile, root / "input", "R1", case, cancel=lambda: False
                )
                self.assertEqual(result["gaps"], [])
                response = result["facts"]["check"]["response"]
                if language == "http":
                    self.assertEqual(response["status"], 200)
                    self.assertEqual(response["body"], {"result": "OK"})
                else:
                    self.assertEqual(
                        response, {"exit": 0, "stdout": "OK\n", "stderr": "", "files": {}}
                    )
