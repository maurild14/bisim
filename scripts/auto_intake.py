"""Opt-in, passive external inventory. No project builds, account credentials or model calls."""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bisim.auto_inventory import inventory
from bisim.repo_intake import snapshot

PINS = {
    "pallets/flask": "49943b5a94413a530761350f04e896f76e8d620e",
    "expressjs/express": "43fca52d28a422c8be48fd489cbd4f2d6152bab6",
    "BurntSushi/ripgrep": "3e85c6c148fdce38a99ceeb9d2780dc7b03b4a4f",
    "octocat/Hello-World": "7fd1a60b01f91b314f59955a4e4d4e80d8edf11d",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", required=True, action="store_true")
    parser.parse_args()
    old = (ROOT / "docs/product/repository-migration-prd.md").read_text(encoding="utf8")
    section = old.split("## External qualification matrix\n")[1].split("```json")[1].split("```")[0]
    pins = {**PINS, **{row["github"]: row["commit"] for row in json.loads(section)["repositories"]}}
    for project, commit in pins.items():
        start = time.monotonic()
        result = {"project": project, "commit": commit}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "source"
            try:
                info = snapshot(f"https://github.com/{project}/commit/{commit}", dest, fetch=True)
                assert info["revision"] == commit
                if project == "pallets/flask":
                    assert (dest / "docs/make.bat").is_file()
                report = inventory({"source": dest}, {"source": info})
                result.update(
                    {
                        k: report[k]
                        for k in ("files", "components", "omitted", "languages", "source_pin")
                    }
                )
                result.update(
                    shapes=sorted({n["shape"] for n in report["graph"]}),
                    operations=len(report["operations"]),
                )
            except ValueError as exc:
                result.update(blocked=str(exc))
        print(json.dumps(dict(result, seconds=round(time.monotonic() - start, 2))), flush=True)


if __name__ == "__main__":
    main()
