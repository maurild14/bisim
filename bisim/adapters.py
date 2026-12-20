"""Local grants and one-shot stdio for the two reviewed library examples."""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

_CATALOG = {
    "python": ("returns.py", "6da9ab8ccd00f98abf900b6fe00d57e94cd33ca29e9299fc32f9e0d57ede6b05"),
    "node": ("returns.cjs", "ee92df8adda16453d96d9b44ae3c5b1f5efc41db17dbba4a3fc9fa2cfcd7208f"),
}
NAMES = tuple(_CATALOG)
CASES = ("control", "changed", "missing", "reset-failed")
CAPABILITIES = ("reset", "invoke", "observe")
_LIMIT = 4096


class AdapterError(ValueError):
    """Only constant reason codes cross this boundary."""


def program(name: str) -> Path:
    if name not in NAMES:
        raise AdapterError("adapter_unavailable")
    return Path(__file__).with_name("adapters_data") / _CATALOG[name][0]


def _source(name: str) -> bytes:
    path = program(name)
    try:
        if not path.is_file() or path.is_symlink():
            raise AdapterError("adapter_unavailable")
        with path.open("rb") as stream:
            source = stream.read(16385)
    except OSError:
        raise AdapterError("adapter_unavailable") from None
    if len(source) > 16384 or hashlib.sha256(source).hexdigest() != _CATALOG[name][1]:
        raise AdapterError("adapter_changed")
    return source


def digest(name: str) -> str:
    _source(name)
    return _CATALOG[name][1]


def _grant(root: Path, name: str) -> Path:
    if name not in NAMES:
        raise AdapterError("adapter_unavailable")
    return root / f"adapter-{name}.grant"


def _authorized(root: Path, name: str, pin: str) -> bool:
    path = _grant(root, name)
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as stream:
            return stream.read(65) == pin.encode()
    except OSError:
        return False


def installed(root: Path, name: str) -> bool:
    return _authorized(root, name, identity(name))


def identity(name: str) -> str:
    digest(name)
    return _identity(name, _command(name))


def install(root: Path, name: str) -> str:
    """Pin a bundled implementation in the caller's existing private state directory."""
    script = digest(name)
    pin = _identity(name, _command(name))
    if not _authorized(root, name, pin):
        temporary = None
        try:
            try:
                with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(pin.encode())
                temporary.replace(_grant(root, name))
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        except OSError:
            raise AdapterError("adapter_unavailable") from None
    return script


def revoke(root: Path, name: str) -> None:
    try:
        _grant(root, name).unlink(missing_ok=True)
    except OSError:
        raise AdapterError("adapter_unavailable") from None


def _command(name: str) -> list[str]:
    if name == "python":
        return [sys.executable, "-I", "-S", "-B", program(name).name]
    # Ignore relative entries and implicit current-directory search on Windows.
    for directory in os.get_exec_path():
        base = Path(directory)
        if not base.is_absolute() or directory.startswith(("\\\\", "//")):
            continue
        node = base / ("node.exe" if os.name == "nt" else "node")
        if node.is_file() and os.access(node, os.X_OK) and base.resolve() != Path.cwd():
            return [str(node), "--no-addons", program(name).name]
    raise AdapterError("adapter_unavailable")


def _identity(name: str, command: list[str]) -> str:
    """Keep an executable search path change from silently replacing the granted runtime."""
    executable = Path(command[0])
    runtime = hashlib.sha256()
    try:
        if not executable.is_file():
            raise AdapterError("adapter_unavailable")
        with executable.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                if stream.tell() > 256 * 1024 * 1024:
                    raise AdapterError("adapter_unavailable")
                runtime.update(chunk)
    except OSError:
        raise AdapterError("adapter_unavailable") from None
    fields = ["adapter/v2", name, _CATALOG[name][1], runtime.hexdigest(), *CAPABILITIES]
    return hashlib.sha256("\n".join(fields).encode()).hexdigest()


def _check(deadline, cancel):
    if cancel is not None and (cancel() if callable(cancel) else cancel.is_set()):
        raise AdapterError("cancelled")
    if time.monotonic() >= deadline:
        raise AdapterError("deadline")


def _exchange(command, scratch, payload, deadline, cancel):
    """Bound the pipe even if the peer stalls, floods output or closes stdout early."""
    env = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}
    _check(deadline, cancel)
    with subprocess.Popen(
        command,
        cwd=scratch,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        data = bytearray()

        def read():
            try:
                data.extend(process.stdout.read(_LIMIT + 1))
            except OSError:
                pass

        reader = threading.Thread(target=read)
        reader.start()
        try:
            delivered = False
            try:
                with process.stdin:
                    process.stdin.write(payload)
                delivered = True
            except BrokenPipeError:
                # An early exit can close stdin while its oversized reply is still in flight.
                # Drain the bounded reader and classify the protocol violation first.
                pass
            while reader.is_alive() or process.poll() is None:
                _check(deadline, cancel)
                if len(data) > _LIMIT:
                    raise AdapterError("adapter_protocol")
                if reader.is_alive():
                    reader.join(0.01)
                else:
                    time.sleep(0.01)
            _check(deadline, cancel)
            if len(data) > _LIMIT:
                raise AdapterError("adapter_protocol")
            if not delivered or process.returncode:
                raise AdapterError("adapter_failed")
            return bytes(data)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join()


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _reply(raw: bytes, request_id: str) -> list[dict]:
    if len(raw) > _LIMIT or not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise AdapterError("adapter_protocol")
    try:
        reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        facts = reply["facts"]
        expected = {
            "schema": "reply/v2",
            "id": request_id,
            "operation": "library.return",
            "capabilities": list(CAPABILITIES),
            "reset": reply["reset"],
            "facts": facts,
        }
        if reply != expected or not isinstance(facts, list) or len(facts) > 1:
            raise ValueError
        for fact in facts:
            value = fact["value"]
            if (
                type(value) is not int
                or not 0 <= value <= 2
                or fact != {"rule": "available", "type": "integer", "value": value}
            ):
                raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise AdapterError("adapter_protocol") from None
    if reply["reset"] != request_id:
        raise AdapterError("reset_failed")
    return facts


def run(
    root: Path,
    name: str,
    case: str,
    *,
    expected_digest: str | None = None,
    expected_identity: str | None = None,
    cancel=None,
    timeout: float = 5,
) -> list[dict]:
    """Start a fresh process from checked bytes. Never execute a checkout or supplied path."""
    if case not in CASES or type(timeout) not in (float, int) or not 0 < timeout <= 30:
        raise AdapterError("adapter_protocol")
    deadline = time.monotonic() + timeout
    _check(deadline, cancel)
    source = _source(name)
    if expected_digest is not None and expected_digest != _CATALOG[name][1]:
        raise AdapterError("adapter_changed")
    command = _command(name)
    pin = _identity(name, command)
    if expected_identity is not None and pin != expected_identity:
        raise AdapterError("adapter_changed")
    if not _authorized(root, name, pin):
        raise AdapterError("adapter_not_installed")
    request = {
        "schema": "adapter/v2",
        "id": secrets.token_hex(16),
        "operation": "library.return",
        "deadline_ms": time.time_ns() // 1_000_000 + int(timeout * 1000),
        "cancel": "terminate",
        "capabilities": list(CAPABILITIES),
        "case": case,
        "returns": ["north/17", "north/17"],
    }
    payload = (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode()
    try:
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            (scratch / program(name).name).write_bytes(source)
            if name == "node":
                (scratch / "returns.txt").write_bytes(
                    ("\n".join(request["returns"]) + "\n").encode()
                )
            raw = _exchange(command, scratch, payload, deadline, cancel)
    except OSError:
        raise AdapterError("adapter_failed") from None
    _check(deadline, cancel)
    if not _authorized(root, name, pin):
        raise AdapterError("adapter_not_installed")
    return _reply(raw, request["id"])
