"""Passive metadata collection. No project tools, importers or package managers."""

import hashlib
import json
import os
import re
import stat
import subprocess
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

try:
    import tomllib
except ImportError:  # Python 3.10, optional dependency of the agents extra
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


FILE_BYTES = 64 * 1024
TOTAL_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 8192
MAX_MARKERS = 128
MAX_DEPTH = 8
SKIP = {
    ".git",
    ".svn",
    ".hg",
    ".venv",
    ".tox",
    "venv",
    "__pycache__",
    "node_modules",
    "vendor",
    "third_party",
    "third-party",
    "dist",
    "build",
    "generated",
    "target",
    ".next",
    ".nuxt",
    ".cache",
    "coverage",
    "obj",
    "out",
    ".gradle",
    "packages-cache",
}
MARKERS = {
    "package.json": "javascript",
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "setup.py": "python",
    "pom.xml": "jvm",
    "build.gradle": "jvm",
    "build.gradle.kts": "jvm",
    "*.csproj": "dotnet",
    "*.fsproj": "dotnet",
    "composer.json": "php",
    "go.mod": "go",
    "Gemfile": "ruby",
    "Cargo.toml": "rust",
    "Makefile": "unknown",
    "CMakeLists.txt": "unknown",
    "Dockerfile": "unknown",
    "Procfile": "unknown",
}
STORES = {
    "pg": "postgres",
    "psycopg": "postgres",
    "psycopg2": "postgres",
    "postgresql": "postgres",
    "npgsql": "postgres",
    "github.com/lib/pq": "postgres",
    "mysql": "mysql",
    "mysql2": "mysql",
    "mysqlclient": "mysql",
    "sqlite3": "sqlite",
    "better-sqlite3": "sqlite",
    "rusqlite": "sqlite",
    "microsoft.data.sqlite": "sqlite",
    "mongodb": "mongodb",
    "pymongo": "mongodb",
    "mongoose": "mongodb",
    "redis": "redis",
    "ioredis": "redis",
}
WORKERS = {"sidekiq", "celery", "bullmq", "rq"}
TESTS = {"jest", "vitest", "pytest", "rspec", "junit", "xunit", "phpunit/phpunit"}
KNOWN = (
    set(STORES)
    | WORKERS
    | TESTS
    | {
        "django",
        "flask",
        "fastapi",
        "express",
        "next",
        "react",
        "vue",
        "rails",
        "tokio",
        "axum",
        "spring-boot",
        "laravel/framework",
        "github.com/gin-gonic/gin",
    }
)


def _marker(name):
    if name.endswith((".csproj", ".fsproj")):
        return "*" + name[-7:]
    return name if name in MARKERS else None


def _link(info):
    return (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _local_path(value):
    if not value or value.replace("\\", "/").startswith("//"):
        raise ValueError
    path = Path(os.path.abspath(value))
    if path.drive.startswith("\\\\"):
        raise ValueError
    if os.name == "nt":
        from ctypes import windll

        # Reject remote and unknown drive mappings before any filesystem lookup.
        if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError
    if any(_link(p.lstat()) for p in (*reversed(path.parents), path)):
        raise ValueError
    return path


def _read(path):
    info = path.lstat()
    if (
        _link(info)
        or not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_size > FILE_BYTES
    ):
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(FILE_BYTES + 1)
        if len(data) != info.st_size or not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        return data


def _selected(parts, scope):
    return parts[: len(scope)] == scope or scope[: len(parts)] == parts


def _snapshot(root, scope):
    pending = [()]
    found_scope = False
    remaining = MAX_ENTRIES
    while pending:
        parts = pending.pop()
        found_scope |= parts == scope
        with os.scandir(root.joinpath(*parts)) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0:
                    raise ValueError
                name = entry.name
                if name.casefold() in SKIP:
                    continue
                info = entry.stat(follow_symlinks=False)
                if _link(info):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    child = (*parts, name)
                    if _selected(child, scope):
                        # Git trees omit gitlinks. Do not descend into a
                        # checked-out submodule or another nested repository.
                        if os.path.lexists(os.path.join(entry.path, ".git")):
                            continue
                        if len(child) > MAX_DEPTH:
                            raise ValueError
                        pending.append(child)
                elif (
                    len(parts) >= len(scope)
                    and _marker(name)
                    and stat.S_ISREG(info.st_mode)
                    # Windows may omit the link count in cached directory entries.
                    and os.lstat(entry.path).st_nlink == 1
                ):
                    yield parts, name, _read(Path(entry.path))
    if not found_scope:
        raise ValueError


def _object_store(root):
    # Git must never see the checkout's config, refs, alternates, hooks or filters.
    git = root / ".git"
    objects = git / "objects"
    if _link(git.lstat()) or _link(objects.lstat()):
        raise ValueError
    pending = [objects]
    remaining = 65536
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                remaining -= 1
                info = entry.stat(follow_symlinks=False)
                if (
                    remaining < 0
                    or _link(info)
                    or entry.name.casefold() in {"alternates", "http-alternates"}
                ):
                    raise ValueError
                if stat.S_ISDIR(info.st_mode):
                    if len(Path(entry.path).relative_to(objects).parts) > 2:
                        raise ValueError
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode):
                    raise ValueError
    return objects


def _batch(directory, objects, ids, kind, budget, *, max_blob=FILE_BYTES):
    """Read a breadth-first level, preflighting type and total size before inflation."""
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env.update(
        GIT_DIR=directory,
        GIT_OBJECT_DIRECTORY=str(objects),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
    )

    # Resolve from the verifier's trusted absolute search path. Windows can
    # otherwise prefer a git.exe in the caller's current working directory.
    binary = "git.exe" if os.name == "nt" else "git"
    git = next(
        (
            path / binary
            for path in map(Path, os.get_exec_path())
            if path.is_absolute()
            and not path.is_relative_to(objects.parent.parent)
            and (path / binary).is_file()
        ),
        None,
    )
    if git is None:
        raise ValueError

    def run(mode):
        return subprocess.run(
            [git, "--no-replace-objects", "cat-file", mode],
            input=b"".join(oid + b"\n" for oid in ids),
            cwd=directory,
            env=env,
            timeout=5,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ).stdout

    headers = run("--batch-check").splitlines()
    sizes = []
    for oid, header in zip(ids, headers, strict=True):
        actual, typ, size = header.split()
        if oid != actual or typ != kind or not size.isdigit():
            raise ValueError
        size = int(size)
        if kind == b"blob" and size > max_blob:
            raise ValueError
        sizes.append(size)
    if sum(sizes) > budget:
        raise ValueError
    raw = run("--batch")
    offset = 0
    for oid, header, size in zip(ids, headers, sizes):
        if not raw.startswith(header + b"\n", offset):
            raise ValueError
        offset += len(header) + 1
        body = raw[offset : offset + size]
        prefix = kind + b" " + str(size).encode() + b"\0"
        if hashlib.sha1(prefix + body, usedforsecurity=False).hexdigest().encode() != oid:
            raise ValueError
        offset += size + 1
        yield body


def _git(root, revision, scope):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError
    objects = _object_store(root)
    with TemporaryDirectory() as directory:
        # A minimal, empty bare repository. Only its object database is external.
        Path(directory, "HEAD").write_bytes(b"ref: refs/heads/main\n")
        Path(directory, "refs").mkdir()
        (commit,) = _batch(directory, objects, [revision.encode()], b"commit", FILE_BYTES)
        tree = re.match(rb"tree ([0-9a-f]{40})\n", commit)
        if not tree:
            raise ValueError
        pending = [((), tree[1])]
        found_scope = False
        blobs = []
        remaining = MAX_ENTRIES
        budget = TOTAL_BYTES
        while pending:
            level, pending = pending, []
            trees = _batch(directory, objects, [oid for _, oid in level], b"tree", budget)
            for (parts, _), data in zip(level, trees, strict=True):
                found_scope |= parts == scope
                budget -= len(data)
                pos = 0
                seen = set()
                while pos < len(data):
                    remaining -= 1
                    end = data.index(0, pos)
                    mode, filename = data[pos:end].split(b" ", 1)
                    name = os.fsdecode(filename)
                    if remaining < 0 or name in seen or "/" in name or name in ("", ".", ".."):
                        raise ValueError
                    seen.add(name)
                    oid = data[end + 1 : end + 21].hex().encode()
                    pos = end + 21
                    if name.casefold() in SKIP:
                        continue
                    child = (*parts, name)
                    if mode == b"40000" and _selected(child, scope):
                        if len(child) > MAX_DEPTH:
                            raise ValueError
                        pending.append((child, oid))
                    elif (
                        len(parts) >= len(scope)
                        and mode in (b"100644", b"100755")
                        and _marker(name)
                    ):
                        blobs.append((parts, name, oid))
        if not found_scope or len(blobs) > MAX_MARKERS:
            raise ValueError
        if blobs:
            bodies = _batch(directory, objects, [oid for _, _, oid in blobs], b"blob", TOTAL_BYTES)
            for (parts, name, _), body in zip(blobs, bodies, strict=True):
                yield parts, name, body


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _json(data):
    value = json.loads(data, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise TypeError
    return value


def _version(value):
    # A version suffix can carry account, host or branch names.
    if isinstance(value, str) and re.fullmatch(
        r"[~^><=]{0,2}[0-9]{1,3}(?:\.[0-9]{1,3}){0,3}", value
    ):
        return value
    return None


def _details(marker, text):
    """Return a private package key, a version, dependency keys and fixed hints."""
    name = version = runtime = None
    dependencies = []
    hints = []
    if marker in {"package.json", "composer.json"}:
        package = _json(text)
        name = package.get("name")
        version = package.get("version")
        runtime = (
            package.get("engines", {}).get("node")
            if marker == "package.json"
            else package.get("require", {}).get("php")
        )
        for key in ("dependencies", "devDependencies", "require", "require-dev"):
            dependencies.extend(package.get(key, {}).keys())
        scripts = package.get("scripts", {})
        for script in ("start", "dev", "test", "worker"):
            if scripts.get(script):
                hints.append(script)
        if package.get("bin") or package.get("main"):
            hints.append("entrypoint")
        if not (name or dependencies or hints):
            raise ValueError
    elif marker in {"pyproject.toml", "Cargo.toml"}:
        if tomllib is None:
            raise ValueError
        data = tomllib.loads(text)
        if marker == "Cargo.toml":
            package = data.get("package", {})
            runtime = package.get("rust-version")
            dependencies = list(data.get("dependencies", {}).keys())
            if data.get("bin"):
                hints.append("entrypoint")
        else:
            package = data.get("project") or data.get("tool", {}).get("poetry", {})
            runtime = package.get("requires-python")
            requirements = package.get("dependencies", [])
            dependencies = [re.split(r"[ <>=!~@\[]", req, 1)[0] for req in requirements]
            if package.get("scripts"):
                hints.append("entrypoint")
            if "pytest" in data.get("tool", {}):
                hints.append("test")
        name = package.get("name")
        version = package.get("version")
        if not name:
            raise ValueError
    elif marker == "go.mod":
        module = re.search(r"(?m)^module\s+(\S+)", text)
        if not module:
            raise ValueError
        name = module[1]
        go = re.search(r"(?m)^go\s+(\S+)", text)
        runtime = go[1] if go else None
        dependencies = re.findall(r"(?m)^[ \t]*(?:require[ \t]+)?(\S+)[ \t]+v[0-9]", text)
    elif marker == "Gemfile":
        dependencies = re.findall(r"""(?m)^[ \t]*gem[ \t]+['"]([^'"]+)""", text)
        ruby = re.search(r"""(?m)^ruby\s+['"]([^'"]+)""", text)
        runtime = ruby[1] if ruby else None
        if not dependencies:
            raise ValueError
    elif marker == "requirements.txt":
        dependencies = re.findall(
            r"(?m)^[ \t]*([a-zA-Z0-9][a-zA-Z0-9_.-]*)(?=[ \t\r\n<>=~!\[]|$)", text
        )
        if not dependencies:
            raise ValueError
    elif marker in {"*.csproj", "*.fsproj", "pom.xml"}:
        # Deliberately never resolve XML entities, properties, includes or imports.
        dotnet = marker.startswith("*")
        if ("<Project" if dotnet else "<project") not in text:
            raise ValueError
        dependencies = re.findall(r"""<PackageReference\s+Include=['"]([^'"]+)""", text)
        if dotnet:
            v = re.search(r"<TargetFramework>net([0-9.]+)<", text)
            if "<OutputType>Exe<" in text or "Microsoft.NET.Sdk.Web" in text:
                hints.append("entrypoint")
        else:
            dependencies = re.findall(r"<artifactId>([^<]+)<", text)
            v = re.search(r"<(?:java.version|maven.compiler.release)>([0-9.]+)<", text)
        runtime = v[1] if v else None
    elif marker.startswith("build.gradle"):
        if not re.search(r"\b(?:plugins|dependencies|apply)\b", text):
            raise ValueError
        dependencies = re.findall(r"""['"][\w.-]+:([\w.-]+):""", text)
    elif marker == "Procfile":
        hints.extend(re.findall(r"(?m)^(worker|web|test):", text))
    elif marker == "Dockerfile":
        if re.search(r"(?im)^(?:cmd|entrypoint)\s", text):
            hints.append("entrypoint")
    elif marker == "Makefile":
        if re.search(r"(?m)^test:", text):
            hints.append("test")
    elif marker == "setup.py" and "setup(" not in text:
        raise ValueError
    return (
        name if isinstance(name, str) else None,
        _version(version),
        _version(runtime),
        dependencies,
        hints,
    )


def _component(key, ecosystem, status, evidence, versions, dependencies, hints, runtimes=()):
    known = sorted({dep.lower() for dep in dependencies if dep.lower() in KNOWN})
    tests = set(known) & TESTS
    workers = set(known) & WORKERS
    if "test" in hints:
        tests.add("test")
    if "worker" in hints:
        workers.add("worker")
    return {
        "id": key,
        "ecosystem": ecosystem,
        "status": status,
        "evidence": sorted(evidence),
        "versions": sorted(versions),
        "runtime_versions": sorted(runtimes),
        "dependencies": known,
        "other_dependencies": len({d for d in dependencies if d.lower() not in KNOWN}),
        "stores": sorted({STORES[d] for d in known if d in STORES}),
        "workers": sorted(workers),
        "tests": sorted(tests),
        "entrypoints": sorted(set(hints) - {"test", "worker"}),
    }


def _graph(records):
    groups = defaultdict(list)
    for (parts, name), body in sorted(records.items()):
        groups[parts].append((_marker(name), body))
    components = []
    names = defaultdict(list)
    references = []
    for i, files in enumerate(groups.values(), 1):
        key = f"c{i}"
        evidence = [marker for marker, _ in files]
        ecosystems = {MARKERS[m] for m in evidence} - {"unknown"}
        versions = set()
        runtimes = set()
        hints = set()
        dependencies = set()
        invalid = False
        for marker, data in files:
            try:
                name, version, runtime, deps, signals = _details(marker, data.decode("utf-8-sig"))
            except (ValueError, TypeError, AttributeError, RecursionError, OverflowError):
                invalid = True
                continue
            if name:
                names[MARKERS[marker], name].append(key)
            if version:
                versions.add(version)
            if runtime:
                runtimes.add(runtime)
            hints.update(signals)
            dependencies.update(deps)
            references.extend((key, (MARKERS[marker], dep), marker) for dep in deps)
        conflict = (
            len(ecosystems) > 1
            or len(versions) > 1
            or len(runtimes) > 1
            or len(evidence) != len(set(evidence))
            or len({"pom.xml", "build.gradle", "build.gradle.kts"}.intersection(evidence)) > 1
        )
        status = "conflict" if conflict else "unknown" if invalid or not ecosystems else "detected"
        ecosystem = next(iter(ecosystems)) if len(ecosystems) == 1 else "unknown"
        components.append(
            _component(key, ecosystem, status, evidence, versions, dependencies, hints, runtimes)
        )
    edges = set()
    for key, dep, marker in references:
        if dep in names and len(names[dep]) == 1 and key != names[dep][0]:
            edges.add((key, names[dep][0], marker))
    if len(edges) > MAX_MARKERS:
        raise ValueError
    return components, [{"from": a, "to": b, "evidence": m} for a, b, m in sorted(edges)]


def _descriptor(kind, value):
    if kind == "image" and value.startswith("sha256:"):
        data = {"digest": value}
    else:
        data = _json(_read(_local_path(value)).decode("utf-8"))
    allowed = {"digest"} if kind == "image" else {"url", "release"}
    if data.keys() - allowed - {"ecosystem", "version", "dependencies"}:
        raise ValueError
    warnings = []
    if kind == "endpoint":
        url = urlsplit(data["url"])
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or url.port == 0
        ):
            raise ValueError
        if "release" not in data:
            warnings.append("unpinned_release")
    if kind == "image" or "release" in data:
        digest = data["digest" if kind == "image" else "release"]
        if not re.fullmatch("sha256:[0-9a-f]{64}", digest):
            raise ValueError
    ecosystem = data.get("ecosystem", "unknown")
    if ecosystem not in MARKERS.values():
        raise ValueError
    dependencies = data.get("dependencies", [])
    if (
        not isinstance(dependencies, list)
        or len(dependencies) > 64
        or any(d not in KNOWN for d in dependencies)
    ):
        raise ValueError
    version = _version(data.get("version"))
    if "version" in data and not version:
        raise ValueError
    item = _component(
        "c1",
        ecosystem,
        "unknown" if ecosystem == "unknown" else "declared",
        ["operator"],
        [version] if version else [],
        dependencies,
        ["http"] if kind == "endpoint" else [],
    )
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return fingerprint, [item], [], warnings


def _inventory(source, revision, component):
    if source.startswith(("endpoint:", "image:")):
        if revision is not None or component is not None:
            raise ValueError
        kind, value = source.split(":", 1)
        fingerprint, components, edges, warnings = _descriptor(kind, value)
    else:
        root = _local_path(source)
        scope = () if component in (None, ".") else tuple(component.replace("\\", "/").split("/"))
        if len(scope) > MAX_DEPTH or any(p in ("", ".", "..") or ":" in p for p in scope):
            raise ValueError
        kind = "git" if revision is not None else "snapshot"
        stream = _git(root, revision, scope) if revision is not None else _snapshot(root, scope)
        records = {}
        remaining = TOTAL_BYTES
        for parts, name, data in stream:
            remaining -= len(data)
            if remaining < 0 or len(records) >= MAX_MARKERS:
                raise ValueError
            records[parts, name] = data
        components, edges = _graph(records)
        digest = hashlib.sha256(json.dumps([kind, revision, scope]).encode())
        for path, body in sorted(records.items()):
            digest.update(json.dumps(path).encode())
            digest.update(hashlib.sha256(body).digest())
        fingerprint = digest.hexdigest()
        warnings = [] if components else ["no_markers"]
    questions = []
    if not components or any(
        item["status"] in {"unknown", "conflict"} or not item["entrypoints"] for item in components
    ):
        questions.append("entrypoint")
    if not components or any(
        item["status"] in {"unknown", "conflict"} or item["other_dependencies"]
        for item in components
    ):
        questions.append("dependencies")
    questions.extend(["reset", "readers"])
    return {
        "kind": kind,
        "fingerprint": fingerprint,
        "components": components,
        "edges": edges,
        "questions": questions,
        "warnings": warnings,
        "lifecycle": {
            "prepare": "verify_release" if kind == "endpoint" else "isolate",
            "start": "confirm_entrypoint" if "entrypoint" in questions else "review_binding",
            "ready": "health_check",
            "reset": "require_receipt",
            "stop": "release",
        },
        "execution": "blocked",
    }


def inspect(source: str, revision: str | None = None, component: str | None = None) -> dict:
    """Return an inert inventory without disclosing paths, instructions or private names."""
    try:
        return _inventory(os.fspath(source), revision, component)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
        RecursionError,
        OverflowError,
        subprocess.SubprocessError,
    ):
        raise ValueError("Check the inventory input, pin, component and scan limits.") from None
