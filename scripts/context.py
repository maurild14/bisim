"""Check Bisim's documentation and agent guides offline."""

import argparse
import posixpath
import re
from collections.abc import Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
INDEX = "docs/README.md"
PLAN = "docs/implementation.md"
PRINCIPLES = ("Privacy and security", "Let the design speak for itself", "English")
LINK = re.compile(r"!?\[[^\]\n]*\]\(([^)\n]+)\)")


def check_guides(sync: bool) -> None:
    source = ROOT / "AGENTS.md"
    mirror = ROOT / "CLAUDE.md"
    if source.is_symlink() or not source.is_file() or mirror.is_symlink():
        raise SystemExit("Use regular files in the repository root for both guides.")
    if mirror.exists() and not mirror.is_file():
        raise SystemExit("CLAUDE.md must be a regular file.")

    content = source.read_bytes()
    opening = re.split(r"^##\s", content.decode("utf-8"), maxsplit=1, flags=re.MULTILINE)[0]
    for phrase in PRINCIPLES:
        if phrase not in opening:
            raise SystemExit(f'Keep "{phrase}" in the opening of AGENTS.md.')
    if mirror.is_file() and mirror.read_bytes() == content:
        return
    if not sync:
        raise SystemExit("Review the guide differences and run python scripts/context.py --sync.")

    # Replace the directory entry so interrupted writes cannot truncate the guide.
    temporary = None
    try:
        with NamedTemporaryFile(dir=ROOT, delete=False) as output:
            temporary = Path(output.name)
            output.write(content)
        temporary.replace(mirror)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def headings(markdown: str) -> set[str]:
    titles = re.findall(r"^#{1,6} +(.+)$", markdown, re.MULTILINE)
    return {re.sub(r"[^\w -]", "", title.lower().strip()).replace(" ", "-") for title in titles}


def local_links(name: str, body: str) -> Iterator[tuple[int, str, str]]:
    directory = posixpath.dirname(name)
    for number, line in enumerate(body.splitlines(), 1):
        for link in LINK.findall(line):
            if link.startswith("https://"):
                continue
            path, _, anchor = link.partition("#")
            target = posixpath.join(directory, unquote(path)) if path else name
            yield number, posixpath.normpath(target), unquote(anchor)


def check_docs() -> None:
    # Match relative names exactly even on case-insensitive filesystems.
    files = {
        path.relative_to(ROOT).as_posix(): path
        for pattern in (
            "*",
            "docs/**/*",
            ".github/**/*",
            "scripts/*",
            "tests/*",
            "tests/clients/package*.json",
            "tests/rewrite-images/*/Dockerfile",
            "bisim/*.py",
            "bisim/schemas/*.json",
            "runtime/*",
            "viewer/*",
            "viewer/src/*",
            "viewer/tests/*",
            "examples/*",
            "examples/store/**/*.js",
            "examples/python-store/checkout.py",
            "examples/python-store/templates/checkout.html",
        )
        for path in ROOT.glob(pattern)
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT)
    }
    docs = {
        name: path.read_text(encoding="utf-8")
        for name, path in files.items()
        if name.endswith(".md")
    }
    errors = []
    if INDEX not in docs:
        errors.append(f"Missing documentation index {INDEX}.")
    phases = re.findall(r"^## Phase +(.+)$", docs.get(PLAN, ""), re.MULTILINE)
    if phases != ["1", "2", "3", "4", "5"]:
        errors.append(f"{PLAN} must list phases 1 through 5 exactly once, in order.")

    indexed = set()
    anchors = {name: headings(body) for name, body in docs.items()}
    for name, body in docs.items():
        for number, target, anchor in local_links(name, body):
            if target not in files:
                errors.append(f"{name} line {number} has a broken local link.")
            elif anchor and anchor not in anchors.get(target, set()):
                errors.append(f"{name} line {number} links to a missing heading in {target}.")
            if name == INDEX:
                indexed.add(target)

    for name in docs:
        if name.startswith("docs/") and name != INDEX and name not in indexed:
            errors.append(f"Link {name} directly from {INDEX}.")
    if errors:
        raise SystemExit("\n".join(sorted(errors)))
    print(f"OK | {len(docs)} Markdown files | identical guides | local links | 5 phases")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help="Refresh CLAUDE.md only if it differs.")
    args = parser.parse_args()
    try:
        check_guides(args.sync)
        check_docs()
    except (OSError, UnicodeError) as error:
        # Public logs must not expose machine-specific paths or file contents.
        raise SystemExit("Check file permissions and UTF-8 encoding in the repository.") from error


if __name__ == "__main__":
    main()
