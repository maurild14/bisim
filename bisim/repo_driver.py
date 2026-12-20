"""Bounded, launch-pinned stdio broker. Only an operator-installed driver runs locally."""

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import quote

from .rehearsal import canonical
from .repo_intake import tree_digest
from .repo_store import Denied, digest, load, require, uid

LIMIT = 1048576


def installed(release):
    file = Path(os.environ.get("BISIM_REPO_DRIVER", ""))
    require(
        file.is_absolute()
        and file.resolve(strict=True) == file
        and file.is_file()
        and file.stat().st_size <= LIMIT
        and hashlib.sha256(file.read_bytes()).hexdigest() == release
        and os.environ.get("BISIM_REPO_RELEASE") == release,
        "qualified_worker_required",
    )
    return file


class Wire:
    def __init__(self, proc, job, role, release, pin, cancel):
        self.proc = proc
        self.base = {
            "protocol": "driver/v1",
            "job": job,
            "side": role,
            "generation": uid(),
            "resource": pin,
            "release": release,
            "limit": LIMIT,
        }
        self.cancel = cancel
        self.dead = False

    def call(self, action, data=None):
        require(not self.dead, "worker_lost")
        if action not in ("stop", "dispose"):
            require(not self.cancel(), "cancelled")
        seconds = {"build": 900, "ready": 90}.get(action, 30)
        frame = dict(
            self.base,
            action=action,
            request_id=uid(),
            input_ref=uid(),
            deadline_ms=int(time.time() * 1000) + seconds * 1000,
        )
        payload = canonical(dict(frame, input=data or {}))
        require(len(payload) < LIMIT, "request_limit")
        done = threading.Event()
        issue = []

        def guard():
            while not done.wait(0.2):
                try:
                    if time.time() * 1000 >= frame["deadline_ms"]:
                        issue.append("deadline")
                    elif action not in ("stop", "dispose") and self.cancel():
                        issue.append("cancelled")
                    else:
                        continue
                except Exception:  # noqa: BLE001 - cancellation is mandatory if ownership is unknown
                    issue.append("lease_lost")
                self.proc.kill()
                return

        thread = threading.Thread(target=guard, daemon=True)
        thread.start()
        try:
            self.proc.stdin.write(payload + b"\n")
            self.proc.stdin.flush()
            raw = self.proc.stdout.readline(LIMIT + 1)
        finally:
            done.set()
            thread.join()
        if issue or not raw.endswith(b"\n") or len(raw) > LIMIT:
            self.dead = True
            raise Denied(issue[0] if issue else "worker_lost")
        try:
            reply = load(raw)
        except (TypeError, ValueError, RecursionError):
            raise Denied("invalid_reply") from None
        require(
            set(reply)
            == set(frame) | {"status", "receipt", "capabilities", "observed_refs", "gaps"}
            and all(reply[k] == v for k, v in frame.items()),
            "invalid_reply",
        )
        # Never propagate diagnostics, paths or arbitrary identifiers from the wire.
        if reply["status"] == "gap" and isinstance(reply["gaps"], list) and len(reply["gaps"]) == 1:
            reason = reply["gaps"][0]
            if reason in (
                "runsc_required",
                "desktop_isolation_required",
                "unsafe_image",
                "probe_failed",
                "local_socket_required",
                "browser_unavailable",
                "unsupported_channel",
                "pinned_image_required",
                "driver_unavailable",
                "deadline_exceeded",
                "lock_drift",
                "request_limit",
                "output_limit",
            ):
                raise Denied(reason)
            if reason == "worker_command_failed":
                raise Denied(action + "_failed")
        require(reply["status"] == "ok" and reply["gaps"] == [], "worker_gap")
        require(
            type(reply["observed_refs"]) is dict
            and type(reply["receipt"]) is str
            and 0 < len(reply["receipt"]) <= 256,
            "invalid_receipt",
        )
        if action == "build":
            require(re.fullmatch("[0-9a-f]{64}", reply["receipt"]), "invalid_artifact")
        return reply


@contextmanager
def connect(profile, role, pin, cancel, *, job=None):
    script = installed(profile["release"])
    job = job or uid()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in (
            "PATH",
            "SYSTEMROOT",
            "HOME",
            "USERPROFILE",
            "TEMP",
            "TMP",
            "LOCALAPPDATA",
            "APPDATA",
            "BISIM_OBSERVER_IMAGE",
            "BISIM_REPO_ISOLATION",
        )
    }
    with tempfile.TemporaryDirectory() as cwd:
        # Snapshot the installed script once. Cleanup runs those same bytes even
        # if an operator updates the installed driver during a long build.
        with script.open("rb") as stream:
            source = stream.read(LIMIT + 1)
        require(
            len(source) <= LIMIT and hashlib.sha256(source).hexdigest() == profile["release"],
            "release_drift",
        )
        local = Path(cwd) / "driver.py"
        local.write_bytes(source)
        command = [sys.executable, "-I", str(local)]
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            cwd=cwd,
        ) as proc:
            wire = Wire(proc, job, role, profile["release"], pin, cancel)
            completed = False
            try:
                yield wire
                completed = True
            finally:
                clean = False
                interrupted = False
                for action in ("stop", "dispose"):
                    try:
                        wire.call(action)
                        clean = action == "dispose"
                    except (ValueError, OSError, KeyError, TypeError):
                        interrupted = True
                try:
                    proc.stdin.close()
                except OSError:
                    interrupted = True
                try:
                    if proc.wait(timeout=3) != 0:
                        clean = False
                except subprocess.TimeoutExpired:
                    proc.kill()
                    clean = False
                if not clean:
                    try:
                        result = subprocess.run(
                            [*command, "--reclaim", job],
                            check=False,
                            cwd=cwd,
                            env=env,
                            timeout=30,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        require(result.returncode == 0, "cleanup_required")
                    except (OSError, subprocess.TimeoutExpired):
                        raise Denied("cleanup_required") from None
                if completed:
                    require(clean and not interrupted, "worker_shutdown_failed")


def describe(wire, info):
    caps = wire.call("describe", info)["capabilities"]
    require(
        type(caps) is dict
        and all(
            type(caps.get(k)) is list and all(type(v) is str for v in caps[k])
            for k in ("protocols", "channels", "effects")
        ),
        "invalid_capabilities",
    )
    require(
        "driver/v1" in caps["protocols"]
        and caps["reset"] == "fresh"
        and caps["isolation"] in ("desktop", "runsc")
        and caps["isolation"] == os.getenv("BISIM_REPO_ISOLATION", "runsc"),
        "isolation_unavailable",
    )
    require(
        set(info["channels"]) <= set(caps["channels"])
        and {r["kind"] for r in info["profile"]["readers"]} <= set(caps["effects"]),
        "unsupported_capability",
    )
    return caps


def doctor(result):
    result["worker"] = {}
    try:
        profile = result.get("profile")
        require(profile, "profile_required")
        installed(profile["release"])
        for role, side in (("R1", "source"), ("T", "target")):
            channels = sorted(
                {
                    step[side]["channel"]
                    for op in result.get("plan", {}).get("operations", [])
                    for case in op["cases"]
                    for step in case["steps"]
                }
            )
            with connect(profile, role, result["pins"][side] or "0" * 64, lambda: False) as wire:
                env = result["profile"][side]
                if any(r["kind"] == "postgres" for r in env["readers"]):
                    env = {**env, "readers": []}
                result["worker"][side] = describe(
                    wire, {"profile": env, "path": "", "channels": channels}
                )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result.update(
            blocking="qualified_worker",
            reason="worker_unavailable",
            next="Import both image pins and configure BISIM_REPO_DRIVER, BISIM_REPO_RELEASE and the isolated worker.",
        )
        if isinstance(exc, Denied) and str(exc) == "runsc_required":
            result.update(
                blocking="runsc",
                reason="runsc_required",
                next="Select a reviewed Linux worker with the runsc runtime.",
            )
        elif isinstance(exc, Denied):
            result["reason"] = str(exc)
        return result, 2
    result.update(reason="worker_ready", next="Review the operation scope.")
    return result, 0


def bind(binding, values):
    def replace(value):
        if type(value) is str:
            return re.sub(
                r"\{([a-z][a-z0-9_.-]*)\}", lambda m: quote(str(values[m[1]]), safe=""), value
            )
        if type(value) is list:
            return [replace(x) for x in value]
        if type(value) is dict:
            return {k: replace(v) for k, v in value.items()}
        return value

    return replace(binding)


def observe(profile, path, role, case, *, cancel, imported=None, learning=False, **kwargs):
    from .repo_evaluate import equal, pointer, project

    side = "source" if role in ("R1", "R2") else "target"
    env = profile[side]
    for file, expected in env["locks"].items():
        item = path / file
        require(
            item.is_file() and hashlib.sha256(item.read_bytes()).hexdigest() == expected,
            "lock_changed",
        )
    pin = tree_digest(path)
    info = {
        "profile": env,
        "path": str(path),
        "channels": sorted({step[side]["channel"] for step in case["steps"]}),
    }
    result = {"generation": None, "reset": None, "artifact": None, "facts": {}, "gaps": []}
    with ExitStack() as stack:
        cut = None
        if any(r["kind"] == "postgres" for r in env["readers"]):
            from .repo_database import generation, journal

            job = uid()
            try:
                peer, cut = stack.enter_context(
                    generation(job, role, env["readers"], imported, root=path)
                )
            except ValueError as exc:
                if str(exc) in {"schema_required", "invalid_schema", "unverified_generation"}:
                    raise Denied(str(exc)) from None
                raise
            info.update(database=peer, profile={**env, "readers": []})
            wire = stack.enter_context(connect(profile, role, pin, cancel, job=job))
        else:
            wire = stack.enter_context(connect(profile, role, pin, cancel))
        result["generation"] = wire.base["generation"]
        describe(wire, info)
        wire.call("provision", info)
        for action in ("build", "start", "ready", "reset", "seed"):
            receipt = wire.call(action)["receipt"]
            if action == "build":
                result["artifact"] = receipt
            if action == "reset":
                result["reset"] = digest([wire.base, receipt, case["id"]])
        before = wire.call("observe_before")["observed_refs"]
        if cut:
            before = cut.read()
        if before.pop("__split_cut__", False):
            result["gaps"].append("inconsistent_cut")
        captures = {}
        try:
            for step in case["steps"]:
                if cancel():
                    raise Denied("cancelled")
                row = result["facts"][step["id"]] = {"before": before}
                if not learning:
                    for rule in case.get("rules", []):
                        if rule["at"] == "before" and rule["step"] == step["id"]:
                            method = rule.get("normalize", "strict")
                            require(
                                equal(
                                    project(pointer(before, rule["path"]), method),
                                    project(rule["expected"], method),
                                ),
                                "invalid_starting_state",
                            )
                    require(
                        not result["gaps"] and not (cut and len(cut.history) == 1 and cut.seen),
                        "invalid_starting_state",
                    )
                row["response"] = wire.call("invoke", bind(step[side], captures))["observed_refs"]
                row["event"] = wire.call("await_completion")["observed_refs"]
                before = row["commit"] = wire.call("observe_after")["observed_refs"]
                if cut:
                    before = row["commit"] = cut.read()
                if before.pop("__split_cut__", False):
                    result["gaps"].append("inconsistent_cut")
                for name, location in step["capture"].items():
                    value = pointer(row["response"], location)
                    require(type(value) in (int, str) and name not in captures, "invalid_capture")
                    captures[name] = value
            wire.call("collect")
        except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
            result["gaps"].append(str(exc) if isinstance(exc, Denied) else "observation_failed")
        if cut:
            result["journal"] = journal(cut)
    require(tree_digest(path) == pin, "tree_changed")
    return result
