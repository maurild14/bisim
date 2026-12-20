"""Reproducible, offline, dependency-free library distribution."""

from __future__ import annotations

import ast
import base64
import hashlib
import io
import re
import zipfile

from .rehearsal import canonical
from .repo_store import Denied, require

WHEEL = "rewrite-0.1.0-py3-none-any.whl"
INSTRUCTIONS = {
    "python": f"python -m pip install --no-index --no-deps {WHEEL}",
    "typescript": "npm install --offline --ignore-scripts --install-links ./package",
}
NPM = {"name": "rewrite", "version": "0.1.0", "type": "module", "exports": "./index.js"}


def b64(data):
    return base64.b64encode(data).decode("ascii")


def archive(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, raw in sorted(files.items()):
            out.writestr(zipfile.ZipInfo(name), raw)
    return data.getvalue()


def _wheel(package, notices):
    root = "rewrite-0.1.0.dist-info/"
    files = {
        **package,
        root
        + "WHEEL": b"Wheel-Version: 1.0\nGenerator: bisim\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        root
        + "METADATA": b"Metadata-Version: 2.1\nName: rewrite\nVersion: 0.1.0\nRequires-Python: >=3.12\n\n",
        **{root + name: data for name, data in notices.items()},
    }
    lines = []
    for path, raw in sorted(files.items()):
        fingerprint = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
        lines.append(f"{path},sha256={fingerprint},{len(raw)}\n")
    files[root + "RECORD"] = ("".join(lines) + root + "RECORD,,\n").encode()
    return archive(files)


def _python(raw):
    try:
        code = ast.parse(raw.decode("utf-8"))
    except (ValueError, SyntaxError, RecursionError):
        raise Denied("candidate_failed") from None
    allowed = {
        "__future__",
        "re",
        "ipaddress",
        "urllib",
        "math",
        "string",
        "typing",
        "decimal",
        "unicodedata",
        "collections",
        "dataclasses",
        "functools",
        "json",
        "rewrite",
        "base64",
        "enum",
        "datetime",
        "operator",
        "itertools",
        "codecs",
    }
    for node in ast.walk(code):
        if isinstance(node, ast.Import):
            require(
                all(a.name.split(".")[0] in allowed for a in node.names), "unexpected_dependency"
            )
        if isinstance(node, ast.ImportFrom) and not node.level:
            require(node.module.split(".")[0] in allowed, "unexpected_dependency")
        if isinstance(node, ast.Name):
            require(
                node.id
                not in {"open", "eval", "exec", "__import__", "compile", "globals", "locals"},
                "source_independence",
            )
        if isinstance(node, ast.Dict):
            require(len(node.keys) < 24, "review_lookup_table")


_PY_TEST = re.compile(r"(^|/)test[^/]*\.py$")
_NODE_TEST = re.compile(r"(^|/)(tests?/.*|test[_.].*|.*\.test)\.(?:m?js|ts)$")


def discover_tests(files, language):
    """The one published test command, derived from the candidate's actual test files."""
    if language == "python":
        found = sorted(
            n
            for n, raw in files.items()
            if _PY_TEST.search(n) and not n.startswith("rewrite/") and raw.strip()
        )
        modules = [n[:-3].replace("/", ".") for n in found]
        require(
            all(re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", m, re.ASCII) for m in modules),
            "invalid_package_path",
        )
        run = ["-m", "unittest", *modules]
        command = "python " + " ".join(run)
        write = [n for n in files if n.endswith(".py") and not n.startswith("rewrite/")]
    else:
        found = sorted(
            n
            for n, raw in files.items()
            if _NODE_TEST.search(n) and not n.endswith(".d.ts") and raw.strip()
        )
        run = ["--test", *found]
        command = "node " + " ".join(run)
        write = [n for n in files if n.endswith((".js", ".mjs", ".cjs", ".ts", ".json"))]
    require(found, "missing_candidate_tests")
    return {"run": run, "command": command, "write": write}


def instructions(files, language):
    return INSTRUCTIONS[language] + "\n" + discover_tests(files, language)["command"]


def prepare(files, language, notices):
    """No author-controlled package manager hooks or build backends."""
    require(
        all(re.fullmatch(r"[\w./-]{1,180}", p, re.ASCII) for p in files), "invalid_package_path"
    )
    if language == "python":
        require("rewrite/__init__.py" in files, "missing_public_import")
        package = {k: v for k, v in files.items() if k.startswith("rewrite/")}
        for path, raw in package.items():
            require(path.endswith(".py"), "unexpected_dependency")
            _python(raw)
        return {WHEEL: _wheel(package, notices)}
    require("index.ts" in files, "missing_public_import")
    source = files["index.ts"]
    require(
        not re.search(rb"\b(?:import|require|eval|process|Function)\b", source),
        "unexpected_dependency",
    )
    return {
        "package/index.ts": source,
        "package/index.js": b"""import {stripTypeScriptTypes} from 'node:module';
import {readFileSync} from 'node:fs';
const js = stripTypeScriptTypes(readFileSync(new URL('./index.ts',import.meta.url),'utf8'));
export default (await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'))).default;
""",
        "package/package.json": canonical(NPM),
        **{"package/" + name: raw for name, raw in notices.items()},
    }


def payload(package, language):
    if language == "python":
        return {"wheel": b64(package[WHEEL])}
    return {"install": True, "files": {name[8:]: b64(raw) for name, raw in package.items()}}


def deliverable(artifact, files, notices, language, evidence):
    require(notices, "missing_notice")
    require("README.md" in files and files["README.md"].strip(), "missing_documentation")
    require(
        any(
            re.search(r"(^|/)(tests?/|test[_.]|[\w-]+\.test\.)", name) and raw.strip()
            for name, raw in files.items()
        ),
        "missing_candidate_tests",
    )
    test = discover_tests(files, language)["command"]
    guide = (
        "Verified scope: default export, finite calls only. Upstream suite not run.\n"
        "No runtime dependencies. Use Python 3.12 or Node 24 for the corresponding package.\n"
        "The included package was built offline from the candidate. From this folder run\n"
        + INSTRUCTIONS[language]
        + "\n\nFrom the candidate directory run the author's own tests separately\n"
        + test
        + "\n"
    )
    return archive(
        {
            **artifact,
            **notices,
            **{"candidate/" + name: raw for name, raw in files.items()},
            "INSTALL.txt": guide.encode(),
            "evidence.json": canonical(evidence),
        }
    )
