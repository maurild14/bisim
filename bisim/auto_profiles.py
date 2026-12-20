"""Versioned profile registry: detection, capabilities, startup, scaffolding and delivery.

Profiles are data plus a few small functions. Unknown profiles fail closed. The typed
library profile keeps its existing behavior; the web application profile moves an
Express, HTML and SQLite application to Flask, Jinja and SQLite.
"""

from __future__ import annotations

import json
import py_compile
import subprocess
import sys
import tempfile
from pathlib import Path

from .repo_store import require
from .workload_env import clean_env

VERSION = "profiles/v1"

# Initial five-batch pilot cap (PRD Phase 2): one analysis, one scaffold, five authors,
# five reviewers, one integration review, two repairs and two repair reviews.
WEB_BUDGET = {
    "analyst": 1,
    "scaffold": 1,
    "author": 5,
    "reviewer": 5,
    "integrator": 1,
    "repair": 2,
    "repair_review": 2,
}

PROFILES = {
    "typed-library": {
        "version": "1",
        "source": {"language": "javascript", "shape": "library"},
        "target": {"language": "any"},
        "capabilities": ["inspect", "compare", "migrate"],
        "limit": 7,
        "seconds": 1800,
        "readers": ["calls"],
        "delivery": "library-package/v1",
    },
    "web-app": {
        "version": "1",
        "source": {
            "language": "javascript",
            "shape": "http",
            "frameworks": ["express"],
            "stores": ["sqlite"],
        },
        "target": {"language": "python", "framework": "flask", "templates": "jinja"},
        "store": "sqlite",
        "capabilities": ["inspect", "compare", "migrate"],
        "limit": sum(WEB_BUDGET.values()),
        "budget": WEB_BUDGET,
        "batches": 5,
        "seconds": 4 * 3600,
        "startup": ["{python}", "app.py", "--port", "{port}", "--db", "{db}", "--seed", "{seed}"],
        "readers": ["committed-sqlite", "generic-projection"],
        "transfer": "import_data.py",
        "delivery": "app-bundle/v1",
        "scope": {
            "kinds": ["markup", "style", "asset", "service", "schema", "docs"],
            "paths": [
                "app.py",
                "templates/**",
                "static/**",
                "tests/**",
                "schema.sql",
                "requirements.txt",
                "*.py",
                "*.md",
                "docs/**",
            ],
        },
    },
}


def get(name):
    require(name in PROFILES, "unsupported_profile")
    return dict(PROFILES[name], name=name, registry=VERSION)


def detect(node):
    """Return the profile for a selected inventory node, or fail closed."""
    if node["shape"] == "library" and node["language"] == "javascript":
        return "typed-library"
    web = PROFILES["web-app"]["source"]
    if (
        node["shape"] == web["shape"]
        and node["language"] == web["language"]
        and set(web["frameworks"]) <= set(node.get("frameworks", ()))
        and set(node.get("stores", ())) <= set(web["stores"])
    ):
        return "web-app"
    require(False, "unsupported_profile")


def public():
    """Registry summary for capabilities: no functions, no paths."""
    keys = ("version", "source", "target", "capabilities", "limit", "seconds", "delivery")
    return {
        "schema": VERSION,
        "profiles": {name: {k: p[k] for k in keys if k in p} for name, p in PROFILES.items()},
    }


APP = '''"""Flask destination scaffold. Routes, templates and schema are added by later batches."""

import argparse
import sqlite3

from flask import Flask, g, jsonify

app = Flask(__name__)


def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DB"])
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close(_):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.get("/api/me")
def me():
    return jsonify(error="unauthorized"), 401


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--seed", required=True)
    args = parser.parse_args()
    app.config.update(DB=args.db, SEED=args.seed)
    sqlite3.connect(args.db).close()
    app.run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
'''

STARTUP_TEST = """import unittest

from app import app


class Startup(unittest.TestCase):
    def test_unauthenticated(self):
        app.config.update(DB=":memory:")
        self.assertEqual(app.test_client().get("/api/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
"""


BLANK_ROUTE = """@app.get("/api/me")
def me():
    return jsonify(error="unauthorized"), 401


"""
BLANK_TEST = """import unittest

from app import app


class Startup(unittest.TestCase):
    def test_unknown_page(self):
        app.config.update(DB=":memory:")
        self.assertEqual(app.test_client().get("/__missing__").status_code, 404)


if __name__ == "__main__":
    unittest.main()
"""


def scaffold(dest: Path, name="destination", journeys=(), schema=None):
    """Write a buildable empty destination. Never overwrite existing files.

    The controller owns bisim-pilot.json: it declares the agreed obligations, and the
    author scope excludes it, so a candidate cannot narrow what is checked. `schema` is the
    original's table definitions for an application without a dedicated pilot."""
    files = {
        "app.py": APP,
        "requirements.txt": "flask==3.1.3\n",
        "templates/layout.html": (
            '<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8">'
            "<title>{% block title %}{% endblock %}</title></head>\n"
            "<body>{% block body %}{% endblock %}</body>\n</html>\n"
        ),
        "static/app.css": "body { font-family: system-ui, sans-serif; }\n",
        "tests/__init__.py": "",
        "tests/test_startup.py": STARTUP_TEST,
        "bisim-pilot.json": json.dumps(
            {"name": name, "kind": "python", "entry": "app.py", "journeys": list(journeys)},
            indent=2,
        )
        + "\n",
    }
    if schema is not None:
        files["app.py"] = APP.replace(BLANK_ROUTE, "").replace("g, jsonify", "g")
        files["tests/test_startup.py"] = BLANK_TEST
        files["schema.sql"] = schema
    written = []
    for rel, body in files.items():
        path = dest / rel
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf8", newline="\n")
        written.append(rel)
    return written


def build_check(project: Path, timeout=60):
    """Track compilation and startup tests separately. Runs only the destination's own tests."""
    report = {"compiled": True, "errors": [], "tests": None}
    for path in sorted(project.rglob("*.py")):
        try:
            with tempfile.TemporaryDirectory() as folder:
                py_compile.compile(str(path), cfile=str(Path(folder) / "x.pyc"), doraise=True)
        except py_compile.PyCompileError:
            report["compiled"] = False
            report["errors"].append(path.relative_to(project).as_posix())
    if report["compiled"] and (project / "tests").is_dir():
        try:
            done = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "tests",
                    "-t",
                    ".",
                ],
                check=False,
                cwd=project,
                env=clean_env(),
                capture_output=True,
                timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
            report["tests"] = done.returncode == 0
        except subprocess.TimeoutExpired:
            report["tests"] = False
    report["passed"] = report["compiled"] and report["tests"] is not False
    return report
