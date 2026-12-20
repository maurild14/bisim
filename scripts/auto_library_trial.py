"""Opt-in Docker regression trial on two reviewed public source pins.

Run via python -m scripts.auto_library_trial DIRECTORY --desktop --confirm.
Uses no provider. Saved evidence contains only counts, digests and fixed labels.
"""

import argparse
import hashlib
import io
import json
import secrets
import tempfile
import zipfile
from pathlib import Path

from bisim.auto_library import Library
from bisim.auto_library_package import WHEEL, prepare
from bisim.repo_intake import snapshot, tree_digest
from bisim.repo_probes import _arguments
from bisim.repo_store import digest, require
from scripts.auto_library_benchmark import PINS, freeze

PINS_DIGEST = {
    "url": "fd7982d72435d97de4b86e116e634ce6de45cf21963e5efa54bca289895ae68f",
    "newline": "afb02a6acbe9821d8beb53ba9ad22c106d0b5bab90f029d7f9d9d06fcdde41e6",
}

# Handwritten controls for finite cases. This intentionally does not claim full
# equivalence of urllib.parse and ECMAScript URL or autonomous authorship.
URL = r"""
import re
from urllib.parse import urlsplit

def invoke(value, options=None):
    if not isinstance(value, str):
        raise TypeError()
    value = value.strip()
    if " " in value:
        return False
    for text in [value] + (["https://"+value] if (options or {}).get("lenient") else []):
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", text):
            continue
        scheme, body = text.split(":",1)
        if scheme.lower() not in ("http","https","ftp","ws","wss"):
            return True
        try:
            parsed = urlsplit(scheme + "://" + body.lstrip("/"))
            if parsed.hostname and parsed.port != -1:
                return True
        except ValueError:
            pass
    return False
"""
NEWLINE = r"""
def invoke(value, options=None):
    if not isinstance(value,(bytes,str)):
        raise RuntimeError()
    lf = b"\n" if isinstance(value,bytes) else "\n"
    cr = b"\r" if isinstance(value,bytes) else "\r"
    if not value.endswith(lf):
        return value
    return value[:-2] if value.endswith(cr+lf) else value[:-1]
"""
FAULTS = {
    "url": {
        "literal_space": URL.replace('if " " in value:', 'if " " in value.partition("://")[0]:'),
        "omit_option": URL.replace('(options or {}).get("lenient")', "False"),
        "swallow_number": URL.replace(
            "raise TypeError()", "return False if type(value) is int else fail()"
        )
        + "\ndef fail(): raise TypeError()\n",
    },
    "newline": {
        "identity": NEWLINE.replace("    if not value.endswith(lf):", "    if True:"),
        "strip_many": NEWLINE.replace(
            "    if not value.endswith(lf):",
            "    return value.rstrip(cr+lf)\n    if not value.endswith(lf):",
        ),
        "rstrip": NEWLINE.replace(
            "    if not value.endswith(lf):",
            "    return value.rstrip()\n    if not value.endswith(lf):",
        ),
    },
}


def candidate(root, body):
    (root / "rewrite").mkdir(exist_ok=True)
    (root / "tests").mkdir(exist_ok=True)
    (root / "rewrite/__init__.py").write_text(body, encoding="utf-8")
    (root / "tests/test_usage.py").write_text(
        'import unittest\nfrom rewrite import invoke\nclass Test(unittest.TestCase):\n    def test_call(self): self.assertIsNotNone(invoke("a"))\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "Use from rewrite import invoke and call invoke(value, options). Limited to the tested sample.",
        encoding="utf-8",
    )


def typescript(source, desktop):
    library = Library(source, "typescript", desktop=desktop)
    ledger = library.capture(secrets.token_hex(16))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "README.md").write_text(
            "Use the default import of rewrite with text or byte arrays.", encoding="utf8"
        )
        (root / "index.test.mjs").write_text(
            r'import f from "./index.ts"; if (f("hi\n") !== "hi") throw Error()', encoding="utf8"
        )
        impl = r"""
export default function strip(x:string|Uint8Array) {
  if (typeof x === "string") return x.replace(/\r?\n$/, "");
  if (!(x instanceof Uint8Array)) throw Error();
  if (x.at(-1)!==10) return x;
  return x.slice(0,x.at(-2)===13?-2:-1);
}
"""
        (root / "index.ts").write_text(impl.replace("!==10", "!==11"), encoding="utf8")
        bad = library.compare(ledger, root)
        require(
            any(f["classification"] == "binary" for f in bad["findings"]), "binary_fault_missed"
        )
        (root / "index.ts").write_text(impl, encoding="utf8")
        good = library.compare(ledger, root)
        require(good["passed"], "typescript_positive_failed")
        _, receipt = library.deliver(ledger, root)
        return {
            "differences": bad["counts"]["differences"],
            "counts": good["counts"],
            "fresh": receipt["fresh"],
            "artifact": receipt["artifact_digest"],
        }


def trial(root, desktop):
    manifest = root / "manifest.json"
    if not manifest.exists():
        freeze(root)
    raw = manifest.read_bytes()
    report = {"manifest": hashlib.sha256(raw).hexdigest()}
    for name, pin in PINS.items():
        source = root / name
        if not source.exists():
            snapshot(pin, source, fetch=True)
        require(tree_digest(source) == PINS_DIGEST[name], "input_changed")
        library = Library(source, "python", desktop=desktop)
        ledger = library.capture(secrets.token_hex(16))
        row = report[name] = {
            "source": ledger["source_digest"],
            "runner": ledger["runner_digest"],
            "counts": ledger["counts"],
            "faults": {},
            "sensitivity": ledger["mutation_mismatches"],
        }
        print(json.dumps(row), flush=True)
        # Freeze an independent holdout against fresh source generations.
        hidden = library._reference(
            [{"args": args, "origin": "sealed"} for args in json.loads(raw)[name]]
        )
        smoke = library._reference(
            [
                {"args": [value], "origin": "upstream"}
                for batch in _arguments("", True)
                for value in batch
            ]
        )
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            for label, body in FAULTS[name].items():
                candidate(project, body)
                package = prepare(
                    {"rewrite/__init__.py": (project / "rewrite/__init__.py").read_bytes()},
                    "python",
                    library.notices,
                )
                original = library._evaluate(smoke, package, "candidate")
                result = library.compare(ledger, project)
                detected = [f["classification"] for f in result["findings"]]
                row["faults"][label] = {
                    "differences": result["counts"].get("differences"),
                    "classes": detected,
                    "old_smoke_differences": original["counts"]["differences"],
                }
                print(label, row["faults"][label], flush=True)
                expected = {"omit_option": "option", "swallow_number": "exception"}.get(
                    label, "return"
                )
                require(not result["passed"] and expected in detected, "fault_survived")
            candidate(project, URL if name == "url" else NEWLINE)
            result = library.compare(ledger, project)
            print("positive", result["counts"], result["gaps"], flush=True)
            require(result["passed"], "positive_failed")
            data, test = library.deliver(ledger, project)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                package = {WHEEL: archive.read(WHEEL)}
                require(any(n.startswith("notices/") for n in archive.namelist()), "missing_notice")
            control = library._evaluate(hidden, package, "delivery")
            row.update(
                artifact=test["artifact_digest"],
                fresh=test["fresh"],
                holdout=control["counts"],
                readings=control["reading_digest"],
            )
            print(name, json.dumps(row), flush=True)
            require(
                not control["findings"] and not control["counts"]["unstable"],
                "external_holdout_failed",
            )
        if name == "newline":
            report["typescript"] = typescript(source, desktop)
            print("typescript", report["typescript"], flush=True)
        (root / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--confirm", required=True, action="store_true")
    parser.add_argument("--desktop", action="store_true")
    args = parser.parse_args()
    args.directory.mkdir(mode=0o700, exist_ok=True)
    print(digest(trial(args.directory, args.desktop)))
