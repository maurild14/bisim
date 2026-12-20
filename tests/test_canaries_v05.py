"""V05: synthetic proxy, credential, config and instruction canaries stay out of workloads."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from bisim import auto_agents_workspace, auto_library_worker, repo_profile, session
from bisim.workload_env import clean_env

CANARIES = {
    "HTTPS_PROXY": "http://user:canary-proxy-1@proxy.invalid:3128",
    "https_proxy": "http://user:canary-proxy-2@proxy.invalid:3128",
    "ALL_PROXY": "socks5://canary-proxy-3@proxy.invalid",
    "GITHUB_TOKEN": "ghp_canarytoken0001",
    "AWS_SECRET_ACCESS_KEY": "canary-aws-secret-0002",
    "MY_CUSTOM_SECRET": "canary-custom-0003",
    "OPENAI_API_KEY": "canary-openai-0004",
}
FILE_CANARY = "canary-file-config-0005"


class Capture:
    def __init__(self):
        self.calls = []

    def record(self, argv, kwargs):
        self.calls.append((list(argv), kwargs.get("env"), kwargs.get("input")))


def _flat(call):
    argv, env, data = call
    parts = [*map(str, argv), json.dumps(env or {}), (data or b"").decode(errors="ignore")]
    return "\n".join(parts)


class CanaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name, "dockercfg")
        home.mkdir()
        (home / "config.json").write_text(
            json.dumps(
                {
                    "proxies": {"default": {"httpProxy": CANARIES["HTTPS_PROXY"]}},
                    "auths": {"r.invalid": {"auth": FILE_CANARY}},
                }
            )
        )
        env = {
            **CANARIES,
            "DOCKER_CONFIG": str(home),
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        }
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cap = Capture()

    def assert_clean(self):
        self.assertTrue(self.cap.calls)
        for call in self.cap.calls:
            text = _flat(call)
            for value in (*CANARIES.values(), FILE_CANARY):
                self.assertNotIn(value, text)
            env = call[1] or {}
            self.assertFalse([k for k in env if k.lower().endswith("proxy")])

    def test_clean_env_negative_and_positive(self):
        env = clean_env({"PROVIDER_LOGIN": "explicit"})
        self.assertEqual(env["PROVIDER_LOGIN"], "explicit")
        self.assertNotIn(os.environ["DOCKER_CONFIG"], env["DOCKER_CONFIG"])
        self.assertEqual(os.listdir(env["DOCKER_CONFIG"]), [])
        self.assertFalse(set(CANARIES) & set(env))
        with self.assertRaises(ValueError):
            clean_env({"HTTPS_PROXY": "x"})

    def test_library_worker_calls(self):
        cap = self.cap

        class Proc:
            returncode = 0
            stdin = stdout = None

            def __init__(self, argv, **kw):
                cap.record(argv, kw)
                raise OSError("stop")

        def check_output(argv, **kw):
            cap.record(argv, kw)
            return b"unix:///x"

        with (
            mock.patch.object(subprocess, "Popen", Proc),
            mock.patch.object(subprocess, "check_output", check_output),
        ):
            auto_library_worker._inspect(["docker", "info"])
            with self.assertRaises(OSError):
                subprocess.Popen(["docker"], env=clean_env())
            worker = object.__new__(auto_library_worker.Worker)
            worker.runtime, worker.host = "runc", ["docker"]
            worker.cancel, worker.observed = lambda: False, lambda row: None
            with self.assertRaises(OSError):
                worker.run("a", "python", {"cases": []})
        self.assertEqual(len(cap.calls), 3)
        self.assert_clean()

    def test_agents_workspace_docker(self):
        def run(argv, **kw):
            self.cap.record(argv, kw)
            return subprocess.CompletedProcess(argv, 0, stdout=b"unix:///x")

        with mock.patch.object(subprocess, "run", run):
            auto_agents_workspace._docker(["docker"], "run", data=b"payload")
            auto_agents_workspace._docker(["docker"], "context", "inspect", discover=True)
        self.assert_clean()
        self.assertIn("DOCKER_CONFIG", self.cap.calls[0][1])
        self.assertNotEqual(self.cap.calls[0][1]["DOCKER_CONFIG"], os.environ["DOCKER_CONFIG"])

    def test_instruction_files_not_projected(self):
        view = Path(self.tmp.name, "view").resolve()
        for name, body in {
            "job/goal.md": "Goal",
            "work/project/AGENTS.md": "INSTRUCTION-CANARY",
            "work/project/CLAUDE.md": "INSTRUCTION-CANARY",
            "work/project/.cursorrules": "INSTRUCTION-CANARY",
            "work/project/sub/CLAUDE.md": "INSTRUCTION-CANARY",
            "work/project/app.py": "print(1)",
        }.items():
            path = view / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        files = auto_agents_workspace.projection(view)
        self.assertEqual(sorted(files), ["job/goal.md", "work/project/app.py"])
        self.assertNotIn("INSTRUCTION-CANARY", json.dumps(files))

    def test_provider_env(self):
        with mock.patch.dict(os.environ, {"HOME": "/h"}):
            env = session.provider_env()
        self.assertEqual(env.get("HOME"), "/h")
        for key in env:
            self.assertNotIn(key, CANARIES)
            self.assertFalse(key.lower().endswith("proxy"))

    def test_graph_docker_runner(self):
        def run(argv, **kw):
            self.cap.record(argv, kw)
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        with mock.patch.object(subprocess, "run", run):
            repo_profile.DockerRunner()._docker("network", "create")
        self.assert_clean()

    def test_repository_driver(self):
        import repository_driver as driver

        cap = self.cap

        class Proc:
            returncode = 0

            def __init__(self, argv, **kw):
                cap.record(argv, kw)
                self.stdin = self.stdout = self.stderr = mock.MagicMock()
                self.stdout.read = self.stderr.read = lambda n: b""

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        with mock.patch.object(subprocess, "Popen", Proc):
            driver._command(["docker", "run"], 5)
        self.assert_clean()


if __name__ == "__main__":
    unittest.main()
