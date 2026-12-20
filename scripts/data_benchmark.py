"""Run the X6 million-row SQLite exercise with python -m scripts.data_benchmark."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import process_time

from bisim.data_compare import compare
from bisim.data_mapping import project, validate
from bisim.data_readers import open_reader

ENTITIES = 1_000_000
PARTITIONS = 100


def _peak_memory():
    if sys.platform != "win32":
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024

    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("faults", wintypes.DWORD),
            ("peak_working_set", ctypes.c_size_t),
            ("other", ctypes.c_size_t * 7),
        ]

    counters = Counters()
    current = ctypes.windll.kernel32.GetCurrentProcess
    current.restype = wintypes.HANDLE
    memory = ctypes.windll.psapi.GetProcessMemoryInfo
    memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not memory(current(), ctypes.byref(counters), ctypes.sizeof(counters)):
        raise RuntimeError("memory_read_failed")
    return counters.peak_working_set


def _fixture(path, entities, target):
    """Two branches share loan numbers. Each loan has two child positions."""

    def children():
        for i in reversed(range(entities)) if target else range(entities):
            if target and i == 11:
                continue
            borrower = i // 2
            if target and i in (0, 2):
                borrower = 1 - borrower
            row = (i // 2 % 2, i // 4, i % 2, borrower)
            yield row
            if target and i == 17:
                yield row
        if target:
            yield (0, entities, 0, 0)

    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TABLE children(branch INTEGER, loan INTEGER, child INTEGER, borrower INTEGER)"
        )
        db.executemany("INSERT INTO children VALUES(?,?,?,?)", children())
        db.commit()


def run(entities=ENTITIES, *, profile="sqlite", location=None):
    mapping = {
        "schema": "mapping/v1",
        "cardinality": "1:1",
        "key": ["branch", "loan", "child"],
        "source": {"table": "children", "fields": ["borrower"]},
        "target": {"table": "children", "fields": ["borrower"]},
        "types": ["integer"],
        "relationships": [0],
    }
    validate(mapping)
    stats = {}
    with TemporaryDirectory() as directory:
        source = Path(directory).resolve() / "source.db"
        target = source.with_name("target.db")
        _fixture(source, entities, False)
        if profile == "sqlite":
            _fixture(target, entities, True)
            location = target
        with open_reader("sqlite", source) as left, open_reader(profile, location) as right:
            version = right.inventory()["version"]
            start = process_time()
            result = compare(
                project(left, mapping, "source", stats),
                project(right, mapping, "target", stats),
                partitions=PARTITIONS,
                relationships=tuple(mapping["relationships"]),
            )
            cpu_ms = round((process_time() - start) * 1000)
        source_bytes = source.stat().st_size

    ledger = result["ledger"]
    expected = {
        "source_rows": entities,
        "target_rows": entities + 1,
        "source_keys": entities,
        "target_keys": entities,
        "source_duplicates": 0,
        "target_duplicates": 1,
        "missing": 1,
        "additional": 1,
        "relationships": 2,
        "fields": 0,
        "invalid_source": 0,
        "invalid_target": 0,
    }
    if (
        result["verdict"] != "regression"
        or stats["source_records"] != entities
        or stats["target_records"] != entities + 1
        or not result["complete"]
        or result["counts"] != expected
        or [part["partition"] for part in ledger] != list(range(PARTITIONS))
        or not all(part["source_read"] and part["target_read"] for part in ledger)
        or not all(
            sum(p[key] for p in ledger) == expected[key] for key in ("source_rows", "target_rows")
        )
        or not any(part["source_rows"] and part["hash_match"] for part in ledger)
    ):
        raise RuntimeError("unexpected_benchmark_result")
    return {
        "schema": "data-benchmark/v1",
        "profile": profile,
        "version": version,
        "verdict": result["verdict"],
        "counts": result["counts"],
        "matching_partitions": sum(part["hash_match"] for part in ledger),
        "metrics": {
            **result["metrics"],
            "peak_process_bytes": _peak_memory(),
            "cpu_ms": cpu_ms,
            "source_records": stats["source_records"],
            "source_file_bytes": source_bytes,
        },
    }


if __name__ == "__main__":
    try:
        print(json.dumps(run(), indent=2))
    except (RuntimeError, OSError, sqlite3.Error):
        sys.exit("The synthetic comparison did not meet the frozen benchmark criteria.")
