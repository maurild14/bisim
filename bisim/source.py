"""Resolve an immutable, bounded store snapshot without checking it out."""

import hashlib
import io
import os
import re
import subprocess
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

# Only these pilot adapters are supported. Never pass repository config,
# credentials, install hooks, archives, or symlinks into a runtime.
_SHARED = {"lib/catalog.js", "lib/checkout.js", "lib/orders.js"}
_LAYOUTS = {
    "pages": _SHARED | {"pages/index.js", "pages/api/orders.js"},
    "app": _SHARED | {"app/layout.js", "app/page.js", "app/api/orders/route.js"},
    "flask": {"checkout.py", "templates/checkout.html"},
}
_ALLOWED_FILES = frozenset().union(*_LAYOUTS.values())
_LIMIT = 256 * 1024


class ConfigurationError(Exception):
    """A configuration problem with a sanitized, actionable description."""


def _git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", *args],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ConfigurationError(
            "Check the Git checkout, store path and revision. Use a full clone for the pilot."
        ) from None


def project_root(start: Path) -> Path:
    return Path(os.fsdecode(_git(start, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()


def _layout(files: set[str]) -> str:
    for name, expected in _LAYOUTS.items():
        if files == expected:
            return name
    raise ConfigurationError("Expected exactly the supported Pages, App or Flask checkout files.")


def _worktree(root: Path, folder: str) -> dict[str, bytes]:
    directory = root / folder
    if not directory.resolve().is_relative_to(root) or directory.resolve() != directory:
        raise ConfigurationError("The store must be a real directory inside the project.")
    data = {}
    for path in directory.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ConfigurationError("Store links are not allowed.")
        if path.is_dir():
            continue
        name = path.relative_to(directory).as_posix()
        if (
            name not in _ALLOWED_FILES
            or not path.is_file()
            or path.stat().st_nlink != 1
            or path.stat().st_size > _LIMIT
        ):
            raise ConfigurationError("Unexpected, shared or oversized file in the store.")
        data[name] = path.read_bytes()
    return data


def _committed(root: Path, folder: str, commit: str) -> dict[str, bytes]:
    tree = _git(root, "ls-tree", "-rlz", f"{commit}:{folder}")
    entries = {}
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid, size = header.split()
        if mode not in {b"100644", b"100755"} or kind != b"blob" or int(size) > _LIMIT:
            raise ConfigurationError("Store sources must be small regular files.")
        entries[os.fsdecode(name)] = oid.decode("ascii")
    _layout(set(entries))
    return {name: _git(root, "cat-file", "blob", oid) for name, oid in entries.items()}


@dataclass(frozen=True)
class Snapshot:
    revision: str
    router: str
    digest: str
    archive: bytes = field(repr=False)

    def files(self) -> dict[str, bytes]:
        """Read the verifier's own canonical archive without extracting any paths."""
        with tarfile.open(fileobj=io.BytesIO(self.archive)) as archive:
            return {item.name: archive.extractfile(item).read() for item in archive}

    @property
    def save_action(self) -> str:
        return {"pages": "Save", "app": "Confirm purchase", "flask": "Place order"}[self.router]

    def descriptor(self, reader: bool) -> dict:
        flask = self.router == "flask"
        framework = "Flask" if flask else "Next.js"
        start = "python3 -I -B checkout.py" if flask else "next dev --webpack"
        return {
            "revision": self.revision,
            "router": self.router,
            "sha256": self.digest,
            "reader": "sqlite" if reader else None,
            "actions": {"review": "Review order", "back": "Back", "save": self.save_action},
            "lifecycle": {
                "prepare": f"copy verified source into the isolated {framework} runtime",
                "start": f"{start} on loopback",
                "ready": "HTTP GET / succeeds",
                "reset": "fresh SQLite volume",
                "stop": "remove both containers and the volume",
            },
        }


def snapshot(root: Path, revision: str, folder: str, *, worktree: bool = False) -> Snapshot:
    """Freeze only a supported store layout, with no Git filters or host paths."""
    if not re.fullmatch(r"[\w-]+(?:/[\w-]+)*", folder, re.ASCII):
        raise ConfigurationError("Use a relative store directory inside this project.")
    if worktree:
        try:
            files = _worktree(root, folder)
        except (OSError, RuntimeError):
            raise ConfigurationError("Cannot safely read the working copy.") from None
    else:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./~^-]{0,199}", revision):
            raise ConfigurationError("Supply a commit, branch or tag for each revision.")
        revision = (
            _git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
            .decode("ascii")
            .strip()
        )
        files = _committed(root, folder, revision)
    return freeze(files, None if worktree else revision)


def freeze(files: dict[str, bytes], revision: str | None = None) -> Snapshot:
    """Create an immutable checkout, including an in-memory candidate overlay."""
    router = _layout(set(files))
    if any(len(data) > _LIMIT for data in files.values()):
        raise ConfigurationError("Store sources must be small regular files.")
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w") as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    archive = content.getvalue()
    digest = hashlib.sha256(archive).hexdigest()
    return Snapshot(revision or "worktree:" + digest, router, digest, archive)
