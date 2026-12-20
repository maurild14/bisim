# Bisim data comparison kit

This MIT-licensed source kit contains the database comparison engine, the synthetic library rehearsal, SQLite controls and the scale benchmark. It runs independently of the project history, viewer, model clients and checkout verifier.

## Reproduce a borrower swap

Extract the ZIP into a fresh directory. From its root, use Python 3.10+ with SQLite 3.37+.

```sh
python -c "from bisim.data_demo import demo; print(demo('control')['verdict'])"
python -c "from bisim.data_demo import demo; print(demo('swap')['checks'][0]['counts'])"
python -m unittest discover -s tests
python -m scripts.data_benchmark
```

The control should pass. The swap affects two borrower relationships despite identical counts. The benchmark creates two temporary SQLite files, compares one million synthetic records, and exits successfully only if all seeded discrepancies and the unchanged controls are accounted for.

## Compare two offline fixtures

Use only synthetic, independently prepared, frozen SQLite databases. Review the file names, tables, projection order, type rules and business identity in `examples/data-plan.json`. The plan expects a JSON event list on one side and separate event rows on the other. The broker reads ordinary tables through read-only transactions. Keep writers stopped and use private scratch storage. Treat the private review receipt and all raw inputs as local.

```python
import json
from pathlib import Path
from bisim.data_evidence import reconcile, review

plan = json.loads(Path("examples/data-plan.json").read_text(encoding="utf8"))
locations = [("original.db", "copy.db")]
receipt = review(plan, locations)
# Have the data owner approve the exact mapping and frozen snapshots.
result = reconcile(plan, locations, receipt)
print(result["verdict"], result["checks"][0]["counts"])
```

A regression can coexist with an evidence gap. Check `complete` separately. A pass covers only declared fields at these snapshots. Application behavior, production migration and authorization remain outside this kit. The Python API assumes trusted callers. This archive excludes the main application's approval CLI and optional driver installation. Use the SQLite profile here.
