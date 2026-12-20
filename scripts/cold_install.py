"""Build a signed app bundle and cold-install it in a fresh container (M09).

    python -I scripts/cold_install.py examples/bookmarks/flask OUT_DIR [--journeys J01 J03]

Prints the report summary and writes evidence to OUT_DIR/evidence/cold-install.json.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bisim import app_package


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project")
    parser.add_argument("out")
    parser.add_argument("--journeys", nargs="*")
    args = parser.parse_args(argv)
    out = Path(args.out)
    bundle, manifest = app_package.build(args.project, out, seed=app_package.DEFAULT_SEED)
    report = app_package.cold_install(bundle, manifest, out / "evidence", journeys=args.journeys)
    print(report["summary"])
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
