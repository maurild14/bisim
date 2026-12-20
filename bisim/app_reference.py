"""Run an unfamiliar original application in disposable containers without outside access.

Dependencies are installed once, in a container that has a network and no host files. Every
later run uses that image on an internal network. A small gateway owned by the controller is
the only published port. Servers follow the `pilot_journeys.AppServer` contract.
"""

from __future__ import annotations

import io
import secrets
import tarfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .app_package import ColdError, Machine, _docker
from .pilot_journeys import AppServer, RunError, sanitize

NODE_IMAGE = (
    "node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202"
)
GATEWAY_IMAGE = "python:3.12-slim"
LABEL = "org.bisim.reference=1"
ROOT = "/var/tmp/app"  # Writable by the unprivileged user and kept by commit.
SLOTS = range(9000, 9012)
LOCKED = ("--init", "--cap-drop", "ALL", "--security-opt", "no-new-privileges")
LIMITS = ("--memory", "1g", "--cpus", "2", "--pids-limit", "512")

# One listener per slot. /tmp/<slot> names the application the slot currently reaches.
GATEWAY = r"""
import socket, sys, threading
def pipe(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
def handle(client, slot):
    with client:
        try:
            host, port = open(f"/tmp/{slot}").read().split()
            upstream = socket.create_connection((host, int(port)), timeout=5)
        except (OSError, ValueError):
            return
        with upstream:
            upstream.settimeout(None)
            back = threading.Thread(target=pipe, args=(client, upstream), daemon=True)
            back.start()
            pipe(upstream, client)
            back.join()
def serve(slot):
    server = socket.create_server(("0.0.0.0", slot), backlog=64)
    while True:
        client, _ = server.accept()
        threading.Thread(target=handle, args=(client, slot), daemon=True).start()
for slot in sys.argv[1:]:
    threading.Thread(target=serve, args=(int(slot),)).start()
"""


def _pack(source: Path) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and not path.is_symlink() and "node_modules" not in path.parts:
                info = tarfile.TarInfo(path.relative_to(source).as_posix())
                info.size, info.mode, info.uid, info.gid = path.stat().st_size, 0o644, 1000, 1000
                archive.addfile(info, io.BytesIO(path.read_bytes()))
    return out.getvalue()


def image_exists(tag) -> bool:
    return _docker("image", "inspect", tag, check=False).returncode == 0


def remove_image(tag) -> None:
    _docker("rmi", "-f", tag, check=False, timeout=120)


def build_image(source: Path, tag: str) -> None:
    """Install locked dependencies and their native parts away from the host, then freeze."""
    box = Machine("bisim-ref-build-" + secrets.token_hex(6))
    try:
        _docker("run", "-d", *LOCKED, *LIMITS, "--label", LABEL, "--user", "node",
                "--name", box.name, NODE_IMAGE, "sleep", "900", timeout=600)  # fmt: skip
        unpack = box.sh(f"mkdir -p {ROOT} && tar xf - -C {ROOT}", input=_pack(Path(source)))
        if unpack.returncode:
            raise RunError("reference_copy_failed")
        locked = (source / "package-lock.json").is_file()
        command = "npm ci" if locked else "npm install"
        done = box.sh(
            f"{command} --omit=dev --ignore-scripts --no-audit --no-fund && npm rebuild",
            workdir=ROOT,
            timeout=600,
        )
        if done.returncode:
            tail = (done.stdout + done.stderr).decode("utf8", "replace")[-160:]
            raise RunError("reference_dependencies_unavailable: " + sanitize(tail))
        _docker("commit", "--change", f"LABEL {LABEL}", box.name, tag, timeout=300)
    finally:
        box.remove()


class Network:
    """The internal network and its gateway, shared by every server of one check."""

    def __init__(self):
        token = secrets.token_hex(6)
        self.name = "bisim-ref-" + token
        self.gateway = Machine("bisim-ref-gate-" + token)
        self.free = list(SLOTS)
        self.ports: dict[int, int] = {}
        self.boxes: set[str] = set()
        self.lock = threading.Condition()

    def open(self):
        _docker("network", "create", "--internal", "--label", LABEL, self.name)
        publish = [a for s in SLOTS for a in ("-p", f"127.0.0.1::{s}")]
        _docker("run", "-d", *LOCKED, "--label", LABEL, "--user", "65534:65534",
                "--pids-limit", "1024", "--name", self.gateway.name, *publish, GATEWAY_IMAGE,
                "python", "-I", "-c", GATEWAY, *map(str, SLOTS))  # fmt: skip
        _docker("network", "connect", self.name, self.gateway.name)
        for slot in SLOTS:
            shown = _docker("port", self.gateway.name, f"{slot}/tcp").stdout.decode()
            self.ports[slot] = int(shown.strip().splitlines()[0].rsplit(":", 1)[1])

    def lease(self):
        with self.lock:
            if not self.lock.wait_for(lambda: self.free, timeout=300):
                raise RunError("reference_capacity")
            return self.free.pop()

    def release(self, slot):
        with self.lock:
            self.free.append(slot)
            self.lock.notify()

    def close(self):
        for name in list(self.boxes):
            Machine(name).remove()
        self.gateway.remove()
        _docker("network", "rm", self.name, check=False, timeout=60)


class ReferenceServer:
    """One original application process in its own container, with its own database copy."""

    def __init__(self, network: Network, impl, db, baseline, workdir):
        self.network, self.impl = network, impl
        self.db, self.baseline = Path(db), Path(baseline)
        self.log = Path(workdir) / ("reference-" + secrets.token_hex(4) + ".log")
        self.box = None
        self.slot = None
        self.base = None

    def start(self, timeout=30):
        start = self.impl.start
        if not self.db.exists() and self.baseline.is_file():
            self.db.write_bytes(self.baseline.read_bytes())
        self.slot = self.network.lease()
        self.base = f"http://127.0.0.1:{self.network.ports[self.slot]}"
        self.box = Machine("bisim-ref-app-" + secrets.token_hex(6))
        self.network.boxes.add(self.box.name)
        try:
            env = {"NODE_ENV": "production", **start["env"]}
            if start["port_env"]:
                env[start["port_env"]] = str(start["port"])
            flags = [a for k, v in env.items() for a in ("--env", f"{k}={v}")]
            _docker("run", "-d", *LOCKED, *LIMITS, "--pull", "never", "--label", LABEL,
                    "--network", self.network.name, "--user", "node", "--workdir", ROOT, *flags,
                    "--name", self.box.name, start["image"], "sleep", "infinity")  # fmt: skip
            target = f"{ROOT}/{start['db']}"
            self.box.run("mkdir", "-p", target.rpartition("/")[0])
            for suffix in ("", "-wal"):
                local = self.db.with_name(self.db.name + suffix)
                if local.is_file():
                    self.box.put(target + suffix, local.read_bytes())
            self.network.gateway.put(
                f"/tmp/{self.slot}", f"{self.box.name} {start['port']}".encode()
            )
            run = 'echo $$ > /tmp/app.pid; exec node "$0" >> /tmp/app.log 2>&1'
            _docker("exec", "-d", self.box.name, "sh", "-c", run, "./" + self.impl.entry)
            self._ready(time.monotonic() + timeout)
        except (ColdError, RunError) as error:
            self.stop()
            raise error if isinstance(error, RunError) else RunError("startup_failed") from error

    def _ready(self, deadline):
        for _ in range(100):
            if self.box.run("test", "-s", "/tmp/app.pid").returncode == 0:
                break
            time.sleep(0.05)
        while time.monotonic() < deadline:
            if not self.alive():
                raise RunError("startup_failed")
            try:
                urllib.request.urlopen(self.base + "/__bisim_ready__", timeout=3).close()
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                time.sleep(0.1)
        raise RunError("startup_timeout")

    def alive(self):
        return bool(self.box) and self.box.sh("kill -0 $(cat /tmp/app.pid)").returncode == 0

    def sync(self):
        """Copy the live database out. Journeys are idle here, so the files are consistent."""
        if not self.box:
            return
        target = f"{ROOT}/{self.impl.start['db']}"
        for suffix in ("", "-wal"):
            raw = self.box.get(target + suffix)
            local = self.db.with_name(self.db.name + suffix)
            if raw is None:
                local.unlink(missing_ok=True)
            else:
                local.write_bytes(raw)

    def stop(self):
        if not self.box:
            return
        self.box.sh("kill -9 $(cat /tmp/app.pid)")
        self.sync()
        with self.log.open("ab") as log:
            log.write((self.box.get("/tmp/app.log") or b"")[-65536:])
        self.box.remove()
        self.network.boxes.discard(self.box.name)
        self.network.gateway.run("rm", "-f", f"/tmp/{self.slot}")
        self.network.release(self.slot)
        self.box = None

    def restart(self):
        self.stop()
        self.start()


@contextmanager
def servers(baseline: Path):
    """A server factory: originals run in containers, candidates as ordinary processes."""
    network = Network()
    try:
        try:
            network.open()
        except ColdError as error:
            raise RunError("reference_infrastructure") from error

        def factory(impl, db, seed, workdir):
            if impl.kind == "container":
                return ReferenceServer(network, impl, db, baseline, workdir)
            return AppServer(impl, db, seed, workdir)

        yield factory
    finally:
        network.close()
