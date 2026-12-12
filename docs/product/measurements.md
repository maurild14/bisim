# Checkout measurements

The [pilot thresholds](acceptance.md#pilot-thresholds) apply to the bundled synthetic store. This run compares the Pages Router reference `4968138` with the corrected App Router checkout `9944233`. The [measurement plan](../../scripts/measure.py) fixes both full commit IDs, the two tiers, the navigation paths and the severity of each seeded fault.

## Observed results

One complete local run passed all three [numerical targets](acceptance.md#pilot-thresholds). This result covers the bundled checkout only. Human clarity testing and any required GitHub check need separate evidence.

| Measure | Recorded result | Target |
| --- | --- | --- |
| Detection | 14 of 14 critical faults and 20 of 20 total faults | All critical and at least 90% overall |
| Stability | 0 false regressions and 0 inconclusive in the first 100 controls | At most 1 false regression and 2 inconclusive |
| Duration | 81.844 s at the 95th percentile of 30 ten-path batches | At most 300 s |

All 300 timed controls passed. A warm-up comparison, twenty fault comparisons and the timed controls produced 963 browser observations. Preparation took 21.718 s. Median time to the first confirmed difference was 5.188 s across 20 seeded comparisons. Median evidence size was 2,220 bytes across 300 controls. Median batch duration was 35.836 s. Other local Docker tests overlapped part of the run. All timings, including the two slowest batches, are retained.

| Batch numbers | Duration in seconds, in execution order |
| --- | --- |
| 1–10 | 96.203, 81.844, 46.672, 36.297, 35.078, 36.843, 35.516, 56.750, 44.172, 41.547 |
| 11–20 | 34.875, 34.172, 36.156, 33.797, 35.203, 46.781, 59.563, 34.250, 34.547, 34.046 |
| 21–30 | 34.250, 39.266, 34.719, 33.297, 32.953, 33.219, 44.281, 47.078, 34.453, 37.484 |

The run used the [frozen seed plan](https://github.com/maurild14/bisim/commit/92c3a5b469634052615cecd867a428bfd2e1a550) with the [startup fix](https://github.com/maurild14/bisim/commit/143bf395edd46b67c9b29c67f7ee76e0c96a13ad). The initial startup attempt stopped before any sample. The measured run completed without discarding or retrying observations. [Threshold scoring](../../scripts/measure.py) was applied to its output.

The host used Windows, Python 3.12.10 and Linux x86-64 containers. Docker had 20 logical CPUs and about 8 GiB of memory available. Each container could use two CPUs. Memory limits were 2 GiB per Next.js service and 1 GiB per observer. The [runtime](../../runtime/package.json) used Node 24.24.0, Next.js 16.5.1, Playwright Core 1.66.0 and Chromium 158.0.8127.107. Rebuilding the image may resolve a different Chromium release.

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
