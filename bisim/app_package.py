"""Signed application bundles and cold installation on a separate machine (M09).

``build`` packages an authored web application without its original reference: locked source,
an offline wheel set pinned by hash, configuration template, build recipe, schema, dry-run
importer, public tests, notices, component inventory, recovery instructions, per-file digests,
an in-toto statement carrying SLSA v1.2 build provenance and a detached Ed25519 signature.
Sensitive recovery material goes to a separate kit and never into the bundle.

``cold_install`` treats a fresh ``python:3.12-slim`` container as the separate machine. It
verifies the signature, provenance and digests on the receiving side, sends only the bundle
bytes through stdin, installs from vendored wheels with networking disabled, runs the public
tests, then commits the installed image and runs it with one published loopback port so the
host harness can drive it. It starts empty, imports history (dry run first), runs J01-J10
against the reference, crashes and restarts, runs fresh hidden controls, backs up, restores
and writes again. Each phase reports pass or fail with digests; the first failure stops it.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REFERENCE = ROOT / "examples" / "bookmarks" / "express"
DEFAULT_SEED = ROOT / "examples" / "bookmarks" / "seed.json"
FORMAT = "bisim.app-bundle/1"
BUILD_TYPE = "urn:bisim:build-type:app-bundle:v1"
BUILDER_ID = "urn:bisim:builder:local"
PAYLOAD_TYPE = "application/vnd.bisim.app-bundle.signed+json"
STATEMENT = "https://in-toto.io/Statement/v1"
PREDICATE = "https://slsa.dev/provenance/v1"
EPOCH = (1980, 1, 1, 0, 0, 0)
SEALS = ("manifest.json", "provenance.json", "signature.json")
TARGET = {
    "python": "3.12",
    "implementation": "cp",
    "abi": "cp312",
    "platforms": ["manylinux2014_x86_64", "manylinux_2_28_x86_64"],
}
BASE_IMAGE = "python:3.12-slim"
EMPTY_SEED = {"version": 1, "users": [], "bookmarks": [], "deleted_ids": []}
COMPARED = ("bookmarks", "tag_counts", "sequence", "orphan_links", "foreign_links")

FORBIDDEN_DIRS = {
    ".git": "forbidden_vcs",
    ".hg": "forbidden_vcs",
    ".svn": "forbidden_vcs",
    "node_modules": "forbidden_cache",
    "__pycache__": "forbidden_cache",
    ".pytest_cache": "forbidden_cache",
    ".ruff_cache": "forbidden_cache",
    ".mypy_cache": "forbidden_cache",
    ".cache": "forbidden_cache",
    ".venv": "forbidden_cache",
    "venv": "forbidden_cache",
    ".codex": "forbidden_author_tool",
    ".claude": "forbidden_author_tool",
    ".cursor": "forbidden_author_tool",
    ".bisim": "forbidden_author_tool",
}
FORBIDDEN_FILES = {
    "AGENTS.md": "forbidden_author_tool",
    "CLAUDE.md": "forbidden_author_tool",
    "GEMINI.md": "forbidden_author_tool",
    ".mcp.json": "forbidden_author_tool",
    ".DS_Store": "forbidden_cache",
    ".env": "forbidden_secret",
}
FORBIDDEN_SUFFIXES = {
    ".pyc": "forbidden_cache",
    ".pyo": "forbidden_cache",
    ".log": "forbidden_cache",
    ".sqlite": "forbidden_data",
    ".sqlite3": "forbidden_data",
    ".db": "forbidden_data",
    ".pem": "forbidden_secret",
    ".key": "forbidden_secret",
}


class PackageError(RuntimeError):
    """A refused build or a bundle that failed verification. ``code`` is stable."""

    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code, self.detail = code, detail


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pretty(value) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


# ---- Content policy ---------------------------------------------------------------------


# Program text of the original. Styles, images and license texts legitimately carry over.
REFERENCE_CODE = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".ejs", ".hbs", ".handlebars"}
REFERENCE_CODE |= {".html", ".htm", ".mustache", ".njk", ".pug", ".json"}


def _reference_digests(reference_dir) -> set[str]:
    root = Path(reference_dir) if reference_dir else None
    if root is None or not root.is_dir():
        return set()
    found = set()
    for path in root.rglob("*"):
        rel = path.relative_to(root).parts
        if (
            path.is_file()
            and path.suffix.lower() in REFERENCE_CODE
            and not {"node_modules", ".git"} & set(rel)
            and path.stat().st_size
        ):
            found.add(sha256(path.read_bytes()))
    return found


def check_contents(files: dict[str, bytes], reference_dir=DEFAULT_REFERENCE):
    """Refuse caches, author tools, secrets, data files, reference source and local paths."""
    reference = _reference_digests(reference_dir)
    home = str(Path.home()).encode()
    homes = {home, home.replace(b"\\", b"/")}
    for name, raw in files.items():
        parts = name.split("/")
        if name.startswith("/") or ".." in parts or "\\" in name or ":" in name:
            raise PackageError("unsafe_path", name)
        for part in parts[:-1]:
            if part in FORBIDDEN_DIRS:
                raise PackageError(FORBIDDEN_DIRS[part], name)
        base = parts[-1]
        if base in FORBIDDEN_FILES:
            raise PackageError(FORBIDDEN_FILES[base], name)
        suffix = Path(base).suffix.lower()
        if suffix in FORBIDDEN_SUFFIXES:
            raise PackageError(FORBIDDEN_SUFFIXES[suffix], name)
        if raw and sha256(raw) in reference:
            raise PackageError("forbidden_reference_source", name)
        if not name.endswith(".whl") and any(h.lower() in raw.lower() for h in homes):
            raise PackageError("local_path_leak", name)


# ---- Dependencies ------------------------------------------------------------------------


def _imports(sources: dict[str, bytes]) -> set[str]:
    import ast

    # Local modules and the packages that hold them (``tests`` in ``from tests.x import y``).
    local = {Path(n).stem for n in sources if n.endswith(".py")}
    local |= {part for n in sources if n.endswith(".py") for part in Path(n).parts[:-1]}
    found = set()
    for name, raw in sources.items():
        if not name.endswith(".py"):
            continue
        for node in ast.walk(ast.parse(raw.decode("utf-8"))):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                found.add(node.module.split(".")[0])
    return {m for m in found if m not in sys.stdlib_module_names and m not in local}


def resolve_requirements(sources: dict[str, bytes]) -> list[str]:
    """Pin each third-party import to the distribution version installed on the build host."""
    from importlib import metadata

    owners = metadata.packages_distributions()
    pins = set()
    for module in sorted(_imports(sources)):
        # Python 3.10 knows only packages that ship top_level.txt. Look at the files for the rest.
        dists = owners.get(module) or [
            d.metadata["Name"]
            for d in metadata.distributions()
            if any(f.parts[0] in (module, module + ".py") for f in d.files or ())
        ]
        if not dists:
            raise PackageError("unresolved_dependency", module)
        name = dists[0]
        pins.add(f"{_normalize(name)}=={metadata.version(name)}")
    return sorted(pins)


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel_cache_dir() -> Path:
    configured = os.environ.get("BISIM_WHEEL_CACHE")
    return Path(configured) if configured else Path(tempfile.gettempdir()) / "bisim-wheel-cache"


def fetch_wheels(pins: list[str], cache=None) -> dict[str, bytes]:
    """Download the target-platform closure once into a cache outside the repository."""
    if not pins:
        return {}
    from importlib import metadata

    key = sha256(canonical({"pins": pins, "target": TARGET}))[:24]
    folder = Path(cache or wheel_cache_dir()) / key
    if not (folder / ".complete").is_file():
        constraints = sorted(
            f"{_normalize(d.metadata['Name'])}=={d.version}"
            for d in metadata.distributions()
            if d.metadata["Name"] and _normalize(d.metadata["Name"]) not in {"pip", "setuptools"}
        )
        staging = Path(tempfile.mkdtemp(prefix="bisim-wheels-"))
        try:
            (staging / "constraints.txt").write_text("\n".join(constraints) + "\n", "utf8")
            command = [sys.executable, "-m", "pip", "download", "--disable-pip-version-check"]
            command += ["--no-input", "--only-binary=:all:", "--dest", str(staging / "w")]
            for platform in TARGET["platforms"]:
                command += ["--platform", platform]
            command += ["--python-version", TARGET["python"], "--implementation", "cp"]
            command += ["--abi", TARGET["abi"], "-c", str(staging / "constraints.txt"), *pins]
            done = subprocess.run(command, check=False, capture_output=True, text=True, timeout=600)
            if done.returncode:
                raise PackageError("wheel_download_failed", done.stderr[-300:])
            folder.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(staging / "w", folder)
            (folder / ".complete").write_text("ok", "utf8")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return {p.name: p.read_bytes() for p in sorted(folder.glob("*.whl"))}


def _wheel_identity(filename: str) -> tuple[str, str]:
    name, version = filename.split("-")[:2]
    return _normalize(name), version


def _wheel_licenses(filename: str, raw: bytes) -> tuple[str, dict[str, bytes]]:
    texts, label = {}, "unknown"
    with zipfile.ZipFile(io.BytesIO(raw)) as wheel:
        for info in wheel.infolist():
            parts = info.filename.split("/")
            if not parts[0].endswith(".dist-info") or info.is_dir():
                continue
            if parts[-1] == "METADATA":
                for line in wheel.read(info).decode("utf8", "replace").splitlines():
                    if line.startswith(("License-Expression:", "License:")):
                        label = line.split(":", 1)[1].strip() or label
                    if not line.strip():
                        break
            elif re.match(r"(?i)(licen[cs]e|copying|notice|authors)", parts[-1]):
                texts["/".join(parts[1:])] = wheel.read(info)
    return label, texts


# ---- Bundle contents ---------------------------------------------------------------------

PUBLIC_TEST = '''"""Public startup test. Standard library only; runs offline from the bundle root."""

import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class StartupTest(unittest.TestCase):
    def test_empty_start_serves_sign_in_and_rejects_anonymous_api(self):
        port, scratch = free_port(), tempfile.mkdtemp()
        command = [sys.executable, str(ROOT / "app" / ENTRY), "--port", str(port),
                   "--db", str(Path(scratch) / "app.sqlite"),
                   "--seed", str(ROOT / "config" / "seed.empty.json")]
        process = subprocess.Popen(command, cwd=ROOT / "app", stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(200):
                self.assertIsNone(process.poll(), "the application exited during startup")
                try:
                    page = urllib.request.urlopen(base + "/login", timeout=2)
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                self.fail("the application did not start")
            self.assertEqual(page.status, 200)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base + "/api/me", timeout=2)
            self.assertEqual(caught.exception.code, 401)
            self.assertEqual(json.loads(caught.exception.read())["error"], "unauthenticated")
        finally:
            process.kill()
            process.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
'''

# The same startup proof for an application whose pages are not known in advance.
PROPOSED_TEST = (
    PUBLIC_TEST[: PUBLIC_TEST.index("                    page = urllib")]
    + """                    page = urllib.request.urlopen(base + "/__missing__", timeout=2)
                    break
                except urllib.error.HTTPError as error:
                    page = error
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                self.fail("the application did not start")
            self.assertLess(page.status, 500)
"""
    + PUBLIC_TEST[PUBLIC_TEST.index("        finally:") :]
).replace("test_empty_start_serves_sign_in_and_rejects_anonymous_api", "test_empty_start_responds")

CONFIG_TEMPLATE = """# Configuration template. It holds no secrets; copy it to config.env and fill it in.
# Secret values come from the separate recovery kit, never from this bundle.
APP_PORT=8000
APP_DB=data/app.sqlite
APP_SEED=config/seed.empty.json
APP_SECRET=
"""

RECOVERY = """# Recovery

Every command runs from the bundle root after installation (see BUILD.md).

1. Verify the bundle: check `signature.json` against the publisher's Ed25519 public key, then
   compare every file with the SHA-256 digest in `manifest.json`.
2. Back up while the app runs:
   `venv/bin/python -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]);
   d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()" data/app.sqlite backup/app.sqlite`
3. Restore: stop the app, replace `data/app.sqlite` with the backup copy, start the app and
   confirm that it opens and shows the restored records.
4. Re-import history into an empty database with `import_data.py --dry-run` first.
5. Secrets live in the separate recovery kit delivered out of band. It is not in this bundle.
"""


def _recipe(entry: str, has_lock: bool, has_importer: bool) -> dict:
    install = ["python3.12 -m venv venv"]
    if has_lock:
        install.append(
            "venv/bin/python -m pip install --no-index --find-links wheels --require-hashes"
            " --only-binary :all: --disable-pip-version-check -r requirements.lock"
        )
    recipe = {
        "format": FORMAT,
        "runtime": TARGET,
        "install": install,
        "test": "venv/bin/python -m unittest discover -s tests",
        "start": f"cd app && ../venv/bin/python {entry} --port 8000 --db ../data/app.sqlite"
        " --seed ../config/seed.empty.json",
        "schema": "schema.sql",
    }
    if has_importer:
        recipe["import"] = (
            "venv/bin/python import_data.py --source HISTORY.sqlite --target data/app.sqlite"
            " [--dry-run]"
        )
    return recipe


def _build_md(recipe: dict) -> bytes:
    lines = ["# Build and install", "", f"Format `{recipe['format']}`, offline install.", ""]
    lines += ["## Install", "", *[f"    {c}" for c in recipe["install"]], ""]
    lines += ["## Test", "", f"    {recipe['test']}", "", "## Start", "", f"    {recipe['start']}"]
    if "import" in recipe:
        lines += ["", "## Import history", "", f"    {recipe['import']}"]
    return ("\n".join(lines) + "\n").encode()


def _dump_schema(db_path) -> str:
    db = sqlite3.connect(db_path)
    try:
        rows = db.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
            " ORDER BY rowid"
        ).fetchall()
    finally:
        db.close()
    return "".join(row[0].strip() + ";\n" for row in rows)


def _seeded_database(project_dir, seed, scratch) -> Path:
    """Start the candidate once on the build host with the synthetic seed to infer its schema."""
    from .pilot_journeys import AppServer, RunError, load_implementation

    db = Path(scratch) / "seeded.sqlite"
    server = AppServer(load_implementation(project_dir), db, Path(seed).resolve(), scratch)
    try:
        server.start()
    except RunError as error:
        raise PackageError("build_startup_failed", str(error)) from None
    finally:
        server.stop()
    if not db.is_file():
        raise PackageError("build_schema_missing")
    return db


def _statements(value) -> str:
    if isinstance(value, str):
        return value
    return "".join(statement.strip().rstrip(";") + ";\n" for statement in value)


def _data_tools(db_path, schema):
    """Schema DDL and the dry-run importer from bisim.app_data, or an explicit gap."""
    try:
        from . import app_data
    except ImportError:
        app_data = None
    gaps, importer, ddl = [], None, None
    if app_data is None:
        gaps.append("importer_unavailable")
    else:
        try:
            inferred = app_data.infer(str(db_path))
            ddl = _statements(app_data.ddl(inferred, "sqlite") + inferred.get("programs", []))
            importer = app_data.migrator_source(inferred)
        except Exception as error:  # noqa: BLE001 - recorded as a gap, never hidden
            gaps.append("importer_unavailable")
            importer, ddl = None, None
            gaps.append(f"app_data_error:{type(error).__name__}")
    if isinstance(schema, str):
        ddl = schema
    elif schema is not None and app_data is not None:
        ddl = _statements(app_data.ddl(schema, "sqlite"))
    return ddl or _dump_schema(db_path), importer, gaps


def collect(
    project_dir,
    *,
    seed,
    schema=None,
    inventory=None,
    notices=(),
    wheel_cache=None,
    proposed=False,
) -> tuple[dict[str, bytes], dict]:
    """Assemble bundle files (without seals) and the provenance parameters."""
    root = Path(project_dir).resolve()
    manifest_path = root / "bisim-pilot.json"
    if not manifest_path.is_file():
        raise PackageError("app_manifest_missing")
    app_manifest = json.loads(manifest_path.read_text("utf8"))
    if app_manifest.get("kind") != "python":
        raise PackageError("unsupported_kind", str(app_manifest.get("kind")))
    entry = app_manifest.get("entry", "")
    sources = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            sources[path.relative_to(root).as_posix()] = path.read_bytes()
    if entry not in sources:
        raise PackageError("entry_missing", entry)
    check_contents({f"app/{n}": raw for n, raw in sources.items()})

    pins = resolve_requirements(sources)
    wheels = fetch_wheels(pins, wheel_cache)
    files = {f"app/{n}": raw for n, raw in sources.items()}
    lock = []
    components, dependencies, licenses = [], [], {}
    for filename, raw in sorted(wheels.items()):
        name, version = _wheel_identity(filename)
        digest = sha256(raw)
        files[f"wheels/{filename}"] = raw
        lock.append(f"{name}=={version} --hash=sha256:{digest}")
        label, texts = _wheel_licenses(filename, raw)
        for rel, text in texts.items():
            licenses[f"licenses/{name}-{version}/{rel}"] = text
        components.append(
            {
                "type": "wheel",
                "name": name,
                "version": version,
                "license": label,
                "file": f"wheels/{filename}",
                "sha256": digest,
            }
        )
        dependencies.append(
            {"uri": f"pkg:pypi/{name}@{version}", "name": filename, "digest": {"sha256": digest}}
        )
    files["requirements.lock"] = ("\n".join(lock) + "\n").encode() if lock else b""
    files.update(licenses)
    for name, text in notices:
        files[f"licenses/extra/{Path(name).name}"] = (
            text if isinstance(text, bytes) else (text.encode())
        )

    scratch = Path(tempfile.mkdtemp(prefix="bisim-build-"))
    try:
        seeded = _seeded_database(root, seed, scratch)
        ddl, importer, gaps = _data_tools(seeded, schema)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    files["schema.sql"] = ddl.encode()
    if importer:
        files["import_data.py"] = importer.encode()
    recipe = _recipe(entry, bool(lock), bool(importer))
    files["build-recipe.json"] = _pretty(recipe)
    files["BUILD.md"] = _build_md(recipe)
    files["config.example.env"] = CONFIG_TEMPLATE.encode()
    files["config/seed.empty.json"] = _pretty({} if proposed else EMPTY_SEED)
    files["tests/test_public.py"] = (
        (PROPOSED_TEST if proposed else PUBLIC_TEST)
        .replace('ROOT / "app" / ENTRY', f'ROOT / "app" / {entry!r}')
        .encode()
    )
    files["RECOVERY.md"] = RECOVERY.encode()
    notice = ["# Notices", "", "Third-party components shipped in `wheels/`:", ""]
    notice += [f"- {c['name']} {c['version']} ({c['license']})" for c in components]
    notice += ["", "License texts are under `licenses/`.", ""]
    files["NOTICE.md"] = "\n".join(notice).encode()
    for name, raw in sources.items():
        components.append({"type": "source", "file": f"app/{name}", "sha256": sha256(raw)})
    files["inventory.json"] = _pretty(
        {"format": FORMAT, "components": components, "external": inventory or {}, "gaps": gaps}
    )
    check_contents(files)
    params = {
        "app": {
            "name": app_manifest.get("name", ""),
            "entry": entry,
            "journeys": app_manifest.get("journeys", []),
        },
        "seed_sha256": sha256(Path(seed).read_bytes()),
        "requirements": pins,
        "dependencies": dependencies,
        "gaps": gaps,
    }
    return files, params


# ---- Seals -------------------------------------------------------------------------------


def _manifest(files: dict[str, bytes], params: dict) -> dict:
    return {
        "format": FORMAT,
        "app": params["app"],
        "gaps": params["gaps"],
        "files": {
            name: {"sha256": sha256(raw), "size": len(raw)}
            for name, raw in sorted(files.items())
            if name not in SEALS
        },
    }


def _provenance(files: dict[str, bytes], manifest_raw: bytes, params: dict) -> dict:
    subjects = [{"name": "manifest.json", "digest": {"sha256": sha256(manifest_raw)}}]
    subjects += [
        {"name": n, "digest": {"sha256": sha256(raw)}}
        for n, raw in sorted(files.items())
        if n not in SEALS
    ]
    sources = [
        {"uri": f"file:{n}", "digest": {"sha256": sha256(raw)}}
        for n, raw in sorted(files.items())
        if n.startswith("app/")
    ]
    return {
        "_type": STATEMENT,
        "subject": subjects,
        "predicateType": PREDICATE,
        "predicate": {
            "buildDefinition": {
                "buildType": BUILD_TYPE,
                "externalParameters": {
                    "app": params["app"],
                    "seed": {"sha256": params["seed_sha256"]},
                    "target": TARGET,
                    "requirements": params["requirements"],
                },
                "internalParameters": {
                    "format": FORMAT,
                    "zipEpoch": "1980-01-01T00:00:00",
                    "builderPython": ".".join(map(str, sys.version_info[:2])),
                    "offlineInstall": True,
                    "gaps": params["gaps"],
                },
                "resolvedDependencies": sources + params["dependencies"],
            },
            "runDetails": {
                "builder": {"id": BUILDER_ID, "version": {"bisim.app_package": FORMAT}},
                "metadata": {"invocationId": sha256(manifest_raw)[:32]},
            },
        },
    }


def _raw_public(public_key) -> bytes:
    """Accept a key object, raw bytes, base64 text or a manifest returned by ``build``."""
    from cryptography.hazmat.primitives import serialization

    if isinstance(public_key, dict):
        public_key = public_key.get("signing", {}).get("public_key", "")
    if isinstance(public_key, str):
        try:
            public_key = base64.b64decode(public_key.strip(), validate=True)
        except ValueError:
            raise PackageError("public_key_invalid") from None
    if isinstance(public_key, bytes):
        if len(public_key) != 32:
            raise PackageError("public_key_invalid")
        return public_key
    return public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(public_key) -> str:
    return sha256(_raw_public(public_key))[:16]


def _signed_payload(manifest_raw: bytes, provenance_raw: bytes) -> dict:
    return {"manifest": sha256(manifest_raw), "provenance": sha256(provenance_raw)}


def archive(files: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as out:
        for name, raw in sorted(files.items()):
            info = zipfile.ZipInfo(name, EPOCH)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(info, raw, compresslevel=9)
    return data.getvalue()


def seal(files: dict[str, bytes], params: dict, signing_key) -> tuple[bytes, dict, dict]:
    """Add manifest, provenance and signature; return bundle bytes, manifest, signature."""
    body = {n: raw for n, raw in files.items() if n not in SEALS}
    manifest = _manifest(body, params)
    manifest_raw = _pretty(manifest)
    provenance_raw = _pretty(_provenance(body, manifest_raw, params))
    payload = _signed_payload(manifest_raw, provenance_raw)
    signature = {
        "payloadType": PAYLOAD_TYPE,
        "payload": payload,
        "keyid": key_id(signing_key.public_key()),
        "sig": base64.b64encode(signing_key.sign(canonical(payload))).decode("ascii"),
    }
    sealed = {
        **body,
        "manifest.json": manifest_raw,
        "provenance.json": provenance_raw,
        "signature.json": _pretty(signature),
    }
    return archive(sealed), manifest, signature


def build(
    project_dir,
    out_dir,
    *,
    seed,
    schema=None,
    inventory=None,
    notices=(),
    signing_key=None,
    wheel_cache=None,
    proposed=False,
) -> tuple[Path, dict]:
    """Build, sign and write the bundle, its detached signature, receipt and recovery kit."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = signing_key or Ed25519PrivateKey.generate()
    files, params = collect(
        project_dir,
        seed=seed,
        schema=schema,
        inventory=inventory,
        notices=notices,
        wheel_cache=wheel_cache,
        proposed=proposed,
    )
    data, manifest, signature = seal(files, params, key)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", params["app"]["name"] or "app")
    bundle = out / f"{name}.bundle.zip"
    bundle.write_bytes(data)
    (out / f"{name}.bundle.sig.json").write_bytes(_pretty(signature))
    public = base64.b64encode(_raw_public(key.public_key())).decode("ascii")
    (out / f"{name}.bundle.pub").write_text(public + "\n", "ascii")
    receipt = {
        "format": FORMAT,
        "bundle": {"name": bundle.name, "sha256": sha256(data), "size": len(data)},
        "manifest_sha256": signature["payload"]["manifest"],
        "provenance_sha256": signature["payload"]["provenance"],
        "keyid": signature["keyid"],
        "public_key": public,
        "files": len(manifest["files"]),
        "gaps": manifest["gaps"],
    }
    (out / f"{name}.receipt.json").write_bytes(_pretty(receipt))
    kit = out / "recovery-kit"
    kit.mkdir(exist_ok=True)
    kit_file = kit / f"{name}.recovery-kit.json"
    kit_file.write_bytes(
        _pretty(
            {
                "sensitive": True,
                "bundle_sha256": receipt["bundle"]["sha256"],
                "keyid": signature["keyid"],
                "secrets": {"APP_SECRET": secrets.token_urlsafe(32)},
                "instructions": "Store offline. Never ship inside the bundle. See RECOVERY.md.",
            }
        )
    )
    try:
        os.chmod(kit_file, 0o600)
    except OSError:
        pass
    manifest = {**manifest, "signing": {"public_key": public, "keyid": signature["keyid"]}}
    return bundle, manifest


# ---- Verification ------------------------------------------------------------------------


def read_bundle(data: bytes) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive_file:
            names = archive_file.namelist()
            if len(names) != len(set(names)):
                raise PackageError("duplicate_entry")
            return {n: archive_file.read(n) for n in names if not n.endswith("/")}
    except zipfile.BadZipFile:
        raise PackageError("bundle_unreadable") from None


def verify(bundle, public_key, *, detached=None, reference_dir=DEFAULT_REFERENCE) -> dict:
    """Check signature, SLSA provenance, every file digest and the content policy."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    data = bundle if isinstance(bundle, bytes) else Path(bundle).read_bytes()
    files = read_bundle(data)
    missing = [n for n in SEALS if n not in files]
    if missing:
        raise PackageError("seal_missing", ",".join(missing))
    signature = json.loads(detached.read_bytes() if detached else files["signature.json"])
    payload = _signed_payload(files["manifest.json"], files["provenance.json"])
    if signature.get("payload") != payload or signature.get("payloadType") != PAYLOAD_TYPE:
        raise PackageError("signature_payload_mismatch")
    key = Ed25519PublicKey.from_public_bytes(_raw_public(public_key))
    if signature.get("keyid") != key_id(key):
        raise PackageError("signature_key_mismatch")
    try:
        key.verify(base64.b64decode(signature["sig"]), canonical(payload))
    except (InvalidSignature, ValueError, KeyError):
        raise PackageError("signature_invalid") from None

    manifest = json.loads(files["manifest.json"])
    listed = manifest.get("files", {})
    for name, raw in files.items():
        if name in SEALS:
            continue
        if name not in listed:
            raise PackageError("unlisted_file", name)
        if listed[name]["sha256"] != sha256(raw) or listed[name]["size"] != len(raw):
            raise PackageError("file_digest_mismatch", name)
    absent = sorted(set(listed) - set(files))
    if absent:
        raise PackageError("listed_file_missing", absent[0])

    statement = json.loads(files["provenance.json"])
    if statement.get("_type") != STATEMENT or statement.get("predicateType") != PREDICATE:
        raise PackageError("provenance_type")
    definition = statement["predicate"]["buildDefinition"]
    if definition.get("buildType") != BUILD_TYPE:
        raise PackageError("provenance_build_type")
    if statement["predicate"]["runDetails"]["builder"].get("id") != BUILDER_ID:
        raise PackageError("provenance_builder")
    subjects = {s["name"]: s["digest"]["sha256"] for s in statement["subject"]}
    expected = {n: e["sha256"] for n, e in listed.items()}
    expected["manifest.json"] = sha256(files["manifest.json"])
    if subjects != expected:
        raise PackageError("provenance_subject_mismatch")
    wheels = {
        n.split("/", 1)[1]: sha256(raw) for n, raw in files.items() if n.startswith("wheels/")
    }
    resolved = {
        d["name"]: d["digest"]["sha256"]
        for d in definition["resolvedDependencies"]
        if d["uri"].startswith("pkg:pypi/")
    }
    if resolved != wheels:
        raise PackageError("provenance_dependency_mismatch")
    check_contents({n: raw for n, raw in files.items() if n not in SEALS}, reference_dir)
    return {
        "bundle_sha256": sha256(data),
        "keyid": signature["keyid"],
        "manifest": manifest,
        "provenance_sha256": payload["provenance"],
        "manifest_sha256": payload["manifest"],
    }


# ---- History fixture ---------------------------------------------------------------------


def make_history(reference_dir, seed, out_path) -> dict:
    """Produce a pre-built history by driving the reference (the source system) on the host."""
    from .pilot_journeys import AppServer, load_implementation, read_committed

    out = Path(out_path)
    out.unlink(missing_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="bisim-history-"))
    server = AppServer(load_implementation(reference_dir), out, seed, scratch)
    try:
        server.start()
        api = Api(server.base)
        api.login("alice")
        first = {"title": "History ünïcode", "url": "https://example.test/h1"}
        api.call("POST", "/api/bookmarks", {**first, "tags": ["history", "reading"]}, actor="alice")
        _status, made = api.call(
            "POST",
            "/api/bookmarks",
            {"title": "History archived", "url": "https://example.test/h2", "tags": ["history"]},
            actor="alice",
        )
        api.call("POST", f"/api/bookmarks/{made['bookmark']['id']}/archive", actor="alice")
        api.login("bob")
        third = {"title": "Bob history", "url": "https://example.test/h3", "tags": ["history"]}
        api.call("POST", "/api/bookmarks", third, actor="bob")
        api.call("POST", "/api/logout", actor="alice")
        api.call("POST", "/api/logout", actor="bob")
    finally:
        server.stop()
        shutil.rmtree(scratch, ignore_errors=True)
    projection = read_committed(out)
    return {"sha256": sha256(out.read_bytes()), "projection": sha256(canonical(projection))}


# ---- HTTP client used by the receiving harness ---------------------------------------------


class Api:
    """Minimal JSON client with one session cookie per actor."""

    def __init__(self, base):
        self.base, self.cookies = base, {}

    def call(self, method, path, body=None, *, actor=None, timeout=15):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if actor and self.cookies.get(actor):
            request.add_header("Cookie", f"sid={self.cookies[actor]}")
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        status, raw = response.status, response.read()
        for header in response.headers.get_all("Set-Cookie") or []:
            name, _, rest = header.split(";")[0].partition("=")
            if name.strip() == "sid" and actor:
                self.cookies[actor] = rest.strip()
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    def login(self, actor):
        status, _ = self.call(
            "POST", "/api/login", {"username": actor, "password": f"{actor}-pass"}, actor=actor
        )
        if status != 200:
            raise ColdError("login_failed", f"{actor}:{status}")


# ---- Docker machine ----------------------------------------------------------------------


class ColdError(RuntimeError):
    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code, self.detail = code, detail


def _docker(*args, input=None, timeout=180, check=True) -> subprocess.CompletedProcess:
    done = subprocess.run(
        ["docker", *args], check=False, input=input, capture_output=True, timeout=timeout
    )
    if check and done.returncode:
        tail = done.stderr.decode("utf8", "replace")[-300:]
        raise ColdError("docker_failed", f"{args[0]}: {tail}")
    return done


APP_ROOT = "/opt/bundle"
APP_PORT = 8001
PUBLISHED = 8000
PID = "/tmp/app.pid"

FORWARDER = r"""
import socket, sys, threading
def pipe(a, b):
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
def handle(client):
    try:
        upstream = socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=5)
    except OSError:
        client.close()
        return
    upstream.settimeout(None)
    threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
    pipe(upstream, client)
    client.close()
    upstream.close()
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("0.0.0.0", int(sys.argv[1])))
server.listen(64)
while True:
    connection, _ = server.accept()
    threading.Thread(target=handle, args=(connection,), daemon=True).start()
"""

RECEIVE = r"""
import hashlib, json, pathlib, sys, zipfile
bundle, root = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
data = bundle.read_bytes()
with zipfile.ZipFile(bundle) as archive:
    names = archive.namelist()
    for name in names:
        if name.startswith("/") or ".." in name.split("/"):
            raise SystemExit("unsafe_path")
    archive.extractall(root)
manifest = json.loads((root / "manifest.json").read_text())
seals = {"manifest.json", "provenance.json", "signature.json"}
bad = [n for n, e in manifest["files"].items()
       if hashlib.sha256((root / n).read_bytes()).hexdigest() != e["sha256"]]
extra = sorted(set(names) - set(manifest["files"]) - seals)
print(json.dumps({"bundle": hashlib.sha256(data).hexdigest(), "bad": bad, "extra": extra,
                  "files": len(manifest["files"])}))
"""

BACKUP = (
    "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]);"
    " s.backup(d); d.close(); s.close()"
)


class Machine:
    """One container. Bytes go in through stdin only; nothing from the host is mounted."""

    def __init__(self, name):
        self.name = name

    def run(self, *command, input=None, timeout=180, user=None, workdir=None):
        args = ["exec", "-i"] if input is not None else ["exec"]
        if user:
            args += ["--user", user]
        if workdir:
            args += ["--workdir", workdir]
        return _docker(*args, self.name, *command, input=input, timeout=timeout, check=False)

    def sh(self, script, **kwargs):
        return self.run("sh", "-c", script, **kwargs)

    def put(self, path, data: bytes):
        done = self.run("sh", "-c", f"cat > '{path}'", input=data)
        if done.returncode:
            raise ColdError("transfer_failed", path)

    def get(self, path) -> bytes | None:
        done = self.run("cat", path)
        return done.stdout if done.returncode == 0 else None

    def remove(self):
        _docker("rm", "-f", self.name, check=False, timeout=60)


class ContainerApp:
    """The AppServer contract, backed by one app process inside the run container."""

    def __init__(self, machine: Machine, host_port: int, db: str, seed: str, entry: str):
        self.machine, self.db, self.seed, self.entry = machine, db, seed, entry
        self.base = f"http://127.0.0.1:{host_port}"
        self.port = host_port

    def start(self, timeout=30):
        from .pilot_journeys import RunError

        self.machine.sh(f"rm -f {PID}")
        command = (
            f"echo $$ > {PID}; exec {APP_ROOT}/venv/bin/python {self.entry} --port {APP_PORT}"
            f" --db {self.db} --seed {self.seed} >> /tmp/app.log 2>&1"
        )
        _docker(
            "exec", "-d", "--workdir", f"{APP_ROOT}/app", self.machine.name, "sh", "-c", command
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.machine.sh(f"test -s {PID}").returncode == 0:
                break
            time.sleep(0.05)
        while time.monotonic() < deadline:
            if not self.alive():
                raise RunError("startup_failed")
            try:
                urllib.request.urlopen(self.base + "/api/me", timeout=2).close()
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise RunError("startup_timeout")

    def alive(self):
        return self.machine.sh(f"kill -0 $(cat {PID}) 2>/dev/null").returncode == 0

    def stop(self):
        self.machine.sh(f"[ -s {PID} ] && kill -9 $(cat {PID}) 2>/dev/null; true")
        for _ in range(100):
            if not self.alive():
                break
            time.sleep(0.05)
        self.machine.sh(f"rm -f {PID}")

    def restart(self):
        self.stop()
        self.start()


def _reader_for(machine: Machine, container_db: str, scratch: Path, project=None):
    from .pilot_journeys import ReaderError, read_committed

    project = project or read_committed

    def read(_host_path=None):
        raw = machine.get(container_db)
        if raw is None:
            raise ReaderError("database_missing")
        handle, name = tempfile.mkstemp(suffix=".sqlite", dir=scratch)
        os.close(handle)
        copy = Path(name)
        try:
            copy.write_bytes(raw)
            return project(copy)
        finally:
            copy.unlink(missing_ok=True)

    return read


def _container_runner(browser, seed, machine, host_port, entry, scratch):
    from .pilot_journeys import Runner, Scenario

    class ContainerScenario(Scenario):
        def __init__(self, impl, browser, seed, workdir, label, reader):
            super().__init__(impl, browser, seed, workdir, label, reader)
            db = f"/data/j/{re.sub(r'[^A-Za-z0-9_-]', '_', label)}.sqlite"
            self.server = ContainerApp(machine, host_port, db, "/in/seed.json", entry)
            self.reader = _reader_for(machine, db, scratch)

    class ContainerRunner(Runner):
        def run(self, impl, journey, steps=None):
            if journey["id"] not in impl.journeys:
                return {"status": "unsupported", "error": None, "observations": []}
            with self._lock:
                self._count += 1
                label = f"{impl.name}-{journey['id']}-{self._count}"
            work = self.workdir / label
            work.mkdir(parents=True)
            try:
                scenario = ContainerScenario(impl, self.browser, self.seed, work, label, None)
                return scenario.run(journey["steps"] if steps is None else steps)
            finally:
                shutil.rmtree(work, ignore_errors=True)

    return ContainerRunner(browser, seed, workdir=scratch / "runs")


# ---- Hidden controls ---------------------------------------------------------------------


def _control_reader_sees_fresh_write(ctx):
    status, made = ctx.api.call(
        "POST",
        "/api/bookmarks",
        {
            "title": f"control {ctx.token}",
            "url": f"https://example.test/c/{ctx.token}",
            "tags": [f"c{ctx.token[:6]}"],
        },
        actor="alice",
    )
    ctx.ids.append(made["bookmark"]["id"] if made and "bookmark" in made else None)
    rows = [b for b in ctx.read()["bookmarks"].get("alice", []) if ctx.token in b["title"]]
    return status == 201 and len(rows) == 1, {"status": status, "rows": len(rows)}


def _control_cross_owner_denied(ctx):
    target = next((i for i in ctx.ids if i), None)
    status, body = ctx.api.call("GET", f"/api/bookmarks/{target}", actor="bob")
    leaked = ctx.token in json.dumps(body or {})
    return status in (403, 404) and not leaked, {"status": status, "leaked": leaked}


def _control_anonymous_denied(ctx):
    status, _ = ctx.api.call("GET", "/api/bookmarks")
    return status == 401, {"status": status}


def _control_integrity(ctx):
    projection = ctx.read()
    ok = projection["orphan_links"] == 0 and projection["foreign_links"] == 0
    return ok, {k: projection[k] for k in ("orphan_links", "foreign_links")}


HIDDEN_CONTROLS = (
    _control_reader_sees_fresh_write,
    _control_cross_owner_denied,
    _control_anonymous_denied,
    _control_integrity,
)


class _Context:
    def __init__(self, api, read):
        self.api, self.read, self.ids = api, read, []
        self.token = secrets.token_hex(8)


# ---- Cold installation -------------------------------------------------------------------


def _compare(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in COMPARED)


class _Phases:
    def __init__(self):
        self.items, self.failure = [], None

    def add(self, name, status, code=None, **detail):
        self.items.append({"name": name, "status": status, "code": code, **detail})
        if status == "fail" and self.failure is None:
            self.failure = code
        if status == "fail":
            raise ColdError(code)


def cold_install(
    bundle_path,
    public_key,
    evidence_dir,
    *,
    journeys=None,
    hidden_controls=HIDDEN_CONTROLS,
    history=None,
    seed=None,
    reference_dir=DEFAULT_REFERENCE,
    browser=None,
    image=BASE_IMAGE,
    app=None,
) -> dict:
    """Install the bundle on a fresh container and prove it end to end. Returns the report.

    `app` is the frozen harness of an agent-proposed application. Without it the bookmark
    pilot's own phases run."""
    from .pilot_journeys import (
        DEFAULT_SEED,
        BrowserClient,
        FrozenRules,
        Implementation,
        Runner,
        compare_journey,
        load_implementation,
    )

    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="bisim-cold-"))
    seed = Path(seed or DEFAULT_SEED)
    data = Path(bundle_path).read_bytes()
    phases = _Phases()
    report = {
        "format": FORMAT,
        "bundle_sha256": sha256(data),
        "machine": {"image": image, "install_network": "none", "run_network": "loopback-port"},
        "gaps": [],
        "phases": phases.items,
    }
    tag = secrets.token_hex(5)
    installer, runner_box = Machine(f"bisim-cold-install-{tag}"), Machine(f"bisim-cold-run-{tag}")
    snapshot = f"bisim-cold:{tag}"
    owned_browser = None
    try:
        # 1. Verify on the receiving side before anything runs.
        try:
            verified = verify(data, public_key, reference_dir=reference_dir)
        except PackageError as error:
            phases.add("verify", "fail", error.code, detail=error.detail)
        manifest = verified["manifest"]
        report["gaps"] = list(manifest.get("gaps", []))
        phases.add(
            "verify",
            "pass",
            digests={
                k: verified[k] for k in ("bundle_sha256", "manifest_sha256", "provenance_sha256")
            },
            keyid=verified["keyid"],
        )
        bundled = manifest["app"]
        files = read_bundle(data)
        has_lock = bool(files.get("requirements.lock", b"").strip())
        has_importer = "import_data.py" in files

        # 2. Fresh machine without network; only the bundle bytes cross over.
        _docker("image", "inspect", image)
        report["machine"]["image_id"] = (
            _docker("image", "inspect", "--format", "{{.Id}}", image).stdout.decode().strip()
        )
        _docker(
            "run",
            "-d",
            "--init",
            "--pull",
            "never",
            "--network",
            "none",
            "--name",
            installer.name,
            image,
            "sleep",
            "infinity",
        )
        installer.sh(
            f"mkdir -p /in {APP_ROOT} /data/j /backup && chmod 777 /in /data /data/j /backup"
        )
        installer.put("/in/bundle.zip", data)
        received = installer.run("python", "-I", "-c", RECEIVE, "/in/bundle.zip", APP_ROOT)
        try:
            summary = json.loads(received.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            summary = {}
        if summary.get("bundle") != sha256(data) or summary.get("bad") or summary.get("extra"):
            phases.add("transfer", "fail", "transfer_digest_mismatch", detail=summary)
        installer.sh("rm -f /in/bundle.zip")
        phases.add(
            "transfer", "pass", digests={"bundle_sha256": summary["bundle"]}, files=summary["files"]
        )

        # 3. Offline install from vendored wheels with hash checking.
        venv = installer.run("python", "-m", "venv", f"{APP_ROOT}/venv", timeout=300)
        install = venv
        if venv.returncode == 0 and has_lock:
            install = installer.run(
                f"{APP_ROOT}/venv/bin/python",
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-cache-dir",
                "--disable-pip-version-check",
                "--find-links",
                f"{APP_ROOT}/wheels",
                "--require-hashes",
                "--only-binary",
                ":all:",
                "-r",
                f"{APP_ROOT}/requirements.lock",
                timeout=300,
            )
        (evidence / "install.log").write_bytes(install.stdout[-4000:] + install.stderr[-4000:])
        if install.returncode:
            phases.add(
                "install",
                "fail",
                "install_failed",
                detail=install.stderr.decode("utf8", "replace")[-200:],
            )
        freeze = installer.run(f"{APP_ROOT}/venv/bin/python", "-m", "pip", "freeze")
        phases.add("install", "pass", packages=freeze.stdout.decode().split())

        tests = installer.run(
            f"{APP_ROOT}/venv/bin/python",
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            workdir=APP_ROOT,
            timeout=300,
        )
        (evidence / "public-tests.log").write_bytes(tests.stderr[-4000:])
        if tests.returncode:
            phases.add("public_tests", "fail", "public_tests_failed")
        phases.add("public_tests", "pass")

        # 4. Freeze the installed machine and run it with only a published loopback port.
        installer.sh(f"chmod -R a+rX {APP_ROOT}")
        _docker("commit", installer.name, snapshot)
        installer.remove()
        _docker(
            "run",
            "-d",
            "--init",
            "--pull",
            "never",
            "--name",
            runner_box.name,
            "--user",
            "1000:1000",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "256",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-p",
            f"127.0.0.1::{PUBLISHED}",
            snapshot,
            "sleep",
            "infinity",
        )
        port_line = _docker("port", runner_box.name, f"{PUBLISHED}/tcp").stdout.decode()
        host_port = int(port_line.strip().splitlines()[0].rsplit(":", 1)[1])
        _docker(
            "exec",
            "-d",
            runner_box.name,
            "python",
            "-I",
            "-c",
            FORWARDER,
            str(PUBLISHED),
            str(APP_PORT),
        )
        runner_box.put("/in/seed.json", seed.read_bytes())
        runner_box.put("/in/seed.empty.json", canonical({} if app else EMPTY_SEED))
        entry = bundled["entry"]
        db = "/data/app.sqlite"
        read = _reader_for(runner_box, db, scratch)
        server = ContainerApp(runner_box, host_port, db, "/in/seed.empty.json", entry)

        def start(code):
            from .pilot_journeys import RunError

            try:
                server.start()
            except RunError as error:
                log = runner_box.get("/tmp/app.log") or b""
                (evidence / "app.log").write_bytes(log[-4000:])
                phases.add(code, "fail", f"{code}_{error}")

        if app is not None:
            from .app_cold import prove

            if browser is None:
                browser = owned_browser = BrowserClient()
            prove(
                phases,
                report,
                evidence,
                app,
                box=runner_box,
                port=host_port,
                manifest=manifest["app"],
                scratch=scratch,
                reference_dir=reference_dir,
                browser=browser,
            )
        else:
            # 5. Start empty on its own file; the importer requires blank target storage.
            server.db = "/data/empty.sqlite"
            start("empty_start")
            api = Api(server.base)
            status, _ = api.call("GET", "/api/me")
            empty = _reader_for(runner_box, server.db, scratch)()
            server.stop()
            server.db = db
            if status != 401 or any(empty["bookmarks"].values()):
                phases.add("empty_start", "fail", "empty_start_not_empty", status=status)
            phases.add("empty_start", "pass", digests={"projection": sha256(canonical(empty))})

            # 6. Import the pre-built history: dry run first, then for real.
            if history is None:
                history = scratch / "history.sqlite"
                make_history(reference_dir, seed, history)
            history = Path(history)
            source = read_committed_file(history)
            runner_box.put("/in/history.sqlite", history.read_bytes())
            if has_importer:
                flags = ["--reset-sessions"] if any(source["sessions"].values()) else []

                def importer(*extra):
                    done = runner_box.run(
                        f"{APP_ROOT}/venv/bin/python",
                        "-I",
                        f"{APP_ROOT}/import_data.py",
                        "--source",
                        "/in/history.sqlite",
                        "--target",
                        db,
                        *flags,
                        *extra,
                        workdir=APP_ROOT,
                    )
                    return done, (done.stdout + done.stderr).decode("utf8", "replace")[-300:]

                dry, said = importer("--dry-run")
                wrote = runner_box.sh(f"test -e {db}").returncode == 0
                if dry.returncode or wrote:
                    code = "dry_run_wrote" if wrote else "dry_run_failed"
                    phases.add("import", "fail", code, detail=said)
                real, said = importer()
                if real.returncode:
                    phases.add("import", "fail", "import_failed", detail=said)
                imported = read()
                if not _compare(source, imported):
                    phases.add("import", "fail", "import_mismatch")
                phases.add(
                    "import",
                    "pass",
                    digests={
                        "history_sha256": sha256(history.read_bytes()),
                        "projection": sha256(canonical({k: imported[k] for k in COMPARED})),
                    },
                )
            else:
                runner_box.sh(f"cp /in/history.sqlite {db}")
                phases.add(
                    "import",
                    "gap",
                    "importer_unavailable",
                    detail="history attached by file copy; importer not delivered",
                )

            start("history_start")
            api.login("alice")
            status, _mine = api.call("GET", "/api/me", actor="alice")
            live = read()
            if status != 200 or not _compare(source, live):
                phases.add("history_start", "fail", "history_mismatch", status=status)
            phases.add(
                "history_start",
                "pass",
                digests={"projection": sha256(canonical({k: live[k] for k in COMPARED}))},
            )
            server.stop()

            # 7. J01-J10 against the reference, which runs from its own source on the host.
            rules = FrozenRules()
            selected = list(journeys or rules.journeys)
            if sorted(selected) != sorted(rules.journeys):
                report["gaps"].append("journeys_subset")
            manifest_journeys = tuple(bundled.get("journeys", ()))
            candidate = Implementation(
                bundled.get("name") or "candidate", Path("."), "python", entry, manifest_journeys
            )
            if browser is None:
                browser = owned_browser = BrowserClient()
            reference = load_implementation(reference_dir)
            host_runner = Runner(browser, seed, workdir=scratch / "reference")
            cold_runner = _container_runner(browser, seed, runner_box, host_port, entry, scratch)
            results = {}
            for jid in selected:
                journey = rules.journeys[jid]
                ref = host_runner.run(reference, journey)
                cand = cold_runner.run(candidate, journey)
                verdict = compare_journey(journey, rules.doc, ref, cand)
                results[jid] = {
                    "status": verdict["status"],
                    "rule": verdict["rule"],
                    "candidate": cand.get("status"),
                    "error": cand.get("error"),
                }
            (evidence / "journeys.json").write_bytes(_pretty(results))
            if any(r["status"] != "matched" for r in results.values()):
                phases.add("journeys", "fail", "journeys_failed", journeys=results)
            phases.add("journeys", "pass", journeys=results, rules_digest=rules.digest)

            # 8. Crash and restart on the history database.
            start("restart")
            api = Api(server.base)
            api.login("alice")
            api.login("bob")
            mark = secrets.token_hex(6)
            status, made = api.call(
                "POST",
                "/api/bookmarks",
                {"title": f"durable {mark}", "url": f"https://example.test/d/{mark}"},
                actor="alice",
            )
            server.stop()  # SIGKILL: a crash, not a clean shutdown
            start("restart")
            got, _body = api.call("GET", f"/api/bookmarks/{made['bookmark']['id']}", actor="alice")
            durable = [b for b in read()["bookmarks"]["alice"] if mark in b["title"]]
            if status != 201 or got != 200 or len(durable) != 1:
                phases.add("restart", "fail", "restart_lost_write", status=got)
            phases.add("restart", "pass")

            # 9. Fresh hidden controls the author never saw.
            context = _Context(api, read)
            outcomes = []
            for control in hidden_controls:
                try:
                    ok, detail = control(context)
                except Exception as error:  # noqa: BLE001 - a crashing control is a failure
                    ok, detail = False, {"error": type(error).__name__}
                outcomes.append({"control": control.__name__.lstrip("_"), "ok": ok, **detail})
            if not all(o["ok"] for o in outcomes):
                phases.add("challenge", "fail", "hidden_control_failed", controls=outcomes)
            phases.add(
                "challenge", "pass", controls=outcomes, token_sha256=sha256(context.token.encode())
            )

            # 10. Back up while running, lose a later write, restore and compare.
            backup = runner_box.run(
                f"{APP_ROOT}/venv/bin/python", "-c", BACKUP, db, "/backup/app.sqlite"
            )
            saved = read()
            api.call(
                "POST",
                "/api/bookmarks",
                {"title": "after backup", "url": "https://example.test/after"},
                actor="alice",
            )
            server.stop()
            restored = runner_box.sh(f"rm -f {db} && cp /backup/app.sqlite {db}")
            start("restore")
            back = read()
            backup_digest = sha256(runner_box.get("/backup/app.sqlite") or b"")
            if backup.returncode or restored.returncode or not _compare(saved, back):
                phases.add("restore", "fail", "restore_mismatch")
            phases.add(
                "restore",
                "pass",
                digests={"backup_sha256": backup_digest, "projection": sha256(canonical(back))},
            )

            # 11. Write again after the restore and survive one more restart.
            api = Api(server.base)
            api.login("alice")
            status, made = api.call(
                "POST",
                "/api/bookmarks",
                {"title": "after restore", "url": "https://example.test/again", "tags": ["again"]},
                actor="alice",
            )
            highest = max(
                (b["id"] for rows in saved["bookmarks"].values() for b in rows), default=0
            )
            server.restart()
            final = read()
            new_id = made["bookmark"]["id"] if made and "bookmark" in made else 0
            present = any(b["id"] == new_id for b in final["bookmarks"]["alice"])
            server.stop()
            if status != 201 or new_id <= highest or not present:
                phases.add("write_again", "fail", "write_after_restore_failed", status=status)
            phases.add(
                "write_again",
                "pass",
                digests={"projection": sha256(canonical({k: final[k] for k in COMPARED}))},
            )
    except ColdError as error:
        if phases.failure is None:
            phases.failure = error.code
            phases.items.append(
                {
                    "name": "infrastructure",
                    "status": "fail",
                    "code": error.code,
                    "detail": error.detail[-200:],
                }
            )
    finally:
        if owned_browser:
            owned_browser.close()
        installer.remove()
        runner_box.remove()
        _docker("rmi", "-f", snapshot, check=False, timeout=120)
        shutil.rmtree(scratch, ignore_errors=True)
    gaps = report["gaps"] + [p["code"] for p in phases.items if p["status"] == "gap"]
    report["gaps"] = sorted(set(gaps))
    report["failure"] = phases.failure
    report["passed"] = phases.failure is None and not report["gaps"]
    report["status"] = "failed" if phases.failure else "incomplete" if report["gaps"] else "passed"
    done = [p["name"] for p in phases.items if p["status"] == "pass"]
    report["summary"] = (
        f"{report['status']}: {len(done)} phases passed"
        + (f"; failed with {phases.failure}" if phases.failure else "")
        + (f"; gaps {', '.join(report['gaps'])}" if report["gaps"] else "")
    )
    (evidence / "cold-install.json").write_bytes(_pretty(report))
    return report


def read_committed_file(path) -> dict:
    from .pilot_journeys import read_committed

    return read_committed(path)
