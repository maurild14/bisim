"""Rebuild the frozen C1 and C2 examples. Only these test inputs are authorized.

Private work directories and image IDs are kept out of the product package.
Dependency preparation gets signed or hash-locked inputs only. The toolchains
and native applications have no network while compiling the actual source.
"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path

from bisim.repo_intake import snapshot, tree_digest
from scripts.qualification_pack import MANIFEST, inputs, read
from scripts.repository_driver import runtime

GO = "golang@sha256:d8fb4fff81351d1107e8cf6e1e542e556dcb78bb55e70631c65813e4a4e685dd"
ALPINE = "alpine@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2"
PY = "python@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e"
PINS = {
    "jq": "6e49e255bd67e86219b31149365bd6e31c8d50ecbd91feaf7c3710280a522b28",
    "gojq": "e7a145f6d680ec2c1354b9cb24252cc0e00b922c32f0f6fce0af4b206313e2ea",
    "httpbin": "909a683a7598dae6fba39240314c502eeebdd2b547c963aea0fce21f66ce7fce",
    "go-httpbin": "4d7de3893b5f16b911d698d88a3a7e8539961b5127ea660390b66b04b9bb7ad3",
}
LOCKS = {
    "go.mod": "faf173abf8c2ca0481fe7ffbe38927fefcdd428b3f5b676b838d2b7d37b0d0b9",
    "go.sum": "d1ae1f0cbad37ea3fc938520f705115b00d92af1901c47611776933b1408e520",
    "requirements.txt": "27685897ecc48b6aeed9eaeeeee865a94ed3ad6d5dc39e6056493b72f787d2dd",
}
TOOLCHAINS = {
    "gojq": f"""FROM {GO}
WORKDIR /deps
COPY go.mod go.sum .
ENV GOTOOLCHAIN=local
RUN go mod download && go mod verify && go version
""",
    "jq": f"""FROM {ALPINE}
RUN apk add --no-cache build-base libtool flex bison autoconf automake oniguruma-dev && apk info -vv
""",
    "httpbin": f"""FROM {PY}
WORKDIR /deps
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.txt
ADD --checksum=sha256:ca098e10bfbb12f047acc6299cc70a33851943a746e550d86e65e60d4df245fb https://files.pythonhosted.org/packages/8a/e4/05e80adeadc39f171b51bd29b24a6d9838127f3aaa1b07c1501e662a8cee/flasgger-0.9.7.1.tar.gz /deps/flasgger.tar.gz
RUN --network=none python -m pip install --no-deps --no-index --no-build-isolation /deps/flasgger.tar.gz && python -m pip check
""",
}
BUILD = {
    "jq": """chmod +x scripts/version
mkdir -p vendor/oniguruma
sed -i '1c m4_define([jq_version], [0.0.0-0ae0618c])' configure.ac
autoreconf -fi
./configure --disable-shared --enable-static --disable-docs CFLAGS=-O1
make -j2 src/builtin.inc src/version.h src/config_opts.inc
make -j2 jq
cp jq /tmp/program""",
    "gojq": "go build -trimpath -mod=readonly -o /tmp/program ./cmd/gojq",
    "go-httpbin": "go build -trimpath -mod=readonly -o /tmp/program ./cmd/go-httpbin",
}
MUTATE = {
    "gojq": (
        "cli/cli.go",
        "if err := m.marshal(v, cli.outStream);",
        """if a, ok := v.([]any); ok && len(a)>1 { v = a[:len(a)-1] }
        if err := m.marshal(v, cli.outStream);""",
    ),
    "go-httpbin": (
        "httpbin/handlers.go",
        "writeJSON(http.StatusOK, w, &noBodyResponse{",
        """q := r.URL.Query()
    for k,v := range q { if len(v)>1 { q[k]=v[:1] } }
    r.URL.RawQuery=q.Encode()
    writeJSON(http.StatusOK, w, &noBodyResponse{""",
    ),
}


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def docker(*args, timeout=600, **kwargs):
    return subprocess.run(
        ["docker", *args], capture_output=True, timeout=timeout, check=True, **kwargs
    ).stdout


def image_id(name):
    result = docker("image", "inspect", "--format", "{{.Id}}", name).decode().strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", result):
        raise ValueError("Expected a local immutable image.")
    return result


def locked(root, name):
    """Only the reviewed bytes can enter a networked dependency build."""
    data = (root / name).read_bytes()
    if sha(data) != LOCKS[name]:
        raise ValueError("Dependency lock changed.")
    return data


def build_image(folder, recipe, *, offline=False):
    (folder / "Dockerfile").write_text(recipe, encoding="utf8", newline="\n")
    docker(
        "build",
        *(["--network=none"] if offline else []),
        "--iidfile",
        str(folder.parent / "image.id"),
        str(folder),
    )
    return image_id((folder.parent / "image.id").read_text().strip())


def prepare(name, root):
    if name == "go-httpbin":
        docker("pull", "--quiet", GO)
        return image_id(GO)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "context"
        folder.mkdir()
        if name == "gojq":
            for f in ("go.sum", "go.mod"):
                (folder / f).write_bytes(locked(root, f))
        if name == "httpbin":
            txt = locked(root, "requirements.txt").decode("utf8")
            txt = re.sub(r"(?m)^flasgger==.*\\\n.*\n", "", txt)
            txt += "\nsetuptools==84.2.1 --hash=sha256:ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2\n"
            (folder / "requirements.txt").write_text(txt, encoding="utf8", newline="\n")
        return build_image(folder, TOOLCHAINS[name])


def inject(name, root, out):
    file, old, new = MUTATE[name]
    shutil.copytree(root, out)
    path = out / file
    content = path.read_text(encoding="utf8")
    if old not in content:
        raise ValueError("Unexpected mutation preimage.")
    path.write_text(content.replace(old, new, 1), encoding="utf8", newline="\n")
    return out


def compile_binary(name, root, base):
    payload = io.BytesIO()
    before = tree_digest(root)
    with tarfile.open(fileobj=payload, mode="w") as archive:
        for item in sorted(root.rglob("*")):
            if item.is_file():
                archive.add(item, arcname=item.relative_to(root).as_posix(), recursive=False)
    if tree_digest(root) != before:
        raise ValueError("Source changed during staging.")
    job = "bisim-offline-" + uuid.uuid4().hex
    empty_proxy = [
        "--env=" + key + "="
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY", "NO_PROXY")
        for key in (var, var.lower())
    ]
    script = (
        """set -eu
cd /tmp
mkdir src
cd src
tar -xf -
export GOTOOLCHAIN=local GOPROXY=off CGO_ENABLED=0 GOCACHE=/tmp/cache HOME=/tmp GOMAXPROCS=2
(
"""
        + BUILD[name]
        + """
) >&2
test "$(wc -c < /tmp/program)" -le 33554432
cat /tmp/program"""
    )
    try:
        binary = docker(
            "run",
            "--rm",
            "-i",
            "--name",
            job,
            "--pull=never",
            "--read-only",
            "--network=none",
            "--log-driver=none",
            *empty_proxy,
            "--user=10001:10001",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=128",
            "--memory=2g",
            "--memory-swap=2g",
            "--cpus=2",
            "--tmpfs=/tmp:rw,nosuid,nodev,exec,size=1g",
            "--entrypoint=/bin/sh",
            base,
            "-c",
            script,
            input=payload.getvalue(),
        )
    except subprocess.TimeoutExpired:
        docker("rm", "-f", job)
        raise
    if not binary.startswith(b"\x7fELF") or len(binary) > 33554432:
        raise ValueError("Unexpected build output.")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "context"
        folder.mkdir()
        (folder / "program").write_bytes(binary)
        recipe = f"FROM {ALPINE}\n"
        if name == "jq":
            recipe += "RUN apk add --no-cache oniguruma=6.9.10-r0\n"
        recipe += "COPY --chmod=0555 program /opt/program\n"
        image = build_image(folder, recipe, offline=name != "jq")
    return image, sha(binary)


def assemble(name, root, out, *, fault=False):
    if tree_digest(root) != PINS[name]:
        raise ValueError("A reviewed Windows materialization at the original pin is required.")
    toolchain = prepare(name, root)
    if tree_digest(root) != PINS[name]:
        raise ValueError("Source changed during dependency preparation.")
    if fault:
        root = inject(name, root, out / (name + "-fault-" + uuid.uuid4().hex))
    pin = tree_digest(root)
    artifact = None
    if name == "httpbin":
        image = toolchain
        env = {
            "start": [
                "python",
                "-m",
                "flask",
                "--app",
                "httpbin:app",
                "run",
                "--no-reload",
                "--port",
                "{port}",
            ],
            "ready": "/get",
        }
    else:
        image, artifact = compile_binary(name, root, toolchain)
        env = {"build": [["cp", "/opt/program", "/work/program"]]}
        if name == "go-httpbin":
            env.update(
                start=["/work/program", "-host", "127.0.0.1", "-port", "{port}"], ready="/get"
            )
        else:
            env.update(invoke=["/work/program"])
    if pin != tree_digest(root):
        raise ValueError("Source changed during build.")
    env.update(
        image=image,
        locks={
            p.relative_to(root).as_posix(): sha(p.read_bytes())
            for p in sorted(root.rglob("*"))
            if p.is_file()
        },
    )
    return {
        "root": str(root),
        "digest": pin,
        "toolchain": toolchain,
        "artifact": artifact,
        "env": env,
    }


def acquire(name, out):
    repo = inputs(read(MANIFEST))[name.replace("-", "_")]
    root = out / ("snapshot-" + name)
    if not root.exists():
        source = snapshot(
            "https://github.com/" + repo["github"], root, ref=repo["commit"], fetch=True
        )
        if source["revision"] != repo["commit"]:
            raise ValueError("Unexpected upstream revision.")
    return root


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", choices=PINS)
    p.add_argument("input", type=Path, nargs="?")
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--fault", action="store_true")
    p.add_argument("--confirm", action="store_true", required=True)
    a = p.parse_args()
    if a.fetch == bool(a.input) or (a.fault and a.project not in MUTATE):
        p.error("Choose an input directory or --fetch. Faults are available for the Go targets.")
    if (
        os.name != "nt"
        or os.getenv("BISIM_REPO_ISOLATION") != "desktop"
        or not docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(
            b"npipe:////./pipe/"
        )
        or os.getenv("DOCKER_HOST")
    ):
        raise ValueError("Choose desktop isolation with a local Windows Docker Desktop engine.")
    runtime(json.loads(docker("info", "--format", "{{json .}}")))
    out = a.out.resolve()
    if out.is_relative_to(Path(__file__).resolve().parents[1]) or (
        a.input and out.is_relative_to(a.input.resolve())
    ):
        raise ValueError("Choose a new private output directory outside the input and Bisim.")
    out.mkdir(parents=True, exist_ok=True)
    key = a.project + ("-fault" if a.fault else "")
    record = out / (key + ".json")
    if record.exists():
        raise ValueError("Existing receipt. Use a different output directory for a rebuild.")
    root = a.input.resolve() if a.input else acquire(a.project, out)
    item = assemble(a.project, root, out, fault=a.fault)
    with record.open("x", encoding="utf8") as stream:
        json.dump(item, stream)
    print(key, item["digest"], item["env"]["image"], item["artifact"])


if __name__ == "__main__":
    main()
