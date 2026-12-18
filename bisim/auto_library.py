"""Controller for the finite, dependency-free default-export library profile."""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import zipfile
from pathlib import Path

from . import auto_library_package as packaging
from . import auto_library_probes as cases
from .auto_library_worker import Worker
from .rehearsal import canonical
from .repo_intake import _hash_files, _scan, _Tree
from .repo_store import Denied, digest, load, require


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(root):
    tree = _Tree(None)
    try:
        _scan(root, tree)
        require(len(tree.rows) <= 512 and tree.total <= 512 * 1024, "select_smaller_component")
        data = {}
        for name, row in tree.rows.items():
            raw = (root / name).read_bytes()
            require(_sha(raw) == row["sha256"], "input_changed")
            data[name] = raw
    except (ValueError, OSError) as exc:
        if isinstance(exc, Denied):
            raise
        raise Denied("unsafe_tree") from None
    return data, _hash_files(tree.files())


def _module(files):
    try:
        meta = load(files.get("package.json", b"{}"))
        require(
            not any(
                meta.get(k) for k in ("dependencies", "peerDependencies", "optionalDependencies")
            ),
            "runtime_dependencies_unavailable",
        )
        entry = meta.get("exports", meta.get("main", "index.js"))
        if type(entry) is dict:
            entry = entry.get(".", entry)
        if type(entry) is dict:
            entry = entry.get("import", entry.get("default"))
        entry = entry.removeprefix("./")
        require(entry.endswith((".js", ".mjs", ".cjs")) and entry in files, "unsupported_library")
        return entry
    except (TypeError, ValueError, AttributeError) as exc:
        if isinstance(exc, Denied):
            raise
        raise Denied("unsupported_library") from None


def _visible(reading, args):
    # Candidate results can encode arbitrary data. Only disclose the fixed
    # vocabulary, exact input echoes and slices of controller-generated examples.
    if "error" in reading:
        return reading
    value = reading["value"]
    if value is None or type(value) is bool:
        return reading
    if type(value) is str and type(args[0]) is str and value in args[0]:
        return reading
    if (
        type(value) is dict
        and type(args[0]) is dict
        and set(value) == {"$bytes"}
        and type(value["$bytes"]) is str
        and value["$bytes"] in args[0].get("$bytes", "")
    ):
        return reading
    return {"category": type(value).__name__}


def _finding(row, actual):
    args = row["args"]
    public = row["origin"] == "development"
    classification = "return"
    if len(args) > 1:
        classification = "option"
    elif type(args[0]) is dict and "$bytes" in args[0]:
        classification = "binary"
    elif "error" in row["expected"] or "error" in actual:
        classification = "exception"
    return {
        "operation": "default export",
        "classification": classification if public else "sealed",
        "args": args if public else None,
        "expected": _visible(row["expected"], args) if public else None,
        "observed": _visible(actual, args) if public else None,
        "action": "Reproduce the public API call and preserve all previous checks."
        if public
        else "Recheck the input family independently. Witness withheld.",
        "evidence": digest([row, actual]),
    }


class Library:
    def __init__(
        self, source, language, *, desktop=False, cancel=lambda: False, observed=lambda record: None
    ):
        require(language in packaging.INSTRUCTIONS, "unsupported_library_target")
        self.language = language
        self.files, self.source_digest = _read(Path(source))
        self.entry = _module(self.files)
        self.info, self.literals = cases.mine(self.files, self.entry)
        self.notices = {
            "notices/" + name: raw
            for name, raw in self.files.items()
            if re.fullmatch(
                r"(?:license|licence|copying|notice|copyright)(?:[.-][a-z0-9.-]+)?",
                name,
                re.IGNORECASE,
            )
            and raw.strip()
        }
        self.options = (desktop, cancel, observed)
        self._worker = None

    @property
    def worker(self):
        if not self._worker:
            self._worker = Worker(*self.options)
        return self._worker

    @property
    def runner_digest(self):
        return digest(
            [
                self.worker.identity,
                self.language,
                *[
                    _sha(Path(module).read_bytes())
                    for module in [__file__, cases.__file__, packaging.__file__]
                ],
            ]
        )

    def discover(self):
        return dict(self.info, target=self.language, notices=len(self.notices))

    def _reference(self, rows):
        request = {
            "files": {
                name: packaging.b64(raw)
                for name, raw in self.files.items()
                if name.endswith((".js", ".cjs", ".mjs", ".json"))
            },
            "entry": self.entry,
            "cases": [row["args"] for row in rows],
        }
        a, b = [self.worker.run("source", "javascript", request) for _ in range(2)]
        require(canonical(a) == canonical(b), "unstable_reference")
        return [dict(r, expected=y, repeat=digest([y, y])) for r, y in zip(rows, a, strict=True)]

    def _freeze(self, rows, commitment):
        body = {
            "schema": "library/v1",
            "source_digest": self.source_digest,
            "runner_digest": self.runner_digest,
            "rows": rows,
            "counts": cases.describe(rows),
            "seed_commitment": commitment,
            "mutation_mismatches": cases.strength(rows),
        }
        return dict(body, contract_digest=digest(body))

    def _check(self, ledger):
        require(
            ledger.get("source_digest") == self.source_digest
            and ledger.get("runner_digest") == self.runner_digest
            and ledger.get("contract_digest")
            == digest({k: v for k, v in ledger.items() if k != "contract_digest"}),
            "recapture_required",
        )

    def capture(self, seed, proposals=None):
        rows = cases.probes(self.info, self.literals, seed)
        existing = {digest(x["args"]) for x in rows}
        for row in cases.proposed([] if proposals is None else proposals):
            key = digest(row["args"])
            if key not in existing:
                rows.append(row)
                existing.add(key)
        return self._freeze(self._reference(rows), digest(seed))

    def extend(self, ledger, proposals):
        self._check(ledger)
        rows = ledger["rows"]
        existing = {digest(x["args"]) for x in rows}
        additions = {digest(x["args"]): x for x in cases.proposed(proposals)}
        extra = [r for key, r in additions.items() if key not in existing]
        if not extra:
            return ledger
        require(len(rows) + len(extra) <= 768, "case_limit")
        return self._freeze(rows + self._reference(extra), ledger["seed_commitment"])

    def contract(self, ledger):
        self._check(ledger)
        api = (
            "Python 3.12. Create rewrite/__init__.py with invoke(value, options=None). "
            "Map Uint8Array to bytes, Error to RuntimeError and RangeError to ValueError. "
            "Use only the standard library and pure Python files inside rewrite/. Add unittest tests under tests/."
            if self.language == "python"
            else "Node 24. Create index.ts with an erasable TypeScript default export, no imports or dependencies. Add Node tests."
        )
        return {
            **self.discover(),
            "instructions": api
            + " Include README.md with usage, limitations and tests. The controller builds the package and includes upstream notices.",
            "examples": [
                {"args": r["args"], "expected": _visible(r["expected"], r["args"])}
                for r in ledger["rows"]
                if r["origin"] == "development"
            ],
        }

    def _evaluate(self, rows, package, side):
        request = dict(packaging.payload(package, self.language), cases=[r["args"] for r in rows])
        a, b = [self.worker.run(side, self.language, request) for _ in range(2)]
        unstable = sum(canonical(y) != canonical(z) for y, z in zip(a, b, strict=True))
        mismatches = [
            (r, y)
            for r, y, z in zip(rows, a, b, strict=True)
            if canonical(y) == canonical(z) and canonical(r["expected"]) != canonical(y)
        ]
        # Shortest reproduced control per class. Never promote a private value.
        findings = {}
        for row, y in sorted(mismatches, key=lambda m: len(canonical(m[0]["args"]))):
            finding = _finding(row, y)
            findings.setdefault(finding["classification"], finding)
        return {
            "counts": dict(cases.describe(rows), differences=len(mismatches), unstable=unstable),
            "findings": list(findings.values()),
            "reading_digest": digest(a),
            "readings": [digest(item) for item in a],
        }

    def compare(self, ledger, project):
        self._check(ledger)
        files, pin = _read(Path(project))
        gaps = []
        if not self.notices:
            gaps.append("missing_notice")
        for fault, count in ledger["mutation_mismatches"].items():
            if not count:
                gaps.append("surviving_" + fault)
        result = {"findings": [], "counts": ledger["counts"]}
        try:
            package = packaging.prepare(files, self.language, self.notices)
            result = self._evaluate(ledger["rows"], package, "candidate")
            if result["counts"]["unstable"]:
                gaps.append("unstable_candidate")
            packaging.deliverable(package, files, self.notices, self.language, {})
            self._tests(package, files)
            result["candidate_tests"] = "passed"
        except Denied as exc:
            if str(exc) not in {
                "missing_notice",
                "missing_candidate_tests",
                "missing_documentation",
                "unexpected_dependency",
                "missing_public_import",
                "candidate_failed",
                "tests_failed",
                "source_independence",
                "review_lookup_table",
                "invalid_package_path",
            }:
                raise
            if str(exc) not in gaps:
                gaps.append(str(exc))
        return dict(
            result, candidate_digest=pin, gaps=gaps, passed=not gaps and not result["findings"]
        )

    def _tests(self, package, files):
        # No shared process, expected outputs or held-out arguments in author tests.
        found = packaging.discover_tests(files, self.language)
        suite = {name: packaging.b64(files[name]) for name in found["write"]}
        request = dict(
            packaging.payload(package, self.language), tests=suite, run=found["run"], cases=[[]]
        )
        self.worker.run("tests", self.language, request)

    def challenge(self, ledger):
        """Seal fresh controls and their reference before any candidate or install runs."""
        self._check(ledger)
        seed = secrets.token_hex(16)
        existing = {digest(row["args"]) for row in ledger["rows"]}
        fresh = [
            row
            for row in cases.probes(self.info, [], seed, fresh=True)
            if digest(row["args"]) not in existing
        ]
        require(fresh, "missing_fresh_control")
        body = {
            "schema": "challenge/v1",
            "seed": seed,
            "generator": _sha(Path(cases.__file__).read_bytes()),
            "runner_digest": self.runner_digest,
            "contract": ledger["contract_digest"],
            "rows": self._reference(fresh),
        }
        return dict(body, digest=digest(body))

    def deliver(self, ledger, project, challenges):
        self._check(ledger)
        # Replay every sealed challenge first, in its original order. A restart
        # never resamples: new challenges are only appended by the controller.
        require(challenges, "missing_fresh_control")
        for item in challenges:
            require(
                item["digest"] == digest({k: v for k, v in item.items() if k != "digest"})
                and item["contract"] == ledger["contract_digest"]
                and item["runner_digest"] == self.runner_digest,
                "challenge_changed",
            )
        require(all(ledger["mutation_mismatches"].values()), "insufficient_sensitivity")
        files, pin = _read(Path(project))
        package = packaging.prepare(files, self.language, self.notices)
        evidence = {k: v for k, v in ledger.items() if k != "rows"}
        data = packaging.deliverable(
            package, files, self.notices, self.language, dict(evidence, candidate_digest=pin)
        )
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            installed = {name: archive.read(name) for name in package}
        require(installed == package, "artifact_changed")
        self._tests(installed, files)
        fresh = [row for item in challenges for row in item["rows"]]
        test = self._evaluate(fresh + ledger["rows"], installed, "delivery")
        test.pop("readings")
        self.last_delivery = test
        require(not test["findings"] and not test["counts"]["unstable"], "delivery_failed")
        return data, dict(
            test,
            candidate_digest=pin,
            artifact_digest=_sha(data),
            fresh=len(fresh),
            install=packaging.instructions(files, self.language),
            candidate_tests="passed",
            gaps=[],
            passed=True,
        )
