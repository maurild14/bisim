"""Check the prospective public tree or a built wheel without printing matches or paths."""

import argparse
import hashlib
import io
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


def data_source(path, markers):
    """Build a history-free, reproducible source kit from an explicit allowlist."""
    files = [
        "LICENSE",
        "docs/engineering/data-source.md",
        "examples/data-plan.json",
        "bisim/__init__.py",
        "bisim/schemas/data-plan.json",
        "bisim/data_mapping.py",
        "bisim/data_compare.py",
        "bisim/data_readers.py",
        "bisim/data_server_reader.py",
        "bisim/data_evidence.py",
        "bisim/data_demo.py",
        "scripts/data_benchmark.py",
        "tests/test_data_mapping.py",
        "tests/test_data_compare.py",
        "tests/test_data_readers.py",
    ]
    source_archive(path, markers, files, "docs/engineering/data-source.md")


def application_source(path, markers, *, transfer=False):
    """Package only reviewed code, viewer resources and synthetic tests."""
    modules = """
    __init__ __main__ adapters application application_cli application_plan application_runtime
    application_store bridge checkout cli comparison connections coordinator data_cli data_compare
    data_demo data_evidence data_mapping data_readers data_server_reader diagnostics disclosure
    discovery discovery_cli discovery_import discovery_observations discovery_reference discovery_study
    evaluator harness installation inventory migration project proposal_tools protocol registry
    rehearsal repair repair_patch reproduction review sandbox session shared shared_queue shared_runner
    source viewer worker transfer transfer_cli transfer_incremental transfer_offline
    transfer_plan transfer_postgres transfer_verify
    """
    components = """
    agents.tsx api.ts application.css application.tsx compare.tsx data.css data.tsx discovery.tsx
    flow.ts history.tsx home.tsx identity.tsx migration.css migration.tsx model.ts parts.tsx
    progress.tsx project.tsx rehearsal.css rehearsal.tsx repair.css repair.tsx report.tsx save.ts
    styles.css transfer.tsx ui.tsx viewer.tsx
    """
    files = [
        "LICENSE",
        "pyproject.toml",
        "docs/agents/application.md",
        "tests/test_application.py",
        "tests/test_application_plan.py",
        "tests/test_application_runtime.py",
        *(f"bisim/{name}.py" for name in modules.split()),
        *(f"viewer/src/{name}" for name in components.split()),
        "viewer/build.mjs",
        "viewer/tsconfig.json",
        "viewer/package.json",
        "viewer/package-lock.json",
        "viewer/LICENSE.shadcn",
        "viewer/LICENSE.arc",
        "bisim/schemas/application-bundle.json",
        "bisim/schemas/application-spec.json",
        "bisim/schemas/transfer-bundle.json",
        "bisim/web/index.html",
        "bisim/web/styles.css",
        "bisim/web/viewer.js",
        "bisim/web/notices.txt",
    ]
    guide = "docs/agents/application.md"
    if transfer:
        guide = "docs/engineering/transfer.md"
        files.extend(
            [
                guide,
                "docs/engineering/transfer-incremental.md",
                "tests/test_transfer.py",
                "tests/test_transfer_offline.py",
                "tests/test_transfer_incremental.py",
                "tests/test_transfer_study.py",
            ]
        )
    source_archive(path, markers, files, guide)


def source_archive(path, markers, files, guide):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name in sorted(files):
            item = ROOT / name
            if (
                item.resolve() != item
                or not item.is_file()
                or item.stat().st_nlink != 1
                or item.stat().st_size > LIMIT
            ):
                raise ValueError
            body = item.read_bytes().replace(b"\r\n", b"\n")
            if suspect(name, body, markers):
                raise ValueError
            info = zipfile.ZipInfo("README.md" if name == guide else name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, body)
    if path.suffix != ".zip":
        raise ValueError
    with path.open("xb") as output:
        output.write(stream.getvalue())
    print(f"Checked and packaged {len(files)} source files without Git history.")


def check_history(markers):
    """Report only counts. Even a masked address can identify an account."""
    current = [git("var", name) for name in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")]
    log = git("log", "--all", "--format=%an %ae %cn %ce %B%x00").split(b"\0")
    hits = sum(suspect("", entry, markers) for entry in log if entry.strip())
    configured = sum(suspect("", entry, markers) for entry in current)
    if configured or hits:
        raise SystemExit(
            f"Hold publication. Review {configured} current identities and {hits} commits privately."
        )
    print("No configured markers in current identities or local commit metadata.")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--wheel", type=Path)
    mode.add_argument(
        "--history", action="store_true", help="Check local Git identities and commits"
    )
    mode.add_argument(
        "--data-source", type=Path, help="Write the standalone source kit to a new ZIP"
    )
    mode.add_argument(
        "--application-source", type=Path, help="Package the library migration and built viewer"
    )
    mode.add_argument(
        "--transfer-source",
        type=Path,
        help="Package the synthetic transfer lab without Git history",
    )
    args = parser.parse_args()
    markers = [
        v.strip().lower().encode()
        for v in os.getenv("BISIM_PRIVATE_MARKERS", "").splitlines()
        if v.strip()
    ]
    try:
        if args.history:
            return check_history(markers)
        if args.data_source:
            return data_source(args.data_source, markers)
        if args.application_source:
            return application_source(args.application_source, markers)
        if args.transfer_source:
            return application_source(args.transfer_source, markers, transfer=True)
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
