"""V15: bounded service graphs with typed startup diagnoses."""

import os
import shutil
import subprocess
import unittest

from bisim import repo_profile as rp
from bisim.repo_store import Denied

IMG = "sha256:" + "a" * 64


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class FakeRunner:
    """Simulated node processes: ready_at (virtual seconds) and the port really bound."""

    def __init__(self, clock, ready_at=None, bound=None, dead=(), fail_start=()):
        self.clock, self.ready_at, self.bound = clock, ready_at or {}, bound or {}
        self.dead, self.fail_start = set(dead), set(fail_start)
        self.began, self.log, self.rows, self.stopped = {}, [], [], False

    def start(self, node):
        if node.name in self.fail_start:
            raise RuntimeError("no such image")
        self.began[node.name] = self.clock.now()
        self.log.append(node.name)

    def alive(self, name):
        return name not in self.dead

    def _up(self, node):
        return self.clock.now() - self.began[node.name] >= self.ready_at.get(node.name, 0)

    def listening(self, name):
        node = self.nodes[name]
        port = self.bound.get(name, node.port)
        return {port} if self._up(node) else set()

    def healthy(self, node):
        return self._up(node) and self.bound.get(node.name, node.port) == node.port

    def run(self, name, argv):
        node = self.nodes[name]
        if argv[0] == "seed":
            self.rows.append("row")
            return 0, ""
        if argv[0] == "reset":
            self.rows.clear()
            return 0, ""
        if self.bound.get(name, node.port) != node.port:
            return 1, ""
        return 0, f"rows={len(self.rows)}"

    def stop(self):
        self.stopped = True


def graph(**over):
    nodes = [
        {"name": "db", "image": IMG, "port": 5432, "health": ["pg_isready"]},
        {"name": "api", "image": IMG, "port": 8080, "http": "/health", "depends_on": ["db"]},
    ]
    data = {
        "nodes": nodes,
        "probe": {"node": "api", "argv": ["probe"], "expect": "rows="},
        "seed": [{"node": "db", "argv": ["seed"]}],
        "reset": [{"node": "db", "argv": ["reset"]}],
        "deadline_ms": 2000,
    } | over
    return rp.Graph.model_validate(data | {"schema": "service-graph/v1"})


def run(g, **kw):
    clock = FakeClock()
    runner = FakeRunner(clock, **kw)
    runner.nodes = {n.name: n for n in g.nodes}
    try:
        return rp.run_graph(g, runner, clock), runner
    except rp.GraphFault as fault:
        return fault, runner


class ServiceGraphTests(unittest.TestCase):
    def test_two_cold_starts_agree_in_dependency_order(self):
        (a, ra), (b, _) = run(graph()), run(graph(), ready_at={"db": 0.5})
        self.assertTrue(
            a["state"] == b["state"] and a["order"] == ["db", "api"] and ra.log == ["db", "api"]
        )
        self.assertTrue(ra.stopped and not ra.rows)

    def test_late_readiness(self):
        fault, runner = run(graph(), ready_at={"api": 5})
        self.assertTrue((fault.code, fault.node) == ("late_readiness", "api") and runner.stopped)

    def test_missing_dependency_absent_and_failed(self):
        absent = graph().model_copy(deep=True)
        absent.nodes[1].depends_on = ["cache"]
        self.assertTrue(run(absent)[0].code == "missing_dependency")
        fault, _ = run(graph(), fail_start={"db"})
        self.assertTrue((fault.code, fault.node) == ("missing_dependency", "db"))
        fault, _ = run(graph(), dead={"db"})
        self.assertTrue(fault.code == "missing_dependency")

    def test_incorrect_port_and_unbootable_are_distinct(self):
        fault, _ = run(graph(), bound={"api": 9090})
        self.assertTrue(fault.code == "incorrect_port" and "9090" in fault.detail)
        codes = {
            run(graph(), ready_at={"api": 5})[0].code,
            fault.code,
            run(graph(), dead={"api"})[0].code,
            run(graph(), fail_start={"api"})[0].code,
        }
        self.assertTrue(codes == {"late_readiness", "incorrect_port", "unbootable"})

    def test_legacy_environment_becomes_one_node_graph(self):
        env = rp.Environment(image=IMG, start=["serve"], ready="/ok", port=8080, seed=[["seed"]])
        one = rp.to_graph(env)
        self.assertTrue([n.name for n in one.nodes] == ["app"] and one.nodes[0].http == "/ok")
        self.assertTrue(one.seed[0].argv == ["seed"])
        data = {"schema": "runner-profile/v1", "release": "b" * 64}
        side = {"image": IMG, "start": ["serve"], "ready": "/ok", "port": 8080}
        out = rp.validate_profile(data | {"source": side, "target": side})
        self.assertTrue("graph" not in out["source"])

    def test_limits_and_pinning(self):
        many = [
            {"name": f"n{i}", "image": IMG, "port": 8000 + i, "health": ["x"]} for i in range(5)
        ]
        with self.assertRaisesRegex(Denied, "too_many_services"):
            rp.check_graph(
                graph(nodes=many, probe={"node": "n0", "argv": ["p"]}, seed=[], reset=[])
            )
        with self.assertRaises(ValueError):
            graph(nodes=[{"name": "a", "image": "python:3.12", "port": 8000, "health": ["x"]}])
        with self.assertRaisesRegex(Denied, "missing_health_check"):
            rp.check_graph(
                graph(
                    nodes=[{"name": "a", "image": IMG, "port": 8000}],
                    probe={"node": "a", "argv": ["p"]},
                    seed=[],
                    reset=[],
                )
            )
        with self.assertRaisesRegex(Denied, "unpinned_image"):
            rp.DockerRunner().start(rp.Node.model_construct(name="a", image="python:3.12"))

    def test_isolation_flags(self):
        flags = rp.isolation_flags("runsc")
        for want in (
            "--pull=never",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=10001:10001",
            "--pids-limit=128",
            "--runtime=runsc",
        ):
            self.assertTrue(want in flags)
        self.assertTrue("HTTP_PROXY=" in flags and not any("host" in f for f in flags))

    @unittest.skipUnless(os.environ.get("BISIM_GRAPH_E2E") == "1", "opt-in Docker test")
    def test_real_docker_cold_starts_agree(self):
        if not shutil.which("docker"):
            self.skipTest("docker missing")
        ref = os.environ.get("BISIM_GRAPH_IMAGE", "python:3.12-slim")
        digest = subprocess.run(
            ["docker", "image", "inspect", "-f", "{{.Id}}", ref],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        py = "import http.server as h;h.HTTPServer(('0.0.0.0',8080),h.SimpleHTTPRequestHandler).serve_forever()"
        node = {
            "name": "web",
            "image": digest,
            "port": 8080,
            "start": ["python3", "-c", py],
            "http": "/",
        }
        g = graph(
            nodes=[node],
            probe={"node": "web", "argv": ["python3", "-c", "print('ok')"], "expect": "ok"},
            seed=[],
            reset=[],
            deadline_ms=20000,
        )
        first = rp.run_graph(g, rp.DockerRunner())
        self.assertTrue(first == rp.run_graph(g, rp.DockerRunner()))
        bad = g.model_copy(deep=True)
        bad.nodes[0].port = 9099
        with self.assertRaises(rp.GraphFault) as info:
            rp.run_graph(bad, rp.DockerRunner())
        self.assertTrue(info.exception.code == "incorrect_port")


if __name__ == "__main__":
    unittest.main()
