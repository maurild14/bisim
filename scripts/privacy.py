"""Check the prospective public tree or a built wheel without printing matches or paths."""

import argparse
import hashlib
import os
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 8 * 1024 * 1024
PRIVATE = re.compile(
    rb"(?i)(?:[a-z]:[\\/]+users[\\/]|/(?:users|home)/[^/\s]+/|"
    rb"\b[\w.+-]+@(?:gmail|outlook|hotmail|icloud|protonmail)\.com\b|"
    rb"@users\.noreply\.github\.com|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    rb"\b(?:gh[pousr]_|github_pat_|sk-proj-)[a-z0-9_-]{24,})"
)


def git(*args):
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, check=True, timeout=30
    ).stdout


def suspect(name, data, markers):
    normalized = (name.encode("utf8") + b"\n" + data).lower()
    if any(marker in normalized for marker in markers):
        return True
    if name == "bisim/web/notices.txt":
        # Preserve the exact reviewed clsx and react-remove-scroll-bar copyright lines.
        reviewed = {
            "384d17b1d79699b14c3b5573bf11ff5f4b2cf41ca7f0bd52bf8238e7edcc517d",
            "c7da30da2bd9914b7d132c0afff0200057da47f3e5a746d08110fa62c6764cad",
        }
        normalized = b"\n".join(
            line for line in data.splitlines() if hashlib.sha256(line).hexdigest() not in reviewed
        )
    if PRIVATE.search(normalized):
        return True
    if name.lower().endswith(".png"):
        # Restrict public figures to pixel data and color/display information.
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return True
        offset = 8
        while offset < len(data):
            length = int.from_bytes(data[offset : offset + 4], "big")
            tag = data[offset + 4 : offset + 8]
            if tag not in (
                b"IHDR",
                b"IDAT",
                b"IEND",
                b"PLTE",
                b"tRNS",
                b"sRGB",
                b"pHYs",
                b"gAMA",
                b"cHRM",
            ):
                return True
            offset += length + 12
            if tag == b"IEND":
                return offset != len(data)
        return True
    return False


def tree():
    for raw in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0"):
        if not raw:
            continue
        name = os.fsdecode(raw)
        path = ROOT / name
        if (
            path.is_symlink()
            or path.resolve() != path
            or not path.is_file()
            or path.stat().st_size > LIMIT
        ):
            raise ValueError
        yield name, path.read_bytes()


def wheel(path):
    with zipfile.ZipFile(path) as archive:
        if archive.comment or sum(info.file_size for info in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError
        for info in archive.infolist():
            if info.comment or info.file_size > LIMIT:
                raise ValueError
            yield info.filename, archive.read(info)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    markers = [
        v.strip().lower().encode()
        for v in os.getenv("BISIM_PRIVATE_MARKERS", "").splitlines()
        if v.strip()
    ]
    try:
        count = hits = 0
        for name, data in wheel(args.wheel) if args.wheel else tree():
            count += 1
            hits += suspect(name, data, markers)
        if not count or hits:
            raise SystemExit(f"Hold publication. Review {hits} flagged files privately.")
        print(f"Checked {count} files. No configured identity markers found.")
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile):
        raise SystemExit("Hold publication. The privacy scan could not finish.") from None


if __name__ == "__main__":
    main()
