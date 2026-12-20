"""Passive repository broker. No checkout, project imports, hook execution or nested fetches."""

from __future__ import annotations

import hashlib
import http.client
import io
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import unicodedata
import urllib.request
import zipfile
import zlib
from contextlib import nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from . import inventory, repo_detect
from .rehearsal import canonical

MIB = 1024 * 1024
LIMITS = {
    "entries": 50000,
    "depth": 40,
    "bytes": 256 * MIB,
    "download": 64 * MIB,
    "file": 32 * MIB,
    "parse": inventory.FILE_BYTES,
    "metadata": 16 * MIB,
    # Pilot bounds. Each trips separately and is reported as a truncation, never a silent cut.
    "pilot_files": 10000,
    "pilot_bytes": 50 * MIB,
    "seconds": 120,
    "services": 4,
    "redirects": 3,
}
ARCHIVE_HOSTS = ("api.github.com", "codeload.github.com")
GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9_-]{1,100})/([A-Za-z0-9_.-]{1,104})/?")
GITHUB_SELECTION = re.compile(
    r"(https://github\.com/[^/?#]{1,100}/[^/?#]{1,104})/(tree|commit)/([^?#]{1,4096})"
)
SHA1 = re.compile("[0-9a-f]{40}")
GENERATED = inventory.SKIP - {"vendor", "third_party", "third-party", ".git"}
SECRETS = {".npmrc", ".netrc", ".pypirc", ".env", ".secrets", ".aws", ".ssh", ".bisim"}
RESERVED = re.compile(
    r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]|conin\$|conout\$)(?:\..*)?", re.IGNORECASE
)


class _Refusal(ValueError):
    """Only broker-owned reason codes cross the public boundary."""


def safe_path(value: str) -> str:
    """Validate, never repair an archive or proposal name. Use forward slashes everywhere."""
    if type(value) is not str or not 0 < len(value) <= 1024:
        raise _Refusal("unsafe_path")
    parts = value.split("/")
    if len(parts) > LIMITS["depth"]:
        raise _Refusal("select_smaller_component")
    for name in parts:
        if (
            not name
            or name.endswith((" ", "."))
            or len(name) > 255
            or re.search(r'[\\:*?"<>|\x00-\x1f\x7f\ud800-\udfff]', name)
            or RESERVED.fullmatch(name)
            or name.casefold() in {".git", ".hg", ".svn", "git~1", ".git~1"}
            or unicodedata.normalize("NFC", name) != name
        ):
            raise _Refusal("unsafe_path")
    return value


def _exclude(path):
    for part in path.casefold().split("/"):
        if (
            part in SECRETS
            or (part.startswith(".env.") and part != ".env.example")
            or part.endswith(
                (".pem", ".key", ".p12", ".pfx", ".kdbx", ".sqlite", ".sqlite3", ".db")
            )
            or (part.startswith(("credentials", "secrets")) and part.endswith(".json"))
        ):
            return "private_file"
    return None


def physical_mode(info):
    """Windows synthesizes execute bits from suffixes, independently of Git."""
    return "100755" if os.name != "nt" and info.st_mode & 0o111 else "100644"


def _digest(records):
    digest = hashlib.sha256()
    for record in records:
        digest.update(canonical(record) + b"\n")
    return digest.hexdigest()


def _hash_files(files):
    return _digest([f["path"], f["mode"], f["size"], f["sha256"]] for f in files)


class _Tree:
    """Hash while copying, and keep declared omissions distinct from the materialized tree."""

    def __init__(self, dest, limited=False):
        self.dest = dest
        self.limited = limited
        self.started = time.monotonic()
        self.written = 0
        self.tripped = None
        self.rows = {}
        self.omitted = []
        self.total = 0
        self.gaps = set()
        self.seen = set()

    def claim(self, name):
        key = safe_path(name).casefold()
        if key in self.seen:
            raise _Refusal("path_collision")
        self.seen.add(key)
        if len(self.seen) > LIMITS["entries"]:
            raise _Refusal("select_smaller_component")

    def omit(self, path, reason, oid=None):
        self.omitted.append({"path": path, "reason": reason, "revision": oid})
        if reason not in ("git_metadata", "generated"):
            self.gaps.add(reason)

    def _trip(self, size):
        """Name the first pilot limit that tripped. Later files stay omitted, in order."""
        if self.limited and not self.tripped:
            if len(self.rows) >= LIMITS["pilot_files"]:
                self.tripped = "truncated_files"
            elif self.written + size > LIMITS["pilot_bytes"]:
                self.tripped = "truncated_bytes"
            elif time.monotonic() - self.started > LIMITS["seconds"]:
                self.tripped = "truncated_time"
        return self.tripped

    def write(self, name, stream, size, mode, oid=None):
        if size < 0 or size > LIMITS["file"] or self.total + size > LIMITS["bytes"]:
            raise _Refusal("select_smaller_component")
        if reason := self._trip(size):
            self.omit(name, reason, oid)
            return
        self.total += size
        self.written += size
        if name.rsplit("/", 1)[-1] == ".gitmodules":
            self.omit(name, "submodule", oid)
        if self.dest:
            path = self.dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            sink = path.open("xb")
        else:
            sink = nullcontext()
        digest = hashlib.sha256()
        git = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
        with sink as out:
            left = size
            while left:
                data = stream.read(min(left, MIB))
                if not data:
                    raise _Refusal("incomplete_file")
                if left == size and data.startswith(b"version https://git-lfs.github.com/spec/v1"):
                    self.omit(name, "lfs", oid)
                if out:
                    out.write(data)
                digest.update(data)
                git.update(data)
                left -= len(data)
            if stream.read(1) or (oid and git.hexdigest() != oid):
                raise _Refusal("pin_mismatch")
        if self.dest and os.name == "posix":
            path.chmod(0o700 if mode == "100755" else 0o600)
        self.rows[name] = {"path": name, "mode": mode, "size": size, "sha256": digest.hexdigest()}

    def files(self):
        return [self.rows[name] for name in sorted(self.rows)]


def _scan(root, tree, *, importing=False):
    pending = [root]
    while pending:
        current = pending.pop()
        if inventory._link(current.lstat()) or not current.is_dir():
            raise _Refusal("unsafe_directory")
        with os.scandir(current) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                file = Path(entry.path)
                rel = file.relative_to(root).as_posix()
                if importing and entry.name.casefold() == ".git" and current == root:
                    tree.omit(rel, "git_metadata")
                    continue
                tree.claim(rel)
                info = file.lstat()
                if inventory._link(info):
                    raise _Refusal("unsafe_link")
                if importing and _exclude(rel):
                    tree.omit(rel, "private_file")
                elif stat.S_ISDIR(info.st_mode):
                    if importing and os.path.lexists(file / ".git"):
                        tree.omit(rel, "submodule")
                    elif importing and entry.name.casefold() in GENERATED:
                        tree.omit(rel, "generated")
                    else:
                        pending.append(file)
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise _Refusal("unsafe_file")
                else:
                    with file.open("rb") as stream:
                        if not os.path.samestat(info, os.fstat(stream.fileno())):
                            raise _Refusal("input_changed")
                        tree.write(rel, stream, info.st_size, physical_mode(info))
                        if file.lstat().st_mtime_ns != info.st_mtime_ns:
                            raise _Refusal("input_changed")


def tree_digest(path: Path) -> str:
    """Hash all files including new and generated files. Never apply intake exclusions here."""
    try:
        tree = _Tree(None)
        _scan(inventory._local_path(os.fspath(path)), tree)
        return _hash_files(tree.files())
    except _Refusal:
        raise
    except (ValueError, TypeError, OSError):
        raise _Refusal("unsafe_tree") from None


def _tracked(root):
    """Read only the worktree index, never its configuration or redirect to another gitdir."""
    git = root / ".git"
    try:
        info = git.lstat()
        if inventory._link(info) or not stat.S_ISDIR(info.st_mode):
            return None
        index = git / "index"
        info = index.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or inventory._link(info)
            or info.st_nlink != 1
            or info.st_size > LIMITS["metadata"]
        ):
            return None
        with index.open("rb") as stream:
            data = stream.read(LIMITS["metadata"] + 1)
        magic, version, count = struct.unpack_from(">4sII", data)
        if (
            magic != b"DIRC"
            or version not in (2, 3)
            or count > LIMITS["entries"]
            or hashlib.sha1(data[:-20], usedforsecurity=False).digest() != data[-20:]
        ):
            return None
        pos = 12
        names = set()
        for _ in range(count):
            start = pos + 62 + (2 if data[pos + 60] & 64 else 0)
            end = data.index(0, start)
            names.add(data[start:end].decode())
            pos += ((end - pos) // 8 + 1) * 8
        return names
    except (ValueError, OSError, IndexError, struct.error):
        return None


def _select(name, component):
    if component == ".":
        return name
    if name.startswith(component + "/"):
        return name[len(component) + 1 :]
    return None


def _admit(tree, path, mode, oid):
    tree.claim(path)
    if not SHA1.fullmatch(oid):
        raise _Refusal("invalid_object")
    if mode in ("040000", "40000"):
        return False
    if mode in ("160000", "120000"):
        tree.omit(path, "submodule" if mode == "160000" else "symlink", oid)
    elif mode not in ("100644", "100755"):
        raise _Refusal("unsupported_mode")
    elif _exclude(path):
        tree.omit(path, "private_file", oid)
    else:
        return True
    return False


def _commit(root, ref, component, tree):
    if not SHA1.fullmatch(ref):
        raise _Refusal("local_full_commit_required")
    objects = inventory._object_store(root)
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "HEAD").write_bytes(b"ref: refs/heads/main\n")
        Path(directory, "refs").mkdir()
        (commit,) = inventory._batch(
            directory, objects, [ref.encode()], b"commit", inventory.FILE_BYTES
        )
        root_id = re.match(rb"tree ([a-f0-9]{40})\n", commit)[1]
        pending = [("", root_id)]
        budget = LIMITS["metadata"]
        blobs = []
        depth = 0
        while pending:
            depth += 1
            if depth > LIMITS["depth"] + 1:
                raise _Refusal("select_smaller_component")
            level, pending = pending, []
            data = inventory._batch(directory, objects, [oid for _, oid in level], b"tree", budget)
            for (prefix, _), body in zip(level, data, strict=True):
                budget -= len(body)
                offset = 0
                while offset < len(body):
                    end = body.index(0, offset)
                    mode, segment = body[offset:end].decode().split(" ", 1)
                    if "/" in segment:
                        raise _Refusal("unsafe_path")
                    name = prefix + safe_path(segment)
                    oid = body[end + 1 : end + 21].hex()
                    offset = end + 21
                    path = _select(name, component)
                    if path and _admit(tree, path, mode, oid):
                        blobs.append((path, mode, oid.encode()))
                    if mode == "40000" and (
                        path or name == component or component.startswith(name + "/")
                    ):
                        pending.append((name + "/", oid.encode()))
        for i in range(0, len(blobs), 128):
            group = blobs[i : i + 128]
            contents = inventory._batch(
                directory,
                objects,
                [oid for _, _, oid in group],
                b"blob",
                LIMITS["bytes"] - tree.total,
                max_blob=LIMITS["file"],
            )
            for (path, mode, _), body in zip(group, contents, strict=True):
                tree.write(path, io.BytesIO(body), len(body), mode)


class _Redirect(urllib.request.HTTPRedirectHandler):
    max_redirections = LIMITS["redirects"]

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in ARCHIVE_HOSTS:
            raise _Refusal("unapproved_redirect")
        return urllib.request.Request(newurl, headers={"User-Agent": "Bisim-Intake"})


# A managed worker sets one short-lived, repository-scoped installation token per job.
TOKEN = ContextVar("github_installation_token", default=None)


def _get(url, limit):
    # Deliberately do not inherit proxy credentials, auth handlers or browser cookies.
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirect)
    request = urllib.request.Request(url, headers={"User-Agent": "Bisim-Intake"})
    if (token := TOKEN.get()) and urlsplit(url).netloc in ARCHIVE_HOSTS:
        # Redirects build a new request, so this header never follows one.
        request.add_unredirected_header("Authorization", "Bearer " + token)
    deadline = time.monotonic() + 90
    try:
        with client.open(request, timeout=20) as response:
            data = bytearray()
            while block := response.read(min(MIB, limit + 1 - len(data))):
                data.extend(block)
                if len(data) > limit or time.monotonic() > deadline:
                    raise _Refusal("download_limit")
            return bytes(data)
    except OSError:
        raise _Refusal("github_unavailable") from None


def omitted_blob(item, snapshot, limit=16 * MIB) -> bytes:
    """One declared omission of a public snapshot, checked against its recorded object id.

    The caller reads it in a disposable folder. It never joins the snapshot."""
    if snapshot["origin"] != "github" or not SHA1.fullmatch(item.get("revision") or ""):
        raise _Refusal("omission_unavailable")
    prefix = "" if snapshot["component"] == "." else snapshot["component"] + "/"
    data = _get(
        "https://raw.githubusercontent.com/"
        + quote(f"{snapshot['project']}/{snapshot['revision']}/{prefix}{item['path']}"),
        limit,
    )
    git = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False)
    if git.hexdigest() != item["revision"]:
        raise _Refusal("pin_mismatch")
    return data


def _metadata(url):
    return inventory._json(_get(url, LIMITS["metadata"]).decode("utf8"))


def _listing(api, revision, component):
    """Never treat a partial recursive response as an authoritative directory."""
    endpoint = api + "/git/trees/"
    manifest = _metadata(endpoint + revision + "?recursive=1")
    if manifest["truncated"] is False and len(manifest["tree"]) <= LIMITS["entries"]:
        yield from manifest["tree"]
        return
    if manifest["truncated"] is not True:
        raise _Refusal("incomplete_git_tree")
    pending = [("", revision)]
    remaining = LIMITS["metadata"]
    until = time.monotonic() + 90
    for _ in range(32):
        if not pending:
            return
        if time.monotonic() >= until or remaining <= 0:
            raise _Refusal("select_smaller_component")
        prefix, oid = pending.pop()
        raw = _get(endpoint + oid, remaining)
        remaining -= len(raw)
        page = inventory._json(raw.decode("utf8"))
        if page["truncated"] is not False:
            raise _Refusal("incomplete_git_tree")
        for entry in page["tree"]:
            if "/" in entry["path"] or not SHA1.fullmatch(entry["sha"]):
                raise _Refusal("invalid_object")
            name = safe_path(prefix + entry["path"])
            if entry["mode"] == "040000" and (
                component == "."
                or name == component
                or component.startswith(name + "/")
                or name.startswith(component + "/")
            ):
                pending.append((name + "/", entry["sha"]))
            yield {**entry, "path": name}
    if pending:
        raise _Refusal("select_smaller_component")


def _github(repo, ref, component, tree):
    api = f"https://api.github.com/repos/{repo}"
    revision = _metadata(api + "/commits/" + quote(ref, safe=""))["sha"]
    if not SHA1.fullmatch(revision) or (SHA1.fullmatch(ref) and ref != revision):
        raise _Refusal("pin_mismatch")
    expected = {}
    for entry in _listing(api, revision, component):
        path = _select(entry["path"], component)
        if path and _admit(tree, path, entry["mode"], entry["sha"]):
            expected[path] = entry
    data = _get(f"https://codeload.github.com/{repo}/zip/{revision}", LIMITS["download"])
    # Bound the central directory before zipfile instantiates member records.
    end = data.rfind(b"PK\x05\x06")
    if (
        end < 0
        or end + 22 > len(data)
        or int.from_bytes(data[end + 10 : end + 12], "little") > LIMITS["entries"] + 1
        or int.from_bytes(data[end + 12 : end + 16], "little") > LIMITS["metadata"]
        or end + 22 + int.from_bytes(data[end + 20 : end + 22], "little") != len(data)
        or data[max(0, end - 20) : end - 16] == b"PK\x06\x07"
    ):
        raise _Refusal("archive_limit")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        seen = set()
        prefix = None
        total = 0
        for member in archive.infolist():
            total += member.file_size
            if (
                total > LIMITS["bytes"]
                or member.file_size > LIMITS["file"]
                or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                raise _Refusal("archive_limit")
            folder, sep, entry = member.orig_filename.partition("/")
            if prefix is None:
                prefix = safe_path(folder)
            if prefix != folder or not sep or member.orig_filename != member.filename:
                raise _Refusal("unsafe_path")
            # GitHub names the archive root after the commit. A different one is another input.
            if not folder.endswith("-" + revision):
                raise _Refusal("pin_mismatch")
            if not entry:
                continue
            name = safe_path(entry.removesuffix("/"))
            if name.casefold() in seen:
                raise _Refusal("path_collision")
            seen.add(name.casefold())
            path = _select(name, component)
            if not path or member.is_dir():
                continue
            item = expected.pop(path, None)
            if item is None:
                if not any(o["path"] == path for o in tree.omitted):
                    raise _Refusal("unexpected_file")
                continue
            if (
                stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)
                or member.file_size != item["size"]
            ):
                raise _Refusal("pin_mismatch")
            with archive.open(member) as stream:
                tree.write(path, stream, item["size"], item["mode"], item["sha"])
        for path, item in expected.items():
            tree.omit(path, "archive_exclusion", item["sha"])
    return revision


LOCKS = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "go.sum",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "Gemfile.lock",
    "packages.lock.json",
    "Package.resolved",
}


def _role(path, mode):
    name = path.name
    if name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "LICENCE")):
        return "notice"
    if name in LOCKS or name.endswith(".lock"):
        return "lock"
    if name in (
        "Makefile",
        "Makefile.am",
        "Dockerfile",
        "CMakeLists.txt",
        "configure.ac",
        "configure.in",
    ):
        return "build"
    if inventory._marker(name) or name in repo_detect.EXTRA_MARKERS:
        return "manifest"
    if ".github" in path.parts or name in (".gitlab-ci.yml", "Jenkinsfile"):
        return "ci"
    if "migrations" in path.parts or "migration" in name:
        return "migration"
    if "workers" in path.parts or "worker" in name:
        return "worker"
    if (
        {"test", "tests", "spec"} & set(path.parts)
        or name.startswith(("test.", "test_"))
        or "_test." in name
        or ".spec." in name
        or ".test." in name
    ):
        return "test"
    if name in repo_detect.ENTRYPOINTS:
        return "entrypoint"
    if name.upper().startswith("README") or "docs" in path.parts:
        return "documentation"
    if {"assets", "static", "public"} & set(path.parts):
        return "assets"
    if mode == "100755":
        return "executable"
    return "source"


def _local(root, component, tree):
    selected = inventory._local_path(str(root / component))
    if component != ".":
        for parent in [selected, *selected.parents]:
            if parent == root:
                break
            if os.path.lexists(parent / ".git"):
                raise _Refusal("nested_repository")
    _scan(selected, tree, importing=True)
    check = _Tree(None, limited=True)
    _scan(selected, check, importing=True)
    if tree.rows != check.rows or sorted(tree.omitted, key=lambda o: o["path"]) != sorted(
        check.omitted, key=lambda o: o["path"]
    ):
        raise _Refusal("input_changed")
    tracked = _tracked(root)
    untracked = None
    if tracked is not None:
        untracked = sorted(p for p in tree.rows if str(PurePosixPath(component, p)) not in tracked)
    return untracked


def _selection(match, ref, component):
    """Interpret a GitHub permalink before preview, without probing possible branch names."""
    repo, kind, suffix = match.groups()
    if not GITHUB.fullmatch(repo) or re.search(r"%(?![a-fA-F0-9]{2})", suffix):
        raise _Refusal("invalid_repository")
    path = unquote(suffix.removesuffix("/"), errors="strict")
    if kind == "commit":
        if not SHA1.fullmatch(path) or ref not in (None, path):
            raise _Refusal("invalid_ref")
        return repo, path, component
    # A slash in the ref is ambiguous in the GitHub UI. An explicit ref fixes the split.
    # Encoded slashes belong to the ref. Literal slashes delimit its subtree.
    ref = ref if ref is not None else unquote(suffix.partition("/")[0], errors="strict")
    if path == ref:
        return repo, ref, component
    if not path.startswith(ref + "/"):
        raise _Refusal("invalid_ref")
    selected = safe_path(path[len(ref) + 1 :])
    if component not in (".", selected):
        raise _Refusal("conflicting_component")
    return repo, ref, selected


def snapshot(value: str, dest: Path, *, ref=None, component=None, fetch=False) -> dict:
    """Materialize one new broker-owned tree, or preview a public fetch without touching disk."""
    created = False
    try:
        value = os.fspath(value)
        if type(value) is not str or type(fetch) is not bool:
            raise _Refusal("invalid_source")
        component = "." if component in (None, ".") else safe_path(component)
        dest = Path(dest).absolute()
        if selection := GITHUB_SELECTION.fullmatch(value):
            value, ref, component = _selection(selection, ref, component)
        remote = GITHUB.fullmatch(value)
        if remote:
            name = remote[2].removesuffix(".git")
            if not name or name.startswith(".") or name.endswith("."):
                raise _Refusal("invalid_repository")
            project = remote[1] + "/" + name
            if ref is None:
                ref = "HEAD"
            if (
                not re.fullmatch(r"[A-Za-z0-9_.-][A-Za-z0-9_./-]{0,198}", ref)
                or ".." in ref
                or "//" in ref
                or ref.endswith("/")
            ):
                raise _Refusal("invalid_ref")
            if not fetch:
                return {
                    "schema": "fetch-preview/v1",
                    "origin": "github",
                    "project": project,
                    "ref": ref,
                    "component": component,
                    "digest": None,
                    "pin": None,
                    "revision": None,
                    "components": [],
                    "gaps": ["fetch_required"],
                }
            origin = "github"
        else:
            if "://" in value:
                raise _Refusal("invalid_repository")
            root = inventory._local_path(value)
            if dest.resolve().is_relative_to(root) or not root.is_dir():
                raise _Refusal("unsafe_destination")
            project = None
            origin = "commit" if ref is not None else "local"
            if (
                ref is None
                and os.path.lexists(root / ".git")
                and stat.S_ISREG((root / ".git").lstat().st_mode)
            ):
                origin = "worktree"
        inventory._local_path(str(dest.parent))
        dest.mkdir(mode=0o700)
        created = True
        tree = _Tree(dest, limited=True)
        untracked = None
        revision = ref
        if remote:
            revision = _github(project, ref, component, tree)
        elif ref is not None:
            _commit(root, ref, component, tree)
        else:
            untracked = _local(root, component, tree)
        if not tree.rows and component != ".":
            raise _Refusal("empty_component")
        files = tree.files()
        if not files:
            tree.gaps.add("empty_input")
        for file in files:
            file["role"] = _role(PurePosixPath(file["path"]), file["mode"])
        components = repo_detect.components(tree, files)
        omitted = sorted(tree.omitted, key=lambda o: o["path"])
        pin = _digest([_hash_files(files), _digest(omitted)])
        digest = tree_digest(dest)
        physical = [dict(f, mode="100644") for f in files] if os.name == "nt" else files
        if _hash_files(physical) != digest:
            raise _Refusal("input_changed")
        return {
            "schema": "repository/v1",
            "id": pin,
            "origin": origin,
            "project": project,
            "ref": ref,
            "component": component,
            "revision": revision or pin,
            "digest": digest,
            "pin": pin,
            "files": files,
            "omitted": omitted,
            "untracked": untracked,
            "notices": [f["path"] for f in files if f["role"] == "notice"],
            "components": components,
            "limits": dict(LIMITS),
            "gaps": sorted(tree.gaps),
            "captured": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as error:
        if created:
            shutil.rmtree(dest)
        if isinstance(error, _Refusal):
            raise
        if isinstance(
            error,
            (
                ValueError,
                TypeError,
                AttributeError,
                KeyError,
                IndexError,
                OSError,
                subprocess.SubprocessError,
                zipfile.BadZipFile,
                zlib.error,
                http.client.HTTPException,
                struct.error,
                RuntimeError,
                OverflowError,
            ),
        ):
            raise _Refusal("invalid_repository") from None
        raise


def page(record, cursor=None, *, limit=100):
    """Explicitly resume a bounded inventory page, bound to the immutable manifest."""
    if type(limit) is not int or not 1 <= limit <= 500:
        raise _Refusal("invalid_page")
    start = 0
    if cursor is not None:
        if (
            type(cursor) is not str
            or not re.fullmatch(r"[0-9a-f]{64}:[0-9]{1,6}", cursor)
            or cursor.split(":")[0] != record["pin"]
        ):
            raise _Refusal("stale_cursor")
        start = int(cursor.split(":")[1])
    files = record["files"]
    if start > len(files):
        raise _Refusal("invalid_page")
    end = start + limit
    return {
        "files": files[start:end],
        "total": len(files),
        "cursor": f"{record['pin']}:{end}" if end < len(files) else None,
    }
