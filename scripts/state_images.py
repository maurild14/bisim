"""Prepare isolated C3 images from reviewed pins, without sending source to a build."""

import concurrent.futures
import hashlib
import json
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

try:
    import tomllib
except ImportError:
    import tomli as tomllib

LOCK = "972e98c565048230bd337df804eb6af98d3028730e9ea0b78936851f8a3d3706"
SOURCE = "python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d"
OBSERVER = "mcr.microsoft.com/playwright/python:v1.65.3-noble@sha256:480ed4660a817474a498c4d4f8cd58871a6d4354e57aa048d8ed53c3f2cc17f6"


def packages(data: bytes, observer=False):
    if hashlib.sha256(data).hexdigest() != LOCK:
        raise ValueError("Unreviewed dependency lock")
    items = {p["name"]: p for p in tomllib.loads(data.decode())["package"]}
    needed = set()
    queue = ["playwright"] if observer else ["linkding"]
    while queue:
        name = queue.pop()
        if name in needed:
            continue
        needed.add(name)
        queue.extend(d["name"] for d in items[name].get("dependencies", []))
    # The isolated web server uses Django's bundled runner. Production process
    # managers and OS-specific wheels for Windows are not installed.
    return [
        items[n] for n in sorted(needed - {"uwsgi", "supervisor", "colorama", "tzdata", "linkding"})
    ]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Unexpected redirect")


def fetch(url, size):
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(url, timeout=60) as resp:
        if resp.url != url:
            raise ValueError("Unexpected redirect")
        raw = resp.read(size + 1)
        if len(raw) > size:
            raise ValueError("Download limit")
        return raw


def wheel(folder, item, observer):
    version, name = item["version"], item["name"]
    info = json.loads(fetch(f"https://pypi.org/pypi/{name}/{version}/json", 4 << 20))
    if info["vulnerabilities"] or info["info"]["version"] != version:
        raise ValueError("Vulnerable dependency " + name + " " + version)
    digests = {v["url"]: v["digests"]["sha256"] for v in info["urls"] if not v["yanked"]}
    if observer and name == "greenlet":
        # The official browser image uses Python 3.12. Pin the same locked
        # version's 3.12 wheel separately from the Python 3.15 application.
        item["wheels"] = [
            {"url": url, "hash": "sha256:" + digest}
            for url, digest in digests.items()
            if digest == "975736b002ed080d124cf81a79cb7e05cb26d6b3f5c7a7b651c0fcce70353aa1"
        ]
    python = "312" if observer else "315"
    for w in item["wheels"]:
        url = w["url"]
        filename = url.rsplit("/", 1)[1]
        if not (
            filename.endswith("none-any.whl")
            or (
                "manylinux" in filename
                and filename.endswith("x86_64.whl")
                and any(
                    m in filename
                    for m in (f"-cp{python}-cp{python}-", "-py3-none-", "-cp311-abi3-")
                )
            )
        ):
            continue
        if not url.startswith("https://files.pythonhosted.org/") or not re.fullmatch(
            r"[\w.+-]+", filename
        ):
            raise ValueError("Unexpected wheel URL")
        if url not in digests or "sha256:" + digests[url] != w["hash"]:
            raise ValueError("Inconsistent PyPI metadata " + name)
        raw = fetch(url, 96 << 20)
        if hashlib.sha256(raw).hexdigest() != digests[url]:
            raise ValueError("Corrupt wheel " + name)
        (folder / filename).write_bytes(raw)
        return f"{name}=={version} --hash={w['hash']}"
    raise ValueError("Unavailable wheel " + name)


def build(lock, observer=False):
    image = OBSERVER if observer else SOURCE
    label = "bisim-browser:1" if observer else "bisim-state:1"
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            pins = list(
                pool.map(
                    lambda p: wheel(folder, p, observer), packages(lock.read_bytes(), observer)
                )
            )
        print(f"Verified {len(pins)} locked wheels", flush=True)
        (folder / "wheels.txt").write_text("\n".join(pins) + "\n")
        (folder / "Dockerfile").write_text(
            f"FROM {image}\n"
            "ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1\n"
            "COPY *.whl wheels.txt /wheels/\n"
            "RUN python3 -I -m pip install --no-index --no-cache-dir --find-links=/wheels --only-binary=:all: --require-hashes -r /wheels/wheels.txt && python3 -I -m pip check\n"
            "USER 10001:10001\n"
        )
        subprocess.run(
            ["docker", "build", "--network=none", "-t", label, str(folder)], check=True, timeout=400
        )
    subprocess.run(["docker", "image", "inspect", label, "--format", "{{.Id}}"], check=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--observer", action="store_true")
    opts = parser.parse_args()
    build(opts.lock, opts.observer)
