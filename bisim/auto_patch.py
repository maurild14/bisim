"""Structured patches for the web-app profile: derive, validate externally, apply atomically."""

import fnmatch
import hashlib
import os
import re
import secrets
import shutil
import stat
import unicodedata
from pathlib import Path

from . import auto_agents_workspace as workspace
from . import repo_intake
from .repo_store import Denied, require

LIMITS = {"files": 128, "bytes": 524288, "file": 131072}
SCHEMA = "patch/v1"
ASSETS = (".js", ".svg", ".txt", ".json")
SERVICE_FILES = {"requirements.txt", "bisim-pilot.json"}
CONTROLLER = {"evidence", "hidden", ".bisim"}
RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.IGNORECASE)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def kind(path: str) -> str:
    """Classify a destination path or refuse it."""
    lower = path.casefold()
    if lower == "schema.sql" or (lower.startswith("migrations/") and lower.endswith(".sql")):
        return "schema"
    if lower.startswith("templates/") and lower.endswith((".html", ".jinja")):
        return "markup"
    if lower.startswith("static/") and lower.endswith(".css"):
        return "style"
    if lower.startswith("static/") and lower.endswith(ASSETS):
        return "asset"
    if lower.endswith(".py") or lower in SERVICE_FILES or lower.startswith("tests/"):
        return "service"
    if lower.endswith((".md", ".txt")) and (lower.startswith("docs/") or "/" not in lower):
        return "docs"
    raise Denied("path_out_of_scope")


def _kind(path):
    try:
        return kind(path)
    except Denied:
        return None


def _controller(path):
    parts = [p.casefold() for p in str(path).split("/")]
    return (
        any(p in CONTROLLER or "receipt" in p for p in parts)
        or bool(workspace.INSTRUCTIONS.search(str(path)))
        or bool(repo_intake._exclude(str(path)))
    )


def _alias(path):
    """Reject names that could address another file or hide from review."""
    try:
        repo_intake.safe_path(path)
    except ValueError:
        raise Denied("unsafe_alias") from None
    parts = path.split("/")
    require(
        not any(p.startswith(".") or RESERVED.fullmatch(p) for p in parts)
        and not path.startswith("/")
        and unicodedata.normalize("NFC", path) == path,
        "unsafe_alias",
    )


def derive(before: dict, after: dict, base: str) -> dict:
    """Compare two trees of bytes. Content stays with the caller, never in the record."""
    edits = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        gone = new is None
        edits.append(
            {
                "path": path,
                "op": "delete" if gone else "write",
                "kind": _kind(path),
                "preimage": None if old is None else sha(old),
                "sha256": None if gone else sha(new),
                "size": 0 if gone else len(new),
            }
        )
    return {"schema": SCHEMA, "base": base, "edits": edits}


def _stale(patch, base_index, current_base):
    require(patch.get("base") == current_base, "stale_patch")
    for edit in patch["edits"]:
        require(edit.get("preimage") == base_index.get(edit.get("path")), "stale_patch")


def _content(edit, files_after, limits):
    data = files_after.get(edit["path"])
    require(isinstance(data, bytes), "invalid_content")
    require(len(data) <= limits["file"], "patch_too_large")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Denied("invalid_content") from None
    require("\0" not in text, "invalid_content")
    require(not re.search(workspace.DENY, edit["path"] + "\n" + text), "hidden_evidence")
    require(edit.get("sha256") == sha(data) and edit.get("size") == len(data), "invalid_content")
    return len(data)


def validate(patch, files_after, *, base_index, current_base, scope, limits=LIMITS):
    """Return the validated edits or raise Denied with one fixed code."""
    require(isinstance(patch, dict) and patch.get("schema") == SCHEMA, "invalid_patch")
    edits = patch.get("edits")
    require(isinstance(edits, list) and all(isinstance(e, dict) for e in edits), "invalid_patch")
    require(len(edits) <= limits["files"], "patch_too_large")
    _stale(patch, base_index, current_base)
    folded = {p.casefold(): p for p in base_index}
    seen, total = {}, 0
    for edit in edits:
        path = edit.get("path")
        require(isinstance(path, str), "unsafe_alias")
        require(not _controller(path), "hidden_evidence")
        _alias(path)
        key = path.casefold()
        require(seen.setdefault(key, path) == path, "unsafe_alias")
        require(folded.get(key, path) == path, "unsafe_alias")
        require(edit.get("op") in ("write", "delete"), "invalid_patch")
        found = kind(path)
        globs = scope.get("paths", [])
        require(
            found in scope.get("kinds", ()) and any(fnmatch.fnmatchcase(path, g) for g in globs),
            "path_out_of_scope",
        )
        if edit["op"] == "delete":
            require(path in scope.get("deletions", ()), "deletion_not_authorized")
            continue
        total += _content(edit, files_after, limits)
        require(total <= limits["bytes"], "patch_too_large")
    return edits


def index(project: Path) -> dict:
    """Hash every regular file. Links of any kind are refused, never followed."""
    result = {}
    for directory, dirs, names in os.walk(project):
        for name in dirs + names:
            path = Path(directory, name)
            mode = path.lstat().st_mode
            require(not stat.S_ISLNK(mode), "unsafe_alias")
            if stat.S_ISREG(mode):
                result[path.relative_to(project).as_posix()] = sha(path.read_bytes())
    return result


def _write(stage, edits, files_after):
    for edit in edits:
        target = stage.joinpath(*edit["path"].split("/"))
        walk = stage
        for part in edit["path"].split("/"):
            walk = walk / part
            require(not walk.is_symlink(), "unsafe_alias")
        if edit["op"] == "delete":
            target.unlink(missing_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files_after[edit["path"]])


def apply(project: Path, patch, files_after, *, expected_base: str) -> str:
    """Compare and swap. A concurrent change to the project is refused, not merged."""
    require(patch.get("base") == expected_base, "stale_patch")
    require(repo_intake.tree_digest(project) == expected_base, "stale_patch")
    token = secrets.token_hex(8)
    stage = project.parent / f".{project.name}.stage-{token}"
    old = project.parent / f".{project.name}.old-{token}"
    try:
        shutil.copytree(project, stage, symlinks=True)
        _write(stage, patch["edits"], files_after)
        result = repo_intake.tree_digest(stage)
        require(repo_intake.tree_digest(project) == expected_base, "stale_patch")
        project.rename(old)
        stage.rename(project)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    return result


def integrate(project: Path, items, *, scope, limits=LIMITS) -> str:
    """Apply slice patches in order. Patches on one base must touch disjoint files."""
    require(items, "invalid_patch")
    current = repo_intake.tree_digest(project)
    first = items[0][0].get("base")
    require(first == current, "stale_patch")
    touched = set()
    for patch, files_after in items:
        paths = {e["path"] for e in patch.get("edits", [])}
        if patch.get("base") != current:
            require(patch.get("base") == first, "stale_patch")
            require(not paths & touched, "overlapping_patch")
            patch = {**patch, "base": current}
        validate(
            patch,
            files_after,
            base_index=index(project),
            current_base=current,
            scope=scope,
            limits=limits,
        )
        current = apply(project, patch, files_after, expected_base=current)
        touched |= paths
    return current
