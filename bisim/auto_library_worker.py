"""One isolated library generation. Only the selected side and stimuli enter the worker."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path

from .rehearsal import canonical
from .repo_images import IMAGES
from .repo_store import Denied, digest, load, require
from .workload_env import clean_env

# The controller consumes untrusted observations. There are no expected values,
# reference files or credentials in a candidate process. No cross-generation cache.
_NODE_SUITE = r"""
function runSuite(tests, run) {
  for (const [path,body] of Object.entries(tests)) {
    mkdirSync(dirname('suite/'+path),{recursive:true});
    writeFileSync('suite/'+path,Buffer.from(body,'base64'),{flag:'wx'});
  }
  if (!Array.isArray(run) || run[0]!=='--test' || run.length<2) throw Error('no tests');
  // Exactly the published command, from the candidate root.
  const out=execFileSync(process.execPath,run,{cwd:'suite',encoding:'utf8',timeout:15000,
      stdio:['ignore','pipe','ignore']});
  // A file without tests still reports one passing entry named after the file. Count leaf tests only.
  const leaf=[...out.matchAll(/^\s*\u2714 (.+) \([\d.]+m?s\)\s*$/gm)].filter(m=>!run.includes(m[1]));
  const failed=Number((out.match(/^\u2139 fail (\d+)/m)||[0,0])[1]);
  if (!leaf.length || failed) throw Error('no executed tests');
}
"""

_NODE = r"""
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {dirname} from "node:path";
import {execFileSync} from "node:child_process";
import {Buffer} from "node:buffer";
const {files,cases,entry,install,tests,run} = JSON.parse(readFileSync(0,"utf8"));
const bytes = h => Uint8Array.from(Buffer.from(h, "hex"));
function decode(v) {
  if (Array.isArray(v)) return v.map(decode);
  if (v && typeof v === 'object') {
    if (Object.hasOwn(v,'$bytes')) return bytes(v.$bytes);
    if (Object.hasOwn(v,'$integer')) return BigInt(v.$integer);
    if (Object.hasOwn(v,'$decimal')) throw Error('exact decimal unsupported');
    return Object.fromEntries(Object.entries(v).map(([k,x])=>[k,decode(x)]));
  }
  return v;
}
function encode(v) {
  if (v instanceof Uint8Array) return {$bytes:Buffer.from(v).toString("hex")};
  if (typeof v === 'bigint') return {$integer:String(v)};
  if (v === undefined) return {$missing:true};
  if (typeof v === 'number' && !Number.isSafeInteger(v)) throw Error();
  if (Array.isArray(v)) return v.map(encode);
  if (v && typeof v === 'object') {
    if (Object.getPrototypeOf(v)!==Object.prototype ||
        Object.keys(v).some(k=>k.startsWith('$'))) throw Error();
    return Object.fromEntries(Object.entries(v).map(([k,x])=>[k,encode(x)]));
  }
  if (v!==null && !['number','string','boolean'].includes(typeof v)) throw Error();
  return v;
}
%SUITE%
for (const [path,data] of Object.entries(files)) {
  mkdirSync(dirname('lib/'+path),{recursive:true});
  writeFileSync('lib/'+path, Buffer.from(data,'base64'),{flag:'wx'});
}
if (install) {
  execFileSync('/usr/local/bin/npm',['install','--offline','--ignore-scripts','--install-links',
      '--no-audit','--no-fund','./lib'],{stdio:'ignore'});
}
if (tests) {
  runSuite(tests, run);
  process.stdout.write('{"value":true}\n');
  process.exitCode=0;
} else {
const call=(await import(install?'rewrite':'./lib/'+entry)).default;
if (typeof call!=='function') throw Error();
for (const args of cases) {
  const values=args.map(decode);
  let result;
  try {result={value:await call(...values)}} catch(e) {
    if(!['Error','TypeError','RangeError','SyntaxError'].includes(e?.name)) throw Error();
    result={error:e.name};
  }
  if(Object.hasOwn(result,'value')) result.value=encode(result.value);
  process.stdout.write(JSON.stringify(result)+'\n');
}
}
"""

_PY_SUITE = r"""
import os, re
for path,body in payload["tests"].items():
    dest=Path('suite')/path
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(base64.b64decode(body))
run=payload["run"]
if run[:2]!=["-m","unittest"] or len(run)<3: raise ValueError()
# Exactly the published command, from the candidate root.
done=subprocess.run([sys.executable,*run],cwd='suite',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
    timeout=40,env={**os.environ,'PYTHONPATH':'/tmp/site','PYTHONDONTWRITEBYTECODE':'1'})
text=done.stdout.decode('utf-8','replace')
ran=re.search(r"^Ran (\d+) tests? in",text,re.M)
skipped=re.search(r"skipped=(\d+)",text)
if done.returncode or not ran or int(ran[1])<=int(skipped[1] if skipped else 0): raise ValueError()
print('{"value":true}',flush=True)
sys.exit()
"""

_PYTHON = r"""
import base64, decimal, json, subprocess, sys
from pathlib import Path
payload=json.load(sys.stdin)
name='rewrite-0.1.0-py3-none-any.whl'
Path(name).write_bytes(base64.b64decode(payload['wheel']))
subprocess.run([sys.executable, '-I', '-m', 'pip', 'install', '--isolated', '--no-deps',
    '--no-index', '--no-cache-dir', '--no-compile', '--target', '/tmp/site', name],
    check=True,stdout=subprocess.DEVNULL)
sys.path.append('/tmp/site')
if "tests" in payload:
%PYSUITE%
from rewrite import invoke
if not callable(invoke): raise ValueError()
def decode(v):
    if type(v) is list: return list(map(decode,v))
    if type(v) is dict:
        if '$bytes' in v: return bytes.fromhex(v['$bytes'])
        if '$integer' in v: return int(v['$integer'])
        if '$decimal' in v: return decimal.Decimal(v['$decimal'])
        return {k:decode(x) for k,x in v.items()}
    return v
def encode(v):
    if type(v) is int and abs(v)>=2**53: return {'$integer':str(v)}
    if type(v) in (bytes,bytearray): return {'$bytes':v.hex()}
    if type(v) is decimal.Decimal: return {'$decimal':str(v)}
    if type(v) is list: return list(map(encode,v))
    if type(v) is dict and all(type(k) is str and not k.startswith('$') for k in v):
        return {k:encode(x) for k,x in v.items()}
    if v is not None and type(v) not in (bool,int,str): raise ValueError()
    return v
errors={TypeError:'TypeError',ValueError:'RangeError',SyntaxError:'SyntaxError',
        RuntimeError:'Error',Exception:'Error'}
for args in payload['cases']:
    values=list(map(decode,args))
    try: value=invoke(*values)
    except Exception as exc: result={'error':errors[type(exc)]}
    else: result={'value':encode(value)}
    print(json.dumps(result,allow_nan=False),flush=True)
"""


_NODE = _NODE.replace("%SUITE%", _NODE_SUITE)
_PYTHON = _PYTHON.replace(
    "%PYSUITE%", "\n".join("    " + x for x in _PY_SUITE.strip().splitlines())
)


def _inspect(cmd):
    try:
        return (
            subprocess.check_output(
                cmd,
                stderr=subprocess.DEVNULL,
                timeout=10,
                env=clean_env(docker_config=False),
            )
            .decode()
            .strip()
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise Denied("qualified_worker_required") from None


def _socket():
    endpoint = _inspect(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    require(
        endpoint.startswith(("unix:///", "npipe:////./pipe/"))
        and os.getenv("DOCKER_HOST", endpoint) == endpoint,
        "local_socket_required",
    )
    return ["docker", "--host", endpoint]


def _observe(row):
    value = load(row)
    require(
        type(value) is dict
        and (
            set(value) == {"value"}
            or (
                set(value) == {"error"}
                and value["error"] in ("Error", "RangeError", "TypeError", "SyntaxError")
            )
        ),
        "invalid_observation",
    )
    return value


class Worker:
    def __init__(self, desktop, cancel, observed):
        self.runtime = "runc" if desktop else "runsc"
        self.cancel, self.observed = cancel, observed
        self.host = _socket()
        info = json.loads(_inspect(self.host + ["info", "--format", "{{json .}}"]))
        require(info["OSType"] == "linux" and self.runtime in info["Runtimes"], "runsc_required")
        if desktop:
            require(
                info.get("OperatingSystem") == "Docker Desktop"
                and str(info.get("CgroupVersion")) == "2"
                and "name=seccomp,profile=builtin" in info.get("SecurityOptions", [])
                and info.get("MemoryLimit")
                and info.get("PidsLimit"),
                "desktop_isolation_required",
            )
        self.identity = digest(
            {
                "worker": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "engine": info["ServerVersion"],
                "runtime": self.runtime,
                "arch": info["Architecture"],
                "node": IMAGES["javascript"],
                "python": IMAGES["python"],
            }
        )

    def run(self, side, language, payload):
        require(not self.cancel(), "cancelled")
        name = "bisim-library-" + secrets.token_hex(16)
        python = language == "python"
        command = (
            ["python3", "-I", "-B", "-c", _PYTHON]
            if python
            else ["node", "--input-type=module", "-e", _NODE]
        )
        args = [
            *self.host,
            "run",
            "--rm",
            "--name",
            name,
            "--label",
            "org.bisim.library=1",
            "--pull=never",
            "--runtime",
            self.runtime,
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=48",
            "--memory=256m",
            "--memory-swap=256m",
            "--cpus=1",
            "--user=10001:10001",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777",
            "--workdir=/tmp",
            "--env=HOME=/tmp",
            # Docker CLI proxy configuration can inject credential-bearing URLs
            # even when the container itself has no network.
            *[
                "--env=" + key + "="
                for name in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY", "NO_PROXY")
                for key in (name, name.lower())
            ],
            "--log-driver=none",
            "-i",
            "--entrypoint",
            command[0],
            IMAGES[language],
            *command[1:],
        ]
        readings = []
        error = []
        raw = canonical(payload)
        end = time.monotonic() + 45
        with subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=clean_env(),
        ) as proc:

            def exchange():
                try:
                    proc.stdin.write(raw)
                    proc.stdin.close()
                    while row := proc.stdout.readline(4097):
                        index = len(readings)
                        if (
                            index >= len(payload["cases"])
                            or len(row) > 4096
                            or not row.endswith(b"\n")
                        ):
                            error.append("invalid_observation")
                            return
                        reading = _observe(row)
                        self.observed(
                            {
                                "side": side,
                                "generation": name[14:],
                                "case": digest(payload["cases"][index]),
                                "result": digest(reading),
                                "reading": reading,
                                "at_ms": time.time_ns() // 1_000_000,
                            }
                        )
                        readings.append(reading)
                except (BrokenPipeError, OSError):
                    error.append("worker_lost")
                except Exception:  # noqa: BLE001 - refuse untrusted readings
                    error.append("invalid_observation")

            stream = threading.Thread(target=exchange, daemon=True)
            stream.start()
            try:
                while proc.poll() is None or stream.is_alive():
                    require(not self.cancel(), "cancelled")
                    require(time.monotonic() < end, "deadline_exceeded")
                    require(not error, error[0] if error else "worker_lost")
                    time.sleep(0.05)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    subprocess.run(
                        self.host + ["rm", "-f", name],
                        timeout=10,
                        check=False,
                        capture_output=True,
                        env=clean_env(),
                    )
                stream.join(timeout=5)
            require(not error, error[0] if error else "worker_lost")
            require(proc.returncode != 125, "pinned_image_required")
            require(
                not proc.returncode and len(readings) == len(payload["cases"]), side + "_failed"
            )
        return readings
