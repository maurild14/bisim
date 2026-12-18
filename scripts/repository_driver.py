"""Bisim driver/v1 for reviewed Linux workers. Private stdio only."""

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

LIMIT = 1 << 20
CAPABILITIES = {
    "protocols": ["driver/v1"],
    "channels": ["cli", "file", "http", "library", "event", "browser"],
    "effects": ["sqlite"],
    "reset": "fresh",
    "isolation": "runsc",
}
ORDER = [
    "describe",
    "provision",
    "build",
    "start",
    "ready",
    "reset",
    "seed",
    "observe_before",
    "invoke",
    "await_completion",
    "observe_after",
    "collect",
    "stop",
    "dispose",
]
ENVELOPE = [
    "protocol",
    "request_id",
    "job",
    "resource",
    "side",
    "generation",
    "deadline_ms",
    "limit",
    "action",
    "input_ref",
    "release",
]


class Gap(Exception):
    pass


def require(ok, reason="invalid_driver_request"):
    if not ok:
        raise Gap(reason)


def _pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def parse(raw):
    return json.loads(
        raw.decode("utf8"), object_pairs_hook=_pairs, parse_constant=lambda _: require(False)
    )


def pack(data, *, sort=True):
    return json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), sort_keys=sort, allow_nan=False
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


_ENV = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR", "LANG", "LC_ALL")


def _env(discover):
    """Allowlist only. Never inherit proxies, credentials or Docker client config."""
    env = {k: os.environ[k] for k in _ENV if k in os.environ}
    if discover:  # Endpoint lookup starts no container.
        for k in ("HOME", "USERPROFILE", "DOCKER_CONFIG", "DOCKER_CONTEXT"):
            if k in os.environ:
                env[k] = os.environ[k]
    else:
        import tempfile

        env["DOCKER_CONFIG"] = _EMPTY.setdefault("dir", tempfile.mkdtemp(prefix="bisim-docker-"))
    return env


_EMPTY = {}


def _command(argv, timeout, data=b""):
    """Bound both streams independently, even while writing a large tree."""
    with subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_env("context" in argv),
    ) as proc:
        outputs = [b"", b""]

        def read(i, stream):
            outputs[i] = stream.read(LIMIT + 1)
            if len(outputs[i]) > LIMIT:
                proc.kill()

        def write():
            try:
                proc.stdin.write(data)
                proc.stdin.close()
            except BrokenPipeError:
                pass

        threads = [
            threading.Thread(target=read, args=(0, proc.stdout)),
            threading.Thread(target=read, args=(1, proc.stderr)),
            threading.Thread(target=write),
        ]
        for thread in threads:
            thread.start()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise Gap("deadline_exceeded") from None
        finally:
            for thread in threads:
                thread.join()
        require(all(len(raw) <= LIMIT for raw in outputs), "output_limit")
        return proc.returncode, *outputs


def _host():
    code, out, _ = _command(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], 8
    )
    endpoint = out.decode().strip()
    require(
        not code
        and endpoint.startswith(("unix:///", "npipe:////./pipe/"))
        and os.getenv("DOCKER_HOST", endpoint) == endpoint,
        "local_socket_required",
    )
    return ["docker", "--host", endpoint]


def _job(value):
    require(type(value) is str and re.fullmatch("[a-zA-Z0-9_-]{16,96}", value))
    return "org.bisim.repository=" + value


def runtime(info):
    policy = os.getenv("BISIM_REPO_ISOLATION", "runsc")
    if policy == "desktop":
        require(
            info.get("OperatingSystem") == "Docker Desktop"
            and info["OSType"] == "linux"
            and "runc" in info["Runtimes"]
            and str(info.get("CgroupVersion")) == "2"
            and "name=seccomp,profile=builtin" in info.get("SecurityOptions", [])
            and info.get("MemoryLimit")
            and info.get("PidsLimit"),
            "desktop_isolation_required",
        )
        return "runc"
    require(
        policy == "runsc" and info["OSType"] == "linux" and "runsc" in info["Runtimes"],
        "runsc_required",
    )
    return "runsc"


def reclaim(job):
    """Only delete resources created by this protocol for the supplied lease."""
    label = _job(job)
    host = _host()
    for kind in ("container", "volume"):
        cmd = [
            *host,
            kind,
            "ls",
            "--filter",
            "label=" + label,
            "--format",
            "{{.Names}}" if kind == "container" else "{{.Name}}",
        ]
        if kind == "container":
            cmd.append("--all")
        code, out, _ = _command(cmd, 10)
        require(not code, "cleanup_failed")
        for name in out.decode().splitlines():
            require(re.fullmatch("bisim-repo-[0-9a-f]{32}", name), "cleanup_failed")
            code, _, _ = _command([*host, kind, "rm", "--force", name], 10)
            require(not code, "cleanup_failed")


# Executed only inside the independently pinned observer. No workload library
# directories or project imports are on its Python search path.
_HELPER = r"""
import hashlib, http.client, json, os, pathlib, re, sqlite3, sys, time
from contextlib import closing
from pathlib import Path
mode=sys.argv[1]
data=sys.stdin.buffer
root=Path.cwd()
def check(ok):
    if not ok: raise ValueError()
def path(name):
    p=root/name
    check(name and not name.startswith("/") and not set(name.split("/"))&{"",".",".."})
    check(p.resolve()==p and root in p.parents)
    return p
def pairs(seq):
    d=dict(seq)
    check(len(d)==len(seq))
    return d
def json_object(seq):
    # Only parser-produced numbers can have a reserved key. Escape *all*
    # reserved and non-ASCII input keys, including escapes themselves.
    return pairs([(k if k.isascii() and not k.startswith("$") else "$key:"+k.encode().hex(), v)
                  for k,v in seq])
def number(text):
    check(len(text)<=256)
    if "." in text or "e" in text.lower(): return {"$decimal":text}
    value=int(text)
    return value if abs(value)<2**53 else {"$bigint":text}
def output(obj):
    raw=json.dumps(obj,allow_nan=False).encode()
    check(len(raw)<=1048576)
    sys.stdout.buffer.write(raw)
if mode=="probe":
    check(os.getuid()==10001 and not Path("/var/run/docker.sock").exists())
    check({p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
    check(not os.access("/",os.W_OK))
    if json.load(data).get("desktop"):
        status=dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
        check(int(status["Seccomp"])==2 and int(status["NoNewPrivs"])==1 and int(status["CapEff"],16)==0)
        cg=Path("/sys/fs/cgroup")
        check(int((cg/"memory.max").read_text())<=4*1024**3)
        check(int((cg/"pids.max").read_text())<=256)
        quota,period=map(int,(cg/"cpu.max").read_text().split())
        check(quota<=2*period)
    output({"ready":True})
elif mode=="stage":
    for line in iter(data.readline,b""):
        name,n,executable=json.loads(line)
        p=path(name)
        p.parent.mkdir(parents=True,exist_ok=True)
        raw=data.read(n)
        check(len(raw)==n)
        with p.open("xb") as f:
            f.write(raw)
        p.chmod(0o700 if executable else 0o600)
    output({})
elif mode=="artifact":
    digest=hashlib.sha256()
    count=0
    for folder,dirs,files in os.walk("/work"):
        dirs.sort()
        for name in sorted(files+dirs):
            p=Path(folder)/name
            count+=1
            check(count<=100000)
            info=p.lstat()
            digest.update(json.dumps([str(p),info.st_mode,info.st_size]).encode())
            if p.is_symlink(): digest.update(os.fsencode(os.readlink(p)))
            elif p.is_file():
                with p.open("rb") as f:
                    for block in iter(lambda:f.read(1048576),b""):
                        digest.update(block)
            else: check(p.is_dir())
    output({"artifact":digest.hexdigest()})
elif mode=="put":
    for name,content in json.load(data).items():
        p=path(name)
        p.parent.mkdir(parents=True,exist_ok=True)
        with p.open("xb") as f: f.write(content.encode())
    output({})
elif mode=="get":
    result={}
    for name in json.load(data):
        p=path(name)
        check(p.is_file() and p.stat().st_size<=1048576)
        with p.open("rb") as f: result[name]=f.read(1048577).decode()
    output(result)
elif mode=="sqlite":
    def ident(value):
        check(re.fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}",value))
        return '"'+value+'"'
    result={}
    readers=json.load(data)
    check(len({r["file"] for r in readers})==1)
    p=path(readers[0]["file"])
    check(p.is_file() and p.stat().st_size<=64*1024*1024)
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.executescript("PRAGMA trusted_schema=OFF; PRAGMA query_only=ON; BEGIN;")
        for reader in readers:
            table=reader["table"]
            check(any(n==table and k=="table" for _,n,k,*_ in db.execute("PRAGMA table_list")))
            cols=reader["columns"]
            order=reader["order"]
            check(cols and order and set(order)<=set(cols))
            keys=reader.get("identity",[])
            flags=reader.get("booleans",[])
            check(not keys or (2<=len(set(keys))==len(keys) and set(keys)<=set(order)))
            check(set(flags)<=set(cols) and len(set(cols))==len(cols))
            identities=set()
            def fields(name):
                check(any(n==name and k=="table" for _,n,k,*_ in db.execute("PRAGMA table_list")))
                return {r[1] for r in db.execute("PRAGMA table_xinfo("+ident(name)+")") if r[6]==0}
            projection={name:"a."+ident(name) for name in cols}
            tables=ident(table)+" AS a NOT INDEXED"
            join=reader.get("lookup")
            if join:
                # Read one parent by its declared primary key within this same cut.
                other=join["table"]
                check(join["local"] in fields(table) and set(join["columns"].values())<=fields(other))
                check([r[1] for r in db.execute("PRAGMA table_xinfo("+ident(other)+")") if r[5]]==[join["remote"]])
                tables+=" LEFT JOIN "+ident(other)+" AS b ON a."+ident(join["local"])+"=b."+ident(join["remote"])
                projection.update({alias:"b."+ident(name) for alias,name in join["columns"].items()})
            check(set(cols)<=fields(table)|set(join["columns"] if join else []))
            query="SELECT "+",".join(projection[c] for c in cols)+" FROM "+tables+" ORDER BY "+",".join(projection[c] for c in order)+" LIMIT 10001"
            rows=[]
            budget=1048576
            for row in db.execute(query):
                budget-=len(json.dumps(row))
                check(budget>=0 and len(rows)<10000)
                row=list(row)
                for field in flags:
                    index=cols.index(field)
                    check(type(row[index]) is int and row[index] in (0,1))
                    row[index]=bool(row[index])
                if keys:
                    key=tuple(row[cols.index(field)] for field in keys)
                    check(all(type(v) in (str,int) and v!="" for v in key) and key not in identities)
                    identities.add(key)
                rows.append(row)
            result[reader["id"]]=rows
    output(result)
elif mode in ("browser","probe_browser"):
    from playwright.sync_api import sync_playwright
    spec=json.load(data)
    origin="http://127.0.0.1:"+sys.argv[2]+"/"
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        if mode=="probe_browser":
            output({"ready":True})
        else:
            check(spec["path"].startswith("/") and not spec["path"].startswith("//"))
            actions=spec["body"]
            check(type(actions) is list and 1<=len(actions)<=32)
            context=browser.new_context(accept_downloads=False,service_workers="block",extra_http_headers=spec.get("headers",{}))
            context.route("**/*", lambda route: route.continue_() if
                          route.request.url.startswith(origin) else route.abort())
            context.set_default_timeout(5000)
            page=context.new_page()
            response=page.goto(origin+spec["path"][1:])
            reads=[]
            for action in actions:
                if action=={"action":"back"}:
                    check(page.go_back() is not None)
                    continue
                check(action["action"] in ("fill","click","read"))
                check(set(action)<=set(("action","role","name","handle","label","value")))
                if "label" in action:
                    check(not {"handle","role","name"}.intersection(action))
                    item=page.get_by_label(action["label"],exact=True)
                elif "handle" in action:
                    check("role" not in action and "name" not in action)
                    item=page.get_by_test_id(action["handle"])
                else:
                    item=page.get_by_role(action["role"],name=action["name"],exact=True)
                if action["action"]=="fill": item.fill(action["value"])
                if action["action"]=="click": item.click()
                if action["action"]=="read": reads.append(item.inner_text())
            output({"status":response.status,"body":reads})
            context.close()
        browser.close()
elif mode in ("http","ready"):
    spec=json.load(data)
    check(spec["path"].startswith("/") and not spec["path"].startswith("//"))
    end=time.monotonic()+85
    while True:
        try:
            conn=http.client.HTTPConnection("127.0.0.1",int(sys.argv[2]),timeout=10)
            body=json.dumps(spec["body"]).encode() if spec.get("body") is not None else None
            headers=spec.get("headers",{})
            if body is not None and not any(k.lower()=="content-type" for k in headers):
                headers["Content-Type"]="application/json"
            conn.request(spec.get("method","GET"),spec["path"],body,headers)
            reply=conn.getresponse()
            raw=reply.read(1048577)
            check(len(raw)<=1048576)
            if mode=="ready":
                if 200<=reply.status<300:
                    output({})
                    break
            else:
                result=dict(status=reply.status,body=None,has_body=bool(raw),headers=pairs([(k.lower(),v) for k,v in reply.getheaders()]))
                if raw and "json" in reply.getheader("Content-Type","").lower():
                    result["body"]=json.loads(raw.decode(),object_pairs_hook=json_object,
                        parse_float=number, parse_int=number, parse_constant=lambda _:check(False))
                elif raw:
                    result["body"]=raw.decode()
                output(result)
                break
        except (OSError,http.client.HTTPException):
            if mode!="ready": raise
        finally:
            conn.close()
        check(time.monotonic()<end)
        time.sleep(0.25)
else:
    raise ValueError()
"""


def _stage(path, resource, locks):
    from bisim.repo_intake import physical_mode, tree_digest

    require(tree_digest(path) == resource, "stale_tree")
    wire = bytearray()
    catalog = {}
    for file in sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix()):
        require(file.resolve() == file, "unsafe_path")
        if file.is_dir():
            continue
        name = file.relative_to(path).as_posix()
        require(file.is_file() and file.stat().st_nlink == 1, "unsafe_path")
        with file.open("rb") as stream:
            raw = stream.read(32 * LIMIT + 1)
        require(len(raw) <= 32 * LIMIT and len(wire) + len(raw) <= 300 * LIMIT, "input_limit")
        mode = physical_mode(file.stat())
        executable = mode == "100755"
        catalog[name] = [name, mode, len(raw), sha(raw)]
        wire.extend(pack([name, len(raw), executable]) + b"\n")
        wire.extend(raw)
    require(sha(b"".join(pack(r) + b"\n" for r in catalog.values())) == resource, "stale_tree")
    require(
        all(key in catalog and catalog[key][-1] == value for key, value in locks.items()),
        "lock_drift",
    )
    return wire


def _name():
    return "bisim-repo-" + secrets.token_hex(16)


class Worker:
    def __init__(self):
        self.host = None
        self.used = False
        self.bound = None
        self.next = {"describe"}
        self.cache = {}
        self.volume = _name()
        self.server = None
        self.port = 10000 + secrets.randbelow(50000)
        self.cwd = "/work"
        self.label = None
        self.event = None
        self.before = {}
        self.observers = {}

    def _run(self, *args, data=b"", allow_exit=False):
        remaining = (self.deadline - int(time.time() * 1000)) / 1000
        require(remaining > 0, "deadline_exceeded")
        code, out, err = _command([*self.host, *args], remaining, data)
        require(
            code == 0 or (allow_exit and 0 < code < 256 and code not in (125, 126, 127)),
            "worker_command_failed",
        )
        return code, out, err

    def _container(
        self,
        command,
        *,
        helper=False,
        mount="rw",
        network="none",
        detach=False,
        allow_exit=False,
        data=b"",
        cwd=None,
    ):
        require(command and command[0] and all(type(item) is str for item in command))
        name = _name()
        args = [
            "run",
            "--runtime=" + self.runtime,
            "--pull=never",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user=10001:10001",
            "--log-driver=none",
            "--memory=4g",
            "--memory-swap=4g",
            "--cpus=2",
            "--pids-limit=256",
            "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m",
            "--label",
            self.label,
            "--name",
            name,
            "--network",
            network,
            "--workdir",
            cwd or self.cwd,
            "--rm",
            "-d" if detach else "-i",
        ]
        if mount:
            args += [
                "--mount",
                f"type=volume,src={self.volume},dst=/work,volume-nocopy"
                + (",readonly" if mount == "ro" else ""),
            ]
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
            args.extend(["--env", key + "=", "--env", key.lower() + "="])
        if not helper:
            for key, value in self.profile["env"].items():
                require(
                    re.fullmatch("[A-Z][A-Z0-9_]{0,63}", key)
                    and not re.search("SECRET|TOKEN|PASSWORD|KEY|PROXY", key)
                )
                args.extend(["--env", key + "=" + value])
        image = self.observer if helper else self.profile["image"]
        args += ["--entrypoint", command[0], image, *command[1:]]
        self.used = True
        result = self._run(*args, allow_exit=allow_exit, data=data)
        return name if detach else result

    def _observe(self, mode, payload, **options):
        if self.server and mode in ("http", "ready", "sqlite"):
            # Reuse only the trusted observer within this one generation. The
            # HTTP observer has no volume. SQLite sees a read-only mount.
            key = "reader" if mode == "sqlite" else "client"
            if key not in self.observers:
                self.observers[key] = self._container(
                    ["python3", "-I", "-c", "import time;time.sleep(1800)"],
                    helper=True,
                    detach=True,
                    **options,
                )
            _, raw, _ = self._run(
                "exec",
                "-i",
                self.observers[key],
                "python3",
                "-I",
                "-c",
                _HELPER,
                mode,
                str(self.port),
                data=pack(payload),
            )
            return parse(raw)
        _, raw, _ = self._container(
            ["python3", "-I", "-c", _HELPER, mode, str(self.port)],
            helper=True,
            data=payload if isinstance(payload, bytearray) else pack(payload),
            **options,
        )
        return parse(raw)

    def _describe(self, params):
        self.host = _host()
        info = parse(self._run("info", "--format", "{{json .}}")[1])
        self.runtime = runtime(info)
        self.profile = params["profile"]
        self.observer = os.getenv("BISIM_OBSERVER_IMAGE", "")
        self.path = Path(params["path"])
        require(
            not params["path"] or (self.path.is_absolute() and self.path.resolve() == self.path)
        )
        self.channels = set(params["channels"])
        self.peer = params.get("database")
        port = self.profile.get("port")
        if port is not None:
            # The observer stays on loopback inside this generation's network namespace.
            require(
                type(port) is int and 1024 <= port <= 65535 and not (self.peer and port == 5432),
                "invalid_port",
            )
            self.port = port
        if self.peer is not None:
            require(
                self.bound[-2] in ("T", "M")
                and self.peer["name"] == "bisim-pg-" + self.job
                and re.fullmatch(
                    r"postgresql://app:[0-9a-f]{48}@127\.0\.0\.1:5432/trial_[0-9a-f]{16}\?sslmode=disable",
                    self.peer["dsn"],
                ),
                "database_required",
            )
            self.profile = {
                **self.profile,
                "env": {**self.profile["env"], "DATABASE_URL": self.peer["dsn"]},
            }
        require(self.channels <= set(CAPABILITIES["channels"]), "unsupported_channel")
        require(all(r["kind"] == "sqlite" for r in self.profile["readers"]), "unsupported_effect")
        if self.channels & {"http", "browser"}:
            require(
                self.profile["start"] and self.profile["ready"].startswith("/"), "start_required"
            )
        for image in [self.observer, self.profile["image"]]:
            require(re.fullmatch("sha256:[a-f0-9]{64}", image), "pinned_image_required")
            cfg = parse(self._run("image", "inspect", image, "--format", "{{json .}}")[1])
            require(
                cfg["Id"] == image and cfg["Os"] == "linux" and not cfg["Config"].get("Volumes"),
                "unsafe_image",
            )
        require(
            self._observe("probe", {"desktop": self.runtime == "runc"}, mount=None, cwd="/")
            == {"ready": True},
            "probe_failed",
        )
        if "browser" in self.channels:
            require(
                self._observe("probe_browser", {}, mount=None, cwd="/") == {"ready": True},
                "browser_unavailable",
            )
        self.config = sha(pack(params))

    def _provision(self, params):
        require(self.path.is_absolute() and self.config == sha(pack(params)), "profile_drift")
        source = _stage(self.path, self.resource, self.profile["locks"])
        self.used = True
        self._run(
            "volume",
            "create",
            "--driver",
            "local",
            "--label",
            self.label,
            "--opt",
            "type=tmpfs",
            "--opt",
            "device=tmpfs",
            "--opt",
            "o=rw,nodev,nosuid,size=4g,uid=10001,gid=10001,mode=0700",
            self.volume,
        )
        # Keep the tmpfs mounted between single-use build and action containers.
        self._container(
            ["python3", "-I", "-c", "import time; time.sleep(1800)"], helper=True, detach=True
        )
        self._observe("stage", source)
        root = self.profile["root"]
        if root != ".":
            from bisim.repo_intake import safe_path

            self.cwd = "/work/" + safe_path(root)

    def _invoke(self, data):
        channel = data["channel"]
        require(channel in self.channels, "unsupported_channel")
        if channel in ("http", "browser"):
            require(self.server is not None, "start_required")
            return self._observe(
                channel, data, network="container:" + self.server, mount=None, cwd="/"
            )
        if channel == "event":
            condition = data["body"]
            require(set(condition) == {"reader", "minimum", "timeout_ms"})
            sink = condition["reader"]
            require(
                sink in self.before
                and type(condition["minimum"]) is int
                and 1 <= condition["minimum"] <= 10000
                and type(condition["timeout_ms"]) is int
                and 1 <= condition["timeout_ms"] <= 25000,
                "invalid_completion",
            )
            self.event = (
                sink,
                len(self.before[sink]) + condition["minimum"],
                condition["timeout_ms"],
            )
        if data["files"]:
            self._observe("put", data["files"])
        require(self.profile["invoke"], "missing_entrypoint")
        code, out, err = self._container(
            [*self.profile["invoke"], *data["argv"]], data=data["stdin"].encode(), allow_exit=True
        )
        files = self._observe("get", data["outputs"], mount="ro") if data["outputs"] else {}
        return {"exit": code, "stdout": out.decode(), "stderr": err.decode(), "files": files}

    def execute(self, action, params):
        if action == "describe":
            self._describe(params)
        elif action == "provision":
            self._provision(params)
        elif action == "build":
            for command in self.profile["build"]:
                self._container(command)
            return self._observe("artifact", {}, mount="ro", cwd="/work")
        elif action == "start" and self.profile["start"]:
            command = [s.replace("{port}", str(self.port)) for s in self.profile["start"]]
            self.server = self._container(
                command,
                detach=True,
                network="container:" + self.peer["name"] if self.peer else "none",
            )
        elif action == "ready" and self.server:
            self._observe(
                "ready",
                {"path": self.profile["ready"]},
                network="container:" + self.server,
                mount=None,
                cwd="/",
            )
        elif action == "seed":
            for command in self.profile["seed"]:
                self._container(command)
        elif action in ("observe_before", "observe_after") and self.profile["readers"]:
            self.before = {}
            by_file = {}
            for reader in self.profile["readers"]:
                by_file.setdefault(reader["file"], []).append(reader)
            for readers in by_file.values():
                try:
                    self.before.update(self._observe("sqlite", readers, mount="ro"))
                except Gap:
                    # Salvage independent evidence but never certify a split cut.
                    if len(readers) > 1:
                        for reader in readers:
                            try:
                                self.before.update(self._observe("sqlite", [reader], mount="ro"))
                            except Gap:
                                pass
                        self.before["__split_cut__"] = True
            return self.before
        elif action == "invoke":
            return self._invoke(params)
        elif action == "await_completion" and self.event:
            sink, minimum, timeout = self.event
            self.event = None
            reader = next(r for r in self.profile["readers"] if r["id"] == sink)
            started = time.monotonic()
            while True:
                facts = self._observe("sqlite", [reader], mount="ro")
                if (time.monotonic() - started) * 1000 > timeout:
                    return {}
                if len(facts[sink]) >= minimum:
                    return facts
                time.sleep(0.1)
        elif action == "stop" and self.server:
            self._run("container", "rm", "--force", self.server)
            self.server = None
        elif action == "dispose":
            self.close()
        return {}

    def close(self):
        if self.used:
            reclaim(self.job)
            self.used = False
            self.server = None

    def respond(self, request):
        reply = {k: request.get(k) for k in ENVELOPE}
        reply.update(
            status="gap",
            capabilities={**CAPABILITIES, "isolation": os.getenv("BISIM_REPO_ISOLATION", "runsc")},
            receipt="",
            observed_refs={},
            gaps=[],
        )
        try:
            require(
                request.keys() == set(ENVELOPE) | {"input"} and request["protocol"] == "driver/v1"
            )
            require(request["release"] == sha(Path(__file__).read_bytes()), "release_drift")
            require(request["side"] in ("R1", "R2", "T", "M"))
            require(type(request["limit"]) is int and 0 < request["limit"] <= LIMIT)
            require(type(request["deadline_ms"]) is int)
            key = request["request_id"]
            signature = sha(pack(request))
            if key in self.cache:
                previous, result = self.cache[key]
                require(previous == signature, "request_conflict")
                return result
            require(len(self.cache) < 256, "request_limit")
            now = int(time.time() * 1000)
            action = request["action"]
            require(action in self.next, "invalid_lifecycle")
            self.deadline = min(
                request["deadline_ms"], now + {"build": 900000, "ready": 90000}.get(action, 30000)
            )
            require(self.deadline > now, "deadline_exceeded")
            bound = tuple(request[k] for k in ("resource", "job", "generation", "side", "release"))
            if self.bound is None:
                self.label = _job(request["job"])
                self.bound = bound
                self.resource, self.job = bound[:2]
            require(bound == self.bound, "generation_drift")
            facts = self.execute(action, request["input"])
            require(len(pack(facts)) <= request["limit"], "output_limit")
            receipt = facts["artifact"] if action == "build" else sha(pack([signature, facts]))
            reply.update(status="ok", receipt=receipt, observed_refs=facts)
            self.next = set() if action == "dispose" else {ORDER[ORDER.index(action) + 1]}
            if action == "describe":
                # Doctor checks the boundary and disconnects without provisioning.
                self.next.add("stop")
            if action == "observe_after":
                self.next.add("invoke")
            self.cache[key] = (signature, reply)
        except Exception as exc:  # noqa: BLE001 - never expose a worker diagnostic
            self.next = {"stop", "dispose"}
            reply["gaps"] = [str(exc) if isinstance(exc, Gap) else "driver_unavailable"]
            try:
                self.close()
            except Exception:  # noqa: BLE001 - fail closed on uncertain cleanup
                reply["gaps"].append("cleanup_failed")
        return reply


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--reclaim":
        reclaim(sys.argv[2])
        return
    require(len(sys.argv) == 1)
    worker = Worker()
    try:
        while raw := sys.stdin.buffer.readline(LIMIT + 1):
            require(len(raw) <= LIMIT and raw.endswith(b"\n"))
            reply = pack(worker.respond(parse(raw)), sort=False)
            require(len(reply) <= LIMIT)
            sys.stdout.buffer.write(reply + b"\n")
            sys.stdout.buffer.flush()
    finally:
        worker.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - private protocol has no diagnostic stream
        sys.exit(2)
