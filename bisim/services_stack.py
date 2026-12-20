"""Derive a service graph from project files, build it offline and run it in containers.

`recipe` only reads. Compose, Dockerfiles and package scripts are untrusted text: a closed
grammar is accepted and everything else is refused with a fixed code. Project code runs only
in capped containers, never on the host.
"""

import hashlib
import io
import json
import os
import re
import secrets
import shlex
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

from . import repo_profile as rp
from .auto_inventory import COMPOSE
from .repo_discover import HTTP, _yaml
from .repo_intake import GENERATED, _exclude, safe_path
from .repo_store import Denied, digest, require
from .workload_env import clean_env

# Reviewed images. A project names a family and never chooses the bytes that run.
IMAGES = {
    "node": "node@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202",
    "python": "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016",
    "postgres": "postgres@sha256:742f40ea20b9ff2ff31db5458d127452988a2164df9e17441e191f3b72252193",
}
VERSION = {"node": "24", "python": "3.12", "postgres": "17"}
# Frontend, API, worker, business store and queue store, plus one spare.
MAX_COMPONENTS = 6
LIMITS = {"files": 2000, "bytes": 20 * 2**20, "text": 262144}
LABEL = "org.bisim.services=1"
USER = "10001:10001"
SITE = ".bisim-site"

IGNORED = {"restart", "container_name", "labels", "networks", "healthcheck", "init"}
IGNORED |= {"stop_grace_period", "stop_signal", "tty", "stdin_open"}
READ = {"image", "build", "command", "entrypoint", "environment", "ports", "expose"}
READ |= {"depends_on", "deploy", "volumes"}
DENIED = {
    "privileged": "privileged_denied",
    "network_mode": "host_network_denied",
    "pid": "host_network_denied",
    "ipc": "host_network_denied",
    "env_file": "external_secret_denied",
    "secrets": "external_secret_denied",
    "configs": "external_secret_denied",
}
UNKNOWN = "unsupported_compose_key"
BUILD = "unsupported_build_step"
VARIABLE = re.compile(r"\$(?:\$|\{([A-Za-z_]\w*)(?::?-([^}$]*))?\})")
WORKDIR = re.compile(r"/(?:app|code|srv|workspace|opt|usr/src)(?:/[\w-]+)*")
WORKER = re.compile(r"worker|consumer|processor|\bjobs?\b", re.IGNORECASE)
UI = {"react", "preact", "vue", "svelte", "solid-js"}
CODE = {".js", ".mjs", ".cjs", ".ts", ".mts", ".jsx", ".tsx", ".py"}
# The table a consumer claims from. The last table named before SKIP LOCKED is the queue.
CLAIM = re.compile(r"(?i)\bFROM\s+\"?(\w+)\"?(?:(?!\bFROM\b)[\s\S]){0,600}?\bSKIP\s+LOCKED")
PINNED = re.compile(
    r"[A-Za-z0-9][\w.-]*(?:\[[\w,-]+\])?==[\w.!+]+(?:\s*;[^#\\]*)?(?:\s+--hash=sha256:[0-9a-f]{64})*"
)
CONNECT = re.compile(
    r"(?:connectionString:\s*|connect\(\s*)(?:process\.env\.|os\.environ\[[\"'])(\w+)"
)
API_URL = re.compile(r"(?:process\.env\.|os\.environ\[[\"'])(\w*(?:API|BACKEND)\w*URL)")


# --- Passive recipe ----------------------------------------------------------------------


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_tree(root):
    """Return ({path: bytes}, gaps). Links are refused and private files are left out."""
    root, found, gaps, total = Path(root), {}, set(), 0
    require(root.is_dir() and not root.is_symlink(), "invalid_source")
    for folder, names, files in os.walk(root):
        here = Path(folder)
        names[:] = sorted(n for n in names if n not in GENERATED and n != ".git")
        for name in [*names, *files]:
            require(not os.path.islink(here / name), "link_denied")
        for name in sorted(files):
            path = here / name
            rel = safe_path(path.relative_to(root).as_posix())
            if _exclude(rel):
                gaps.add("private_files_omitted")
                continue
            total += path.stat().st_size
            require(len(found) < LIMITS["files"] and total <= LIMITS["bytes"], "input_limit")
            found[rel] = path.read_bytes()
    return found, gaps


def text_of(files, name):
    raw = files.get(name, b"")
    require(len(raw) <= LIMITS["text"], "input_limit")
    return raw.decode("utf8", "replace")


def under(files, root):
    prefix = "" if root == "." else root + "/"
    return {n[len(prefix) :]: raw for n, raw in files.items() if n.startswith(prefix)}


def sources(files):
    """Program text worth reading: no tests, documentation, schemas or generated bundles."""
    return {
        n: text_of(files, n)
        for n in sorted(files)
        if PurePosixPath(n).suffix in CODE
        and len(files[n]) <= LIMITS["text"]
        and not re.search(r"(^|/)(tests?|docs)/|\.test\.", n)
    }


def _join(root, name):
    return name if root == "." else f"{root}/{name}"


def _fill(value):
    """Compose defaults only. The host environment is never consulted."""

    def swap(match):
        if match[0] == "$$":
            return "$"
        require(match[2] is not None, "unresolved_variable")
        return match[2]

    require("$" not in VARIABLE.sub("", str(value)), "unresolved_variable")
    return VARIABLE.sub(swap, str(value))


def _argv(value):
    if not value:
        return []
    try:
        parts = [_fill(v) for v in value] if type(value) is list else shlex.split(_fill(value))
    except Denied:
        raise
    except ValueError:
        parts = []
    require(0 < len(parts) <= 64 and all("\x00" not in p for p in parts), "invalid_command")
    return parts


def _folder(value, base="."):
    """A folder inside the project."""
    require(not str(value).startswith(("/", "~")), "unsafe_path")
    parts = PurePosixPath(base, str(value)).parts
    return safe_path("/".join(parts)) if parts else "."


def _volumes(service, store):
    for item in service.get("volumes") or []:
        require("docker.sock" not in str(item), "docker_socket_denied")
        long = type(item) is dict
        source = str(item.get("source", "") if long else str(item).split(":")[0])
        kind = item.get("type", "volume") if long else "volume"
        named = re.fullmatch(r"[A-Za-z0-9][\w.-]*", source)
        require(kind == "volume" and named, "host_mount_denied")
        require(store, "unsupported_volume")


def _port(service):
    for item in [*(service.get("ports") or []), *(service.get("expose") or [])]:
        raw = item.get("target") if type(item) is dict else str(item).split("/")[0].split(":")[-1]
        raw = _fill(raw)
        require(raw.isdigit() and 1024 <= int(raw) <= 65535, "unsupported_port")
        return int(raw)
    return None


def _environment(service):
    raw = service.get("environment") or {}
    if type(raw) is list:
        require(all("=" in str(v) for v in raw), "unresolved_variable")
        raw = dict(str(v).split("=", 1) for v in raw)
    require(all(re.fullmatch(r"[A-Za-z_]\w{0,63}", k) for k in raw), "environment_denied")
    return {k: _fill(v) for k, v in raw.items()}


def _image(name, kinds):
    """Return (family, whether the reviewed version differs). Other names are refused."""
    family, _, tag = str(name).partition("@")[0].partition(":")
    require(family in kinds, "unsupported_image")
    asked = (re.match(r"[\d.]+", tag) or [""])[0].split(".")
    wanted = VERSION[family].split(".")
    return family, asked[: len(wanted)] != wanted


def _services(files, name):
    try:
        doc = _yaml(files[name])
        services = doc["services"]
        good = (
            type(services) is dict and services and all(type(s) is dict for s in services.values())
        )
    except (ValueError, TypeError, KeyError, RecursionError):
        good = False
    require(good, "unreadable_compose")
    require("secrets" not in doc and "configs" not in doc, "external_secret_denied")
    require(set(doc) <= {"name", "version", "services", "volumes", "networks"}, UNKNOWN)
    for key, code in (("volumes", "host_mount_denied"), ("networks", "host_network_denied")):
        for item in (doc.get(key) or {}).values():
            require(not item or type(item) is dict and not set(item) - {"name", "driver"}, code)
            require(not item or item.get("driver", "local") in ("local", "bridge"), code)
    require(len(services) <= MAX_COMPONENTS, "too_many_services")
    return services


def _dockerfile(files, root):
    """Read the reviewed Dockerfile grammar. One stage, the whole context, known steps."""
    name = _join(root, "Dockerfile")
    if name not in files:
        return None
    out = {"env": {}, "build": [], "start": [], "port": None, "workdir": "/app", "from": name}
    for line in re.sub(r"\\\r?\n", " ", text_of(files, name)).splitlines():
        word, _, rest = line.strip().partition(" ")
        word, rest = word.upper(), rest.strip()
        if not word or word.startswith("#"):
            continue
        if word == "FROM":
            require("image" not in out and " " not in rest, BUILD)
            out["image"] = rest
        elif word == "WORKDIR":
            out["workdir"] = rest.rstrip("/")
            require(WORKDIR.fullmatch(out["workdir"]), BUILD)
        elif word == "COPY":
            parts = [p for p in rest.split() if not p.startswith("--chown=")]
            here = (".", "./", out["workdir"], out["workdir"] + "/")
            require(len(parts) > 1 and parts[-1] in here, BUILD)
            require(all(p == "./" or not re.search("^-|/", p) for p in parts[:-1]), BUILD)
        elif word == "RUN":
            for argv in (step.split() for step in rest.split("&&")):
                if argv[:2] in (["npm", "ci"], ["npm", "install"], ["pip", "install"]):
                    plain = [a for a in argv[2:] if not a.startswith("-")]
                    require(plain in ([], ["requirements.txt"]), BUILD)
                else:
                    good = len(argv) == 3 and argv[:2] == ["npm", "run"]
                    require(good and re.fullmatch(r"[\w:.-]+", argv[2]), BUILD)
                    out["build"].append(argv)
        elif word == "ENV":
            require("=" in rest and "$" not in rest, BUILD)
            out["env"].update(p.split("=", 1) for p in shlex.split(rest))
        elif word == "EXPOSE":
            require(rest.isdigit() and int(rest) >= 1024, "unsupported_port")
            out["port"] = int(rest)
        elif word in ("CMD", "ENTRYPOINT"):
            try:
                argv = json.loads(rest) if rest.startswith("[") else shlex.split(rest)
            except ValueError:
                argv = []
            require(argv and all(type(a) is str for a in argv), BUILD)
            out["start"] = argv + out["start"] if word == "ENTRYPOINT" else out["start"] + argv
        else:
            require(word in ("USER", "LABEL", "HEALTHCHECK"), BUILD)
    require("image" in out, BUILD)
    return out


def _package(files, root):
    try:
        doc = json.loads(text_of(files, _join(root, "package.json")))
        return doc if type(doc) is dict else {}
    except ValueError:
        return {}


def _registry_only(raw):
    try:
        rows = [row for name, row in json.loads(raw)["packages"].items() if name]
        return all(
            row["resolved"].startswith("https://registry.npmjs.org/") and row["integrity"]
            for row in rows
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def _retrieval(files, root, runtime):
    """Pinned dependencies from the public registry only. Project code is absent at this step."""
    own = under(files, root)
    if runtime == "node":
        if "package.json" not in own:
            return [], []
        require("package-lock.json" in own, "lockfile_missing")
        require(_registry_only(own["package-lock.json"]), "untrusted_registry")
        argv = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
        return argv, ["package.json", "package-lock.json"]
    require("requirements.txt" in own, "lockfile_missing")
    text = re.sub(r"\\\r?\n", " ", text_of(own, "requirements.txt"))
    lines = [x.split(" #")[0].strip() for x in text.splitlines()]
    good = all(PINNED.fullmatch(x) for x in lines if x and not x.startswith("#"))
    require(good, "unpinned_dependency")
    argv = ["python", "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check"]
    argv += ["--only-binary=:all:", "--target", SITE, "-r", "requirements.txt"]
    return argv, ["requirements.txt"]


def _is_ui(package):
    return bool(UI & {*package.get("dependencies", {}), *package.get("devDependencies", {})})


def _component(files, name, root, docker, command, env, port, depends, source):
    """Port 0 means the service declares none. Roles come from dependencies and routes."""
    package = _package(files, root)
    runtime, changed = _image(docker["image"], ("node", "python"))
    retrieve, manifests = _retrieval(files, root, runtime)
    env = {**docker["env"], **env}
    start = command or docker["start"]
    require(start, "missing_command")
    port = None if port == 0 else port or docker["port"]
    if _is_ui(package) and "pg" not in package.get("dependencies", {}):
        role = "frontend"
    elif not port and WORKER.search(" ".join([name, *start, *env.values()])):
        role = "worker"
    else:
        routed = any(HTTP.search(text) for text in sources(under(files, root)).values())
        require(port and routed, "ambiguous_role")
        role = "api"
    require(port or role == "worker", "missing_port")
    files_used = {source, docker["from"], *(_join(root, m) for m in manifests)} - {""}
    return {
        "name": name,
        "role": role,
        "root": root,
        "runtime": runtime,
        "image": IMAGES[runtime],
        "workdir": docker["workdir"],
        "retrieve": retrieve,
        "manifests": manifests,
        "build": docker["build"],
        "start": start,
        "env": env,
        "port": port,
        "depends_on": sorted(depends),
        "provenance": sorted(files_used),
    }, changed


def _store(name, env, source):
    user = env.get("POSTGRES_USER", "postgres")
    made = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": env.get("POSTGRES_PASSWORD", "lab")}
    made["POSTGRES_DB"] = env.get("POSTGRES_DB", user)
    require(all(re.fullmatch(r"\w[\w.-]{0,62}", v) for v in made.values()), "environment_denied")
    return {
        "name": name,
        "role": "store",
        "root": None,
        "runtime": "postgres",
        "image": IMAGES["postgres"],
        "start": [],
        "env": made,
        "port": 5432,
        "depends_on": [],
        "provenance": [source],
    }


def _from_compose(files, name):
    found, gaps = [], set()
    for key, service in _services(files, name).items():
        require(re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", key), "invalid_service_name")
        for word in service:
            require(word not in DENIED, DENIED.get(word, ""))
            require(word in READ | IGNORED, UNKNOWN)
        env = _environment(service)
        _volumes(service, "build" not in service)
        if "build" not in service:
            if _image(_fill(service.get("image", "")), ("postgres",))[1]:
                gaps.add("store_version_substituted")
            if service.get("command"):
                gaps.add("store_command_ignored")
            found.append(_store(key, env, name))
            continue
        build = service["build"]
        build = build if type(build) is dict else {"context": build}
        require(set(build) <= {"context", "dockerfile"}, UNKNOWN)
        require(build.get("dockerfile", "Dockerfile") == "Dockerfile", BUILD)
        root = _folder(build.get("context", "."), str(PurePosixPath(name).parent))
        docker = _dockerfile(files, root)
        require(docker, "missing_dockerfile")
        if str((service.get("deploy") or {}).get("replicas", "1")) != "1":
            gaps.add("replicas_reduced")
        # A port exposed by a shared image is no evidence that this service listens.
        port = _port(service) or (0 if WORKER.search(key) else None)
        command = [*_argv(service.get("entrypoint")), *_argv(service.get("command"))]
        depends = list(service.get("depends_on") or [])
        made, changed = _component(files, key, root, docker, command, env, port, depends, name)
        if changed:
            gaps.add("runtime_version_substituted")
        found.append(made)
    names = {c["name"] for c in found}
    require(all(set(c["depends_on"]) <= names for c in found), "missing_dependency")
    return found, gaps


def _commands(files):
    """Yield (name, folder, argv, source) from a Procfile, package scripts or entry files."""
    if "Procfile" in files:
        for line in filter(str.strip, text_of(files, "Procfile").splitlines()):
            name, _, command = line.partition(":")
            match = re.fullmatch(r"(?:cd\s+([\w./-]+)\s*&&\s*)?([^&|;<>$`]+)", command.strip())
            require(match and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name), "invalid_command")
            yield name, _folder(match[1] or "."), _argv(match[2]), "Procfile"
        return
    entries = ("api.py", "app.py", "server.py", "main.py"), ("worker.py", "consumer.py")
    for path in sorted(files):
        at = PurePosixPath(path)
        root = str(at.parent)
        if at.name == "package.json":
            scripts = _package(files, root).get("scripts") or {}
            for key in ("start", "api", "worker", "consumer"):
                command = scripts.get(key)
                if type(command) is str and re.fullmatch(r"[^&|;<>$`]+", command):
                    label = key if key != "start" else at.parent.name or "app"
                    yield label, root, _argv(command), path
        elif at.name == "requirements.txt":
            for group in entries:
                entry = next((n for n in group if _join(root, n) in files), None)
                if entry:
                    yield entry.removesuffix(".py"), root, ["python", entry], path


def _inferred(files):
    """A conventional topology when there is no compose file. Reported as an inference."""
    found, stores = [], {}
    for name, root, argv, source in _commands(files):
        package = _package(files, root)
        runtime = "node" if package else "python"
        docker = _dockerfile(files, root)
        if not docker:
            steps = [["npm", "run", "build"]] if "build" in (package.get("scripts") or {}) else []
            docker = {"image": f"{runtime}:{VERSION[runtime]}", "env": {}, "build": steps}
            docker |= {"start": [], "port": None, "workdir": "/app", "from": ""}
        code = "\n".join(sources(under(files, root)).values())
        env = {}
        for key in sorted(set(CONNECT.findall(code))):
            base = re.sub(r"_?(?:DATABASE|DB)?_?URL$", "", key).lower().replace("_", "-") or "app"
            stores.setdefault(base + "-store", _store(base + "-store", {}, source))
            env[key] = f"postgres://postgres:lab@{base}-store:5432/postgres"
        worker = WORKER.search(" ".join([name, *argv]))
        if not worker:
            env["PORT"] = "8080"
        port = 0 if worker else 8080
        made, _ = _component(files, name, root, docker, argv, env, port, [], source)
        made["wants"] = sorted(set(API_URL.findall(code)))
        made["depends_on"] = sorted(s for s in stores if f"@{s}:" in " ".join(env.values()))
        found.append(made)
    require(len({c["name"] for c in found}) == len(found), "duplicate_service")
    api = next((c["name"] for c in found if c["role"] == "api"), None)
    for item in found:
        wants = item.pop("wants")
        if item["role"] != "api" and api:
            item["env"].update({key: f"http://{api}:8080" for key in wants})
            item["depends_on"].append(api)
    return [*stores.values(), *found], {"topology_inferred"}


def _served(files, api):
    """A client built by the API image and served by the API process."""
    own = under(files, api["root"])
    pages = sorted(str(PurePosixPath(n).parent) for n in own if n.endswith("index.html"))
    require(_is_ui(_package(files, api["root"])) and api["build"] and pages, "missing_frontend")
    root = _folder(pages[0], api["root"])
    seen = sorted({*api["provenance"], _join(root, "index.html")})
    made = {"name": "web", "role": "frontend", "served_by": api["name"], "start": []}
    return {**api, **made, "root": root, "provenance": seen}


def _queue(files, frontend):
    tables = {}
    for name, text in sources(files).items():
        if not name.startswith(frontend + "/"):
            for table in CLAIM.findall(text):
                tables.setdefault(table, []).append(name)
    if len(tables) != 1:
        return None, "ambiguous_queue" if tables else "queue_not_identified"
    ((table, names),) = tables.items()
    return {"table": table, "basis": "claim_statement", "provenance": sorted(set(names))}, None


def recipe(root, original=None):
    """Derive a runnable service graph from a project folder without executing any of it.

    With `original`, a component is `retained` only when its bytes equal the original's."""
    files, gaps = read_tree(root)
    compose = sorted(n for n in files if n in COMPOSE)
    require(len(compose) < 2, "ambiguous_compose")
    found, more = _from_compose(files, compose[0]) if compose else _inferred(files)
    require(len(found) <= MAX_COMPONENTS, "too_many_services")
    by_role = {}
    for item in found:
        by_role.setdefault(item["role"], []).append(item)
    for role in ("api", "worker"):
        require(role in by_role, "missing_" + role)
    if "frontend" not in by_role:
        by_role["frontend"] = [_served(files, by_role["api"][0])]
        found += by_role["frontend"]
    require("store" in by_role, "missing_store")
    for role in ("api", "worker", "frontend"):
        require(len(by_role[role]) == 1, "ambiguous_" + role)
    queue, missing = _queue(files, by_role["frontend"][0]["root"])
    before = None
    if original is not None:
        old, _ = read_tree(original)
        parts = recipe(original)["components"]
        before = {c["role"]: under(old, c["root"]) for c in parts if c["role"] != "store"}
    for item in found:
        same = before is None or item["role"] == "store"
        same = same or before[item["role"]] == under(files, item["root"])
        item["status"] = "retained" if same else "rewritten"
    made = {
        "schema": "service-recipe/v1",
        "components": found,
        "queue": queue,
        "source": digest({n: sha(raw) for n, raw in files.items()}),
        "gaps": sorted(gaps | more | ({missing} - {None})),
    }
    return {**made, "digest": digest(made)}


# --- Containers --------------------------------------------------------------------------


def archive(files):
    """A tar stream with fixed metadata, sent through stdin. No host folder is mounted."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as out:
        for name, raw in sorted(files.items()):
            row = tarfile.TarInfo(name)
            row.size, row.mode = len(raw), 0o644
            out.addfile(row, io.BytesIO(raw))
    return data.getvalue()


def docker(*args, data=None, timeout=90, check=True):
    done = subprocess.run(
        ["docker", *args],
        input=data,
        capture_output=True,
        timeout=timeout,
        check=False,
        env=clean_env(),
    )
    if check and done.returncode:
        detail = done.stderr.decode("utf8", "replace")[-400:]
        raise rp.GraphFault("docker_failed", args[0], detail)
    return done


def flags(memory, user=USER):
    """The V15 isolation flags with lower caps. A repeated option replaces the earlier one."""
    own = ["--label", LABEL, f"--memory={memory}m", f"--memory-swap={memory}m", f"--user={user}"]
    return [*rp.isolation_flags(), *own, "--env", "HOME=/tmp"]


class Build:
    """Volumes holding code and dependencies. Retrieval has a network and no project code;
    project build steps run afterwards without a network."""

    def __init__(self, made, files):
        self.recipe, self.files, self.volumes = made, files, {}
        self.tag = "bisim-services-" + secrets.token_hex(6)

    def __enter__(self):
        try:
            for item in self.recipe["components"]:
                if item["role"] == "store" or item.get("served_by"):
                    continue
                key = digest([item[k] for k in ("root", "image", "workdir", "retrieve", "build")])
                if key not in self.volumes:
                    self.volumes[key] = f"{self.tag}-{len(self.volumes)}"
                    self._make(item, self.volumes[key])
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        for name in self.volumes.values():
            docker("volume", "rm", "-f", name, check=False)

    def volume(self, item):
        key = digest([item[k] for k in ("root", "image", "workdir", "retrieve", "build")])
        return self.volumes[key]

    def _step(self, item, volume, argv, code, network="none", data=None, user=USER):
        at = item["workdir"]
        args = ["run", "-i", "--rm", *flags(1024, user), "--network", network]
        args += ["--mount", f"type=volume,src={volume},dst={at},volume-nocopy", "--workdir", at]
        args += ["--env", "npm_config_update_notifier=false", "--env", "npm_config_cache=/tmp/npm"]
        args += ["--tmpfs=/tmp:rw,nosuid,nodev,size=512m"]
        done = docker(*args, item["image"], *argv, data=data, timeout=600, check=False)
        if done.returncode:
            tail = (done.stdout + done.stderr).decode("utf8", "replace")[-600:]
            raise rp.GraphFault(code, item["name"], tail)

    def _make(self, item, volume):
        docker("volume", "create", "--label", LABEL, volume)
        own = under(self.files, item["root"])
        self._step(item, volume, ["chmod", "0777", "."], "load_failed", user="0:0")
        unpack = ["tar", "-x", "--no-same-owner", "-f", "-"]
        if item["retrieve"]:
            first = archive({n: own[n] for n in item["manifests"]})
            self._step(item, volume, unpack, "load_failed", data=first)
            self._step(item, volume, item["retrieve"], "retrieval_failed", network="bridge")
        self._step(item, volume, unpack, "load_failed", data=archive(own))
        for argv in item["build"]:
            self._step(item, volume, argv, "build_failed")


CLIENT = r"""
import base64, json, socket, sys, urllib.error, urllib.request
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None
web = urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay)
for line in sys.stdin:
    q = json.loads(line)
    try:
        if "tcp" in q:
            socket.create_connection(tuple(q["tcp"]), timeout=2).close()
            out = {"status": 0}
        else:
            data = base64.b64decode(q["body"]) if q.get("body") else None
            r = urllib.request.Request(q["url"], data, q.get("headers", {}), method=q["method"])
            try:
                r = web.open(r, timeout=15)
            except urllib.error.HTTPError as e:
                r = e
            out = {"status": r.status, "body": base64.b64encode(r.read(1048576)).decode()}
    except Exception as e:
        out = {"error": type(e).__name__}
    print(json.dumps(out), flush=True)
"""
RANK = {"store": 0, "api": 1, "worker": 2, "frontend": 3}


class Stack(rp.DockerRunner):
    """One running project on a private network. Containers survive a crash for inspection."""

    def __init__(self, build, *, restore=None, deadline=60):
        super().__init__(timeout=90)
        self.tag = self.network = build.tag + "-" + secrets.token_hex(3)
        self.build, self.recipe, self.restore = build, build.recipe, restore or {}
        self.deadline, self.client, self.data, self.made = deadline, None, [], False
        self.parts = {c["name"]: c for c in self.recipe["components"]}

    def part(self, role):
        return next(c for c in self.recipe["components"] if c["role"] == role)

    @property
    def stores(self):
        return [c["name"] for c in self.recipe["components"] if c["role"] == "store"]

    def node(self, item):
        ready, env = ["true"], item["env"]
        if item["role"] == "store":
            ready = ["pg_isready", "-h", "127.0.0.1", "-U", env["POSTGRES_USER"]]
            ready += ["-d", env["POSTGRES_DB"]]
        return rp.Node(
            name=item["name"],
            image=item["image"].split("@")[1],
            port=item["port"] or 65535,
            health=ready,
            depends_on=item["depends_on"],
        )

    def __enter__(self):
        try:
            docker("network", "create", "--internal", "--label", LABEL, self.network)
            self.made = True
            args = ["run", "-i", "--rm", *flags(64), "--network", self.network]
            args += ["--name", self.tag + "-client", IMAGES["python"], "python3", "-Iuc", CLIENT]
            self.client = subprocess.Popen(
                ["docker", *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=clean_env(),
            )
            nodes = [self.node(c) for c in self.parts.values() if not c.get("served_by")]
            probe = {"node": nodes[0].name, "argv": ["true"]}
            order = [n.name for n in rp.start_order(rp.Graph(nodes=nodes, probe=probe))]
            # The API prepares the schema in many small projects, so it goes before the worker.
            for name in sorted(order, key=lambda n: RANK[self.parts[n]["role"]]):
                self.up(name)
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *_):
        self.stop()

    def up(self, name):
        """Start or restart one component and wait until it is ready."""
        item, first = self.parts[name], name not in self.names
        if first:
            self._create(item, f"{self.tag}-{name}")
            self.names[name] = f"{self.tag}-{name}"
        else:
            docker("start", self.names[name])
        rp._poll(self, self.node(item), rp.Clock(), self.deadline)
        if first and name in self.restore:
            self.sql(name, self.restore[name])

    def _create(self, item, container):
        args = ["run", "-d", "--network", self.network, "--network-alias", item["name"]]
        args += ["--name", container]
        if item["role"] == "store":
            volume = container + "-data"
            docker("volume", "create", "--label", LABEL, volume)
            self.data.append(volume)
            at = "/var/lib/postgresql/data"
            args += [*flags(192, "999:999"), "--mount", f"type=volume,src={volume},dst={at}"]
            args += ["--tmpfs=/var/run/postgresql:rw,nosuid,nodev,uid=999,gid=999"]
            args += ["--env", f"PGDATA={at}/lab"]
            start = ["postgres", "-c", "shared_buffers=16MB", "-c", "max_connections=40"]
        else:
            at = item["workdir"]
            args += [*flags(256), "--workdir", at]
            args += ["--mount", f"type=volume,src={self.build.volume(item)},dst={at},readonly"]
            if item["runtime"] == "python":
                args += ["--env", f"PYTHONPATH={at}/{SITE}", "--env", "PYTHONUNBUFFERED=1"]
                args += ["--env", "PYTHONDONTWRITEBYTECODE=1"]
            start = item["start"]
        # Bounded local logs explain a failed start. They never enter a receipt.
        args += ["--log-driver=local", "--log-opt=max-size=1m", "--log-opt=compress=false"]
        for key, value in item["env"].items():
            args += ["--env", f"{key}={value}"]
        docker(*args, item["image"], *start)

    def healthy(self, node):
        if self.parts[node.name]["role"] in ("store", "worker"):
            return super().healthy(node)
        return "error" not in self.ask({"tcp": [node.name, node.port]})

    def logs(self, name):
        done = docker("logs", "--tail", "40", self.names[name], check=False)
        return (done.stdout + done.stderr).decode("utf8", "replace")

    def kill(self, name):
        """SIGKILL: no handler, no flush, no graceful close. Returns the exit status."""
        docker("kill", "--signal=KILL", self.names[name])
        return int(docker("wait", self.names[name]).stdout)

    def address(self, name):
        path = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        return docker("inspect", "-f", path, self.names[name]).stdout.decode().strip()

    def ask(self, request):
        """One request from inside the private network, like any other client."""
        try:
            self.client.stdin.write(json.dumps(request).encode() + b"\n")
            self.client.stdin.flush()
            line = self.client.stdout.readline()
        except OSError:
            line = b""
        if not line:
            raise rp.GraphFault("unbootable", "client", "client_exited")
        return json.loads(line)

    def _psql(self, name, tool):
        env = self.parts[name]["env"]
        user = ["-U", env["POSTGRES_USER"], "-d", env["POSTGRES_DB"]]
        return ["exec", "-i", self.names[name], *tool, *user]

    def sql(self, name, text):
        """Run SQL as the store owner over the container's own socket, outside the application."""
        tool = ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1"]
        data = text if type(text) is bytes else text.encode()
        return docker(*self._psql(name, tool), data=data).stdout.decode("utf8")

    def dump(self, name):
        return docker(*self._psql(name, ["pg_dump", "--no-owner", "--no-privileges"])).stdout

    def stop(self):
        if self.client:
            self.client.stdin.close()
        for name in [*self.parts, "client"]:
            docker("rm", "-f", "-v", f"{self.tag}-{name}", check=False)
        if self.client:
            self.client.wait(30)
            self.client.stdout.close()
        for name in self.data:
            docker("volume", "rm", "-f", name, check=False)
        if self.made:
            docker("network", "rm", self.network, check=False)
        self.names, self.data, self.client, self.made = {}, [], None, False


def run(root, *, recipe_=None, restore=None):
    """Build and start a project: `with run(root) as stack`. Everything is removed on exit."""
    return _Run(root, recipe_, restore)


class _Run:
    def __init__(self, root, made, restore):
        self.made, self.restore = made or recipe(root), restore
        self.files = read_tree(root)[0]

    def __enter__(self):
        self.build = Build(self.made, self.files)
        self.build.__enter__()
        try:
            self.stack = Stack(self.build, restore=self.restore)
            return self.stack.__enter__()
        except BaseException:
            self.build.__exit__()
            raise

    def __exit__(self, *_):
        try:
            self.stack.stop()
        finally:
            self.build.__exit__()
