"""Run each side on private loopback. Never run a checkout on the host."""

import json
import os
import re
import secrets
import subprocess
import time
from collections.abc import Callable
from contextlib import ExitStack

from .source import ConfigurationError, Snapshot

IMAGE = "bisim-checkout:1"
_FLAGS = [
    "--pull=never",
    "--init",
    "--read-only",
    "--user=1000:1000",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=256",
    "--cpus=2",
    "--log-driver=none",
    "--tmpfs=/tmp:rw,nosuid,nodev,size=256m",
    "--label=org.bisim.pilot=1",
]
# Docker can inject client proxy settings into containers automatically.
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
    _FLAGS.extend([f"--env={_key}=", f"--env={_key.lower()}="])


class Cancelled(Exception):
    """A cancellation request arrived during the run."""


def _docker(*args: str, data: bytes | None = None, timeout: int = 20) -> str:
    try:
        proc = subprocess.run(
            ["docker", *args],
            input=data if data is not None else b"",
            capture_output=True,
            check=True,
            timeout=timeout,
            cwd=os.path.dirname(__file__),
        )
        return proc.stdout.decode().strip()
    except (subprocess.SubprocessError, UnicodeError, OSError):
        raise ConfigurationError(
            "Docker operation failed. Check the local Linux engine, image and resources."
        ) from None


class Sandbox:
    """Use a pinned local image ID, separate disposable runners and no host mounts."""

    def __init__(self, cancelled: Callable[[], bool] = lambda: False):
        endpoint = _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        if any(
            not host.startswith(("unix:///", "npipe:////./pipe/"))
            for host in (endpoint, os.environ.get("DOCKER_HOST", endpoint))
        ):
            raise ConfigurationError("Select a local Docker socket or named pipe.")
        self.cancelled = cancelled
        self.lease: str | None = None
        self.endpoint = endpoint
        try:
            self.image = self._run("image", "inspect", IMAGE, "--format", "{{.Id}}")
        except ConfigurationError:
            raise ConfigurationError(
                f"Start local Linux Docker and build the runtime with docker build -t {IMAGE} runtime"
            ) from None
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.image):
            raise ConfigurationError("Expected a valid local pilot image ID.")

    def _run(self, *args: str, data: bytes | None = None) -> str:
        return _docker("--host", self.endpoint, *args, data=data)

    def _remove(self, kind: str, name: str) -> None:
        try:
            self._run(kind, "rm", "--force", name)
        except ConfigurationError:
            # A container may have failed to start. Fail closed if it still exists.
            if self._run(
                kind,
                "ls",
                *(["-a"] if kind == "container" else []),
                "--filter",
                f"name={name}",
                "--quiet",
            ):
                raise ConfigurationError("Could not release a Bisim sandbox resource.") from None

    def reclaim(self, lease: str) -> None:
        """Only remove matching resources on the pinned local engine."""
        if not re.fullmatch(r"[a-f0-9]{32}", lease):
            raise ConfigurationError("Invalid sandbox lease.")
        filters = (
            "--filter",
            "label=org.bisim.pilot=1",
            "--filter",
            f"label=org.bisim.lease={lease}",
        )
        for kind, pattern, options in (
            ("container", r"(?:-browser)?", ("-a", "--format", "{{.Names}}")),
            ("volume", "-data", ("--format", "{{.Name}}")),
        ):
            names = self._run(kind, "ls", *options, *filters).splitlines()
            for name in sorted(names, reverse=True):
                if not re.fullmatch(rf"bisim-{lease}-[a-f0-9]{{16}}{pattern}", name):
                    raise ConfigurationError("Unexpected sandbox resource. Review local Docker.")
                self._remove(kind, name)

    def diagnose(self) -> dict:
        """Prove the operating constraints with trusted code before loading a store."""
        probe = """
        set -eu
        test "$(id -u)" = 1000
        test ! -e /var/run/docker.sock
        test "$(ls /sys/class/net)" = lo
        grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
        grep -Eq '^NoNewPrivs:[[:space:]]+1' /proc/self/status
        grep -q ' / [^ ]* ro,' /proc/mounts
        chromium-browser --version
        node -v
        python3 -I -B -c 'import platform, importlib.metadata, sqlite3, flask
print(platform.python_version())
print(importlib.metadata.version("flask"))'
        """
        info = self._run(
            "run", "--rm", *_FLAGS, "--network=none", "--memory=512m", self.image, "sh", "-c", probe
        ).splitlines()
        if (
            len(info) != 4
            or not re.fullmatch(r"Chromium [0-9.]+.*", info[0])
            or not all(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) for value in info[2:])
        ):
            raise ConfigurationError("Rebuild the isolated runtime with Chromium and Flask.")
        return {
            "image": self.image,
            "chromium": info[0].split()[1],
            "node": info[1],
            "python": info[2],
            "flask": info[3],
            "network": "loopback",
            "privileged": False,
            "reader": "sqlite",
        }

    def observe(
        self, source: Snapshot, flow: str, *, reader: bool, experiment: str | None = None
    ) -> dict:
        script = "/opt/bisim/observer.cjs"
        if experiment is not None:
            if experiment not in ("direct", "preview-save") or not reader:
                raise ConfigurationError("Unsupported checkout experiment.")
            script = "/opt/bisim/reproduction.cjs"
        # No volume or writable layer survives between observations, even for
        # the two reference passes. Cleanup runs in reverse dependency order.
        lease = self.lease or secrets.token_hex(16)
        label = f"--label=org.bisim.lease={lease}"
        name = f"bisim-{lease}-" + secrets.token_hex(8)
        volume, observer = name + "-data", name + "-browser"
        with ExitStack() as stack:
            if self.cancelled():
                raise Cancelled
            self._run(
                "volume",
                "create",
                "--label=org.bisim.pilot=1",
                label,
                "--opt=type=tmpfs",
                "--opt=device=tmpfs",
                "--opt=o=size=16m,uid=1000,gid=1000",
                volume,
            )
            stack.callback(self._remove, "volume", volume)
            if self.cancelled():
                raise Cancelled
            stack.callback(self._remove, "container", name)
            self._run(
                "run",
                "-d",
                *_FLAGS,
                label,
                "--name",
                name,
                "--network=none",
                "--memory=2g",
                "--tmpfs=/work:rw,uid=1000,gid=1000,size=512m",
                "--mount",
                f"type=volume,source={volume},target=/data",
                self.image,
                "timeout",
                "-s",
                "KILL",
                "160",
                "sh",
                "/opt/bisim/start.sh",
                source.router,
            )
            if self.cancelled():
                raise Cancelled
            self._run(
                "exec",
                "-i",
                name,
                "sh",
                "-ec",
                "tar -xf - && touch /tmp/ready",
                data=source.archive,
            )
            stack.callback(self._remove, "container", observer)
            if self.cancelled():
                raise Cancelled
            command = [
                "docker",
                "--host",
                self.endpoint,
                "run",
                *_FLAGS,
                label,
                "--name",
                observer,
                f"--network=container:{name}",
                "--memory=1g",
                "--mount",
                f"type=volume,source={volume},target=/data,readonly",
                self.image,
                "node",
                script,
                flow,
                source.save_action,
                experiment or ("sqlite" if reader else "none"),
            ]
            return self._collect(command)

    def _collect(self, command: list[str]) -> dict:
        # Only the trusted observer can write here. Never forward container logs.
        with subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=os.path.dirname(__file__),
        ) as process:
            deadline = time.monotonic() + 125
            try:
                while True:
                    if self.cancelled():
                        raise Cancelled
                    if time.monotonic() > deadline:
                        return {"issue": "timeout"}
                    try:
                        raw, _ = process.communicate(timeout=0.5)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if process.poll() is None:
                    process.kill()
            if process.returncode != 0:
                raise ConfigurationError(
                    "The isolated browser could not run. Check Docker resources."
                )
            try:
                result = json.loads(raw)
            except ValueError:
                return {"issue": "invalid_evidence"}
            return result if isinstance(result, dict) else {"issue": "invalid_evidence"}
