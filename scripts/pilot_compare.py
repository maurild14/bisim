"""Provider-free pilot comparison of two bookmark implementations.

Exit code 0 only for a full, approved match: every journey matched, every rule exercised, no
missing reader and every seeded fault killed for its intended rule.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bisim import pilot_journeys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, help="reference implementation directory")
    parser.add_argument("--candidate", required=True, help="candidate implementation directory")
    parser.add_argument("--evidence", required=True, help="durable evidence directory")
    parser.add_argument("--fault", default="", help="seed one candidate fault, for example J06")
    parser.add_argument("--journeys", default="", help="comma-separated journeys, default all")
    parser.add_argument("--skip-mutants", action="store_true", help="do not run the fault sweep")
    parser.add_argument("--budget", type=int, default=8, help="reproducer minimization attempts")
    args = parser.parse_args(argv)
    journeys = [item.strip() for item in args.journeys.split(",") if item.strip()]
    try:
        report = pilot_journeys.run_pilot(
            args.reference,
            args.candidate,
            args.evidence,
            fault=args.fault,
            journeys=journeys or None,
            mutants=not args.skip_mutants,
            budget=args.budget,
        )
    except (pilot_journeys.RunError, pilot_journeys.BrowserError, OSError, ValueError) as error:
        report = {"released": False, "error": pilot_journeys.sanitize(error)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("released") else 1


if __name__ == "__main__":
    sys.exit(main())
