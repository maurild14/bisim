"""Private project settings, immutable run plans and isolated worker entry."""

import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import __version__
from .checkout import CONTRACT, DEFAULT_STORE, FLASK_STORE, STEPS
from .coordinator import FLOWS, execute
from .registry import Registry
from .sandbox import Sandbox
from .source import ConfigurationError, snapshot


def private_directory(root: Path, *, create: bool = True) -> Path:
    key = hashlib.sha256(os.fsencode(os.path.normcase(root))).hexdigest()
    return state_directory(key, [root], create=create)


def state_directory(key: str, roots: list[Path], *, create: bool = True) -> Path:
    """Separate namespaces share the same private-directory policy."""
    if not key or not key.isascii() or not key.replace("-", "").isalnum():
        raise ConfigurationError("Invalid state namespace.")
    default = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_STATE_HOME")
    base = Path(default) if default else Path.home() / ".local" / "state"
    home = Path(os.environ.get("BISIM_STATE_HOME", base / "bisim"))
    if not home.is_absolute() or any(
        (home / key).resolve().is_relative_to(root) or home.resolve().is_relative_to(root)
        for root in roots
    ):
        raise ConfigurationError("Use a private state directory outside the project.")
    directory = home / key
    for path in (home, directory):
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.exists() and not path.is_symlink():
            continue
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or path.resolve() != path:
            raise ConfigurationError("Use a private directory without links.")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ConfigurationError("Restrict the state directory to the current user.")
    return directory


def read_settings(path: Path) -> dict:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
            raise ValueError
        settings = json.loads(path.read_bytes())
        if type(settings) is not dict:
            raise ValueError
        return settings
    except (OSError, ValueError, RecursionError):
        raise ConfigurationError("Expected a small, valid JSON file.") from None


def import_flow(path: Path) -> str:
    data = read_settings(path)
    flow = data.get("flow")
    if flow not in FLOWS or data != {"contract": CONTRACT, "flow": flow, "steps": STEPS}:
        raise ConfigurationError("Use a checkout/v1 flow with the supported actions in order.")
    return flow


def save_settings(target: Path, settings: dict) -> None:
    if target.exists() and read_settings(target) == settings:
        return
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        path = Path(stream.name)
        stream.write(json.dumps(settings, sort_keys=True).encode())
    try:
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)


def save_profile(directory: Path, settings: dict) -> None:
    save_settings(directory / "project.json", settings)


def defaults(directory: Path) -> dict:
    path = directory / "project.json"
    if not path.exists():
        return {"folder": DEFAULT_STORE, "reference": None, "candidate": "HEAD"}
    data = read_settings(path)
    expected = {"folder", "reference", "candidate"}
    if data.get("candidate_folder") == FLASK_STORE:
        expected.add("candidate_folder")
    if set(data) != expected or not all(type(x) is str for x in data.values()):
        raise ConfigurationError("Invalid profile. Initialize the project again.")
    return data


def resolve(root: Path, config: dict, *, worktree: bool = False, capture: bool = False) -> dict:
    if not config["reference"]:
        raise ConfigurationError("Select --reference or save a profile with init --write.")
    folder = config["folder"]
    sources = {"reference": snapshot(root, config["reference"], folder)}
    if not capture:
        sources["candidate"] = snapshot(
            root, config["candidate"], config.get("candidate_folder", folder), worktree=worktree
        )
        if "candidate_folder" in config and sources["candidate"].router != "flask":
            raise ConfigurationError("Expected the Python / Flask candidate.")
    return sources


def make_plan(sources, folder, mode, flows, missing, runtime, *, candidate_folder=None) -> dict:
    return {
        "contract": CONTRACT,
        "engine": __version__,
        "mode": mode,
        "folder": folder,
        **(
            {"candidate_folder": candidate_folder}
            if candidate_folder and candidate_folder != folder and "candidate" in sources
            else {}
        ),
        "flows": list(flows),
        "steps": STEPS,
        "runtime": runtime,
        **{side: store.descriptor(side not in missing) for side, store in sources.items()},
    }


def restore(root: Path, plan: dict, candidate: str | None = None) -> tuple[dict, dict]:
    """Never silently substitute a new revision or changed working copy."""
    config = {
        "folder": plan["folder"],
        **({"candidate_folder": plan["candidate_folder"]} if "candidate_folder" in plan else {}),
        "reference": plan["reference"]["revision"],
        "candidate": candidate or plan.get("candidate", {}).get("revision", "HEAD"),
    }
    use_copy = candidate is None and config["candidate"].startswith("worktree:")
    stores = resolve(root, config, worktree=use_copy, capture=plan["mode"] == "capture")
    for side, store in stores.items():
        if side == "candidate" and candidate is not None:
            continue
        if store.digest != plan[side]["sha256"]:
            raise ConfigurationError("The selected snapshot changed. Register a new comparison.")
    return stores, config


def work(root: Path, run_id: str) -> None:
    registry = Registry(private_directory(root))
    row = registry.get(run_id)
    if row["state"] != "queued":
        return
    try:
        plan = row["plan"]
        if plan["mode"] == "migration":
            from .migration import restore_migration

            stores = restore_migration(root, registry, row)
        else:
            stores, _ = restore(root, plan)
        runner = Sandbox(lambda: registry.cancelled(run_id))
        if plan["engine"] != __version__ or runner.diagnose() != plan["runtime"]:
            raise ConfigurationError("Runtime changed while waiting.")
        execute(registry, run_id, stores, runner)
    except (OSError, ConfigurationError):
        registry.finish(run_id, {"verdict": "inconclusive", "reason": "setup_changed"}, 3)


if __name__ == "__main__":
    work(Path(sys.argv[1]), sys.argv[2])
