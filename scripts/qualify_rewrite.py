"""Generate a private, reviewer-editable standalone CLI rewrite exercise."""

import argparse
import json
from copy import deepcopy
from pathlib import Path

from scripts.qualification_pack import format_bytes


def groups():
    # One fresh disposable workspace per group. Each invocation is a new
    # process. Inputs in the same group are independent and file-free.
    rows = format_bytes()[0]["cases"]
    groups = []
    for kind in ("control", "counterexample", "challenge"):
        same = [row for row in rows if row["kind"] == kind]
        group = {**same[0], "id": kind, "steps": [], "rules": []}
        for i in range(16):
            case = deepcopy(same[i % len(same)])
            step = case["steps"][0]
            step["id"] = "sample" + str(i)
            group["steps"].append(step)
            for rule in case["rules"]:
                rule.update(step=step["id"], id=rule["id"] + str(i))
                group["rules"].append(rule)
        groups.append(group)
    return groups


def exercise(source, target, release):
    profile = {
        "schema": "runner-profile/v1",
        "release": release,
        "source": {"image": source, "invoke": ["node", "cli.js"]},
        "target": {
            "image": target,
            "build": [
                [
                    "python",
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-build-isolation",
                    "--no-index",
                    "--no-deps",
                    "--no-cache-dir",
                    "--target=/work/dist-install",
                    ".",
                ],
                ["python", "-m", "unittest", "discover"],
            ],
            "env": {
                "PYTHONPATH": "/work/dist-install",
                "HOME": "/tmp",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            "invoke": ["/work/dist-install/bin/pretty-bytes"],
        },
    }
    task = {
        "id": "formatter",
        "operations": ["format"],
        "files": ["formatter.py", "pyproject.toml", "README.md", "test_formatter.py"],
        "context": (
            "Implement an independent Python 3.12+ standard library CLI pretty-bytes version 3.0.0. "
            'Use setuptools.build_meta, explicit py-modules=["formatter"], project.scripts pretty-bytes = formatter:main. '
            "No dependencies. Usage: pretty-bytes <number> or pipe a number via stdin. Argument wins. "
            "No argument with terminal prints Specify a number on stderr and exits 1. Empty piped input means zero. "
            "Trim whitespace, support scientific notation, negatives, --help and --version (3.0.0). Invalid nonfinite numbers fail with stderr, exit 1. "
            "Print decimal SI bytes with a space and one newline. Determine unit B kB MB GB TB PB EB ZB YB by magnitude before rounding, "
            "scale by powers of 1000 and round to THREE significant digits removing trailing fractional zeros. "
            "Values below one stay unrounded. 1337 gives 1.34 kB, 999999 gives 1000 kB. "
            "Include unittest tests and install/use documentation. No external tools at runtime."
        ),
    }
    scope = {
        "schema": "scope/v1",
        "selected": ["format"],
        "operations": [{"schema": "operation/v3", "id": "format", "cases": groups()}],
        "client": "codex",
        "share_context": True,
        "max_starts": 1,
        "attempts": 1,
        "minutes": 60,
        "tasks": [task],
        "exclusions": {
            "tty": "Terminal and runtime-specific error rendering require manual review."
        },
    }
    return profile, scope


def write_recipe(factory, description, *, transfer=None):
    parser = argparse.ArgumentParser(description=description)
    for key in ("source", "target", "release", "out"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    path = Path(args.out).resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("Choose a new private folder outside the checkout.")
    profile, scope = factory(args.source, args.target, args.release)
    documents = {"profile": profile, "scope": scope}
    path.mkdir(mode=0o700, exist_ok=False)
    if transfer:
        from scripts.qualify_state import write_seed

        write_seed(path / "seed.db")
        documents["transfer"] = transfer()
    for name, value in documents.items():
        (path / f"{name}.json").write_text(json.dumps(value, indent=2), encoding="utf-8")


if __name__ == "__main__":
    write_recipe(exercise, __doc__)
