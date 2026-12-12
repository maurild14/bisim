# Checkout measurements

The [pilot thresholds](acceptance.md#pilot-thresholds) apply to the bundled synthetic store. This run compares the Pages Router reference `4968138` with the corrected App Router checkout `9944233`. The [measurement plan](../../scripts/measure.py) fixes both full commit IDs, the two tiers, the navigation paths and the severity of each seeded fault.

## Reproduce

Use a trusted full clone with Python 3.10+ and a local Linux Docker engine. Run from the repository root.

```sh
docker build -t bisim-checkout:1 runtime
python -m scripts.measure
```

The final JSON line gives counts, missed seed names, preparation time, per-batch durations, the 95th percentile, median time to a confirmed difference, and median evidence size. `targets` scores detection, stability and duration separately. `--smoke` runs the twenty seeds and just one timing batch, leaving `targets` null. These numbers cannot authorize a release or satisfy a pull request check.

## Experiment

The harness starts a separate isolated Next.js service, browser and synthetic data volume for each revision. It reuses those services for this experiment only. Each observation creates a fresh Chromium context and starts with an empty SQLite store. The observer mounts that store read-only. The checkout must complete twice on the reference before the candidate can run. The ordinary CLI also replaces the services, browser processes and volumes between observations.

### Detection

[SQLite triggers](../../scripts/measure.cjs) inject each of the following ten mutations into the candidate's actual order transaction, once per customer tier. The screen still shows the normal confirmation. The test counts a detection only if the comparator identifies the correct field at **Save**. Missing and inconclusive results count as misses.

| Fault applied to the saved order | Field | Severity | Cases |
| --- | --- | --- | ---: |
| Add one cent, subtract one cent, swap tiers, or store zero | Amount | Critical | 8 |
| Delete, duplicate, or triplicate the row | Count | Critical | 6 |
| Substitute EUR, substitute another item, or double quantity | Currency, SKU, quantity | High | 6 |

These are controlled storage faults in the corrected store. [Historical revisions](../quickstart.md#a3-and-a4-results) separately exercise the original lost discount, duplicate order, display-only patch and genuine fix.

### Stability and duration

Each timed batch contains five paths in both wholesale and retail. The table describes actions before the normal selection, review, back, review and purchase sequence.

| Path | Initial actions |
| --- | --- |
| Direct | None |
| Switch | Choose the other tier |
| Reselect | Choose the intended tier and then the other tier |
| Revisit | Review the intended tier and go back |
| Correct | Review the other tier and go back |

Run all ten paths sequentially for 30 batches. The first ten batches supply the 100 prespecified stability controls. All 300 cases contribute to the timing and evidence-size samples. Measure elapsed wall time with a monotonic clock, including reset, navigation, reference checks, candidate execution and comparison. Use the 29th ordered batch for the nearest-rank 95th percentile. Preparation includes service startup, initial compilation and a separate warm-up comparison. The time to a confirmed difference includes both reference observations. Evidence size counts compact JSON bytes per control case without registry metadata.

These measurements cover two business rules exercised through ten checkout paths. They do not establish performance for other stores, cold service startup, or arbitrary migration projects.
