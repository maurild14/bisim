"""Infer launch candidates from bounded, passive evidence in an admitted snapshot."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import PurePosixPath

from . import inventory
from .repo_technologies import SUFFIXES

EXTRA_MARKERS = {
    "configure.ac": "c",
    "configure.in": "c",
    "Makefile.am": "c",
    "meson.build": "c",
    "CMakeLists.txt": "c",
    "setup.cfg": "python",
    "go.work": "go",
    "pnpm-workspace.yaml": "javascript",
    "tsconfig.json": "javascript",
    "Package.swift": "swift",
    "pubspec.yaml": "dart",
}
ENTRYPOINTS = {
    "manage.py",
    "artisan",
    "Program.cs",
    "Main.java",
    "Main.kt",
    "__main__.py",
    *(stem + ext for ext in SUFFIXES for stem in ("main", "cli", "server", "app", "index")),
}
# Only fixed vocabulary can leave the parser. Never expose private package names or versions.
FRAMEWORKS = {
    "django": "django",
    "flask": "flask",
    "fastapi": "fastapi",
    "starlette": "starlette",
    "express": "express",
    "next": "next",
    "react": "react",
    "vue": "vue",
    "@angular/core": "angular",
    "svelte": "svelte",
    "@nestjs/core": "nestjs",
    "fastify": "fastify",
    "koa": "koa",
    "nuxt": "nuxt",
    "github.com/gin-gonic/gin": "gin",
    "github.com/labstack/echo/v4": "echo",
    "github.com/gofiber/fiber/v2": "fiber",
    "github.com/go-chi/chi/v5": "chi",
    "axum": "axum",
    "actix-web": "actix-web",
    "rocket": "rocket",
    "laravel/framework": "laravel",
    "symfony/framework-bundle": "symfony",
    "slim/slim": "slim",
    "rails": "rails",
    "sinatra": "sinatra",
    "spring-boot": "spring-boot",
    "ktor-server-core": "ktor",
    "microsoft.aspnetcore.app": "aspnet",
    "vapor": "vapor",
    "flutter": "flutter",
    "shelf": "shelf",
    "crow": "crow",
    "drogon": "drogon",
    "qt": "qt",
    "libmicrohttpd": "libmicrohttpd",
}
FRONTEND = {"vue", "react", "angular", "svelte", "flutter", "qt"}
WEB = set(FRAMEWORKS.values()) - FRONTEND
# Hints are intentionally approximate. A successful capture is still required.
SIGNALS = {
    "flask": r"\bfrom flask import|\bFlask\(",
    "fastapi": r"\bfrom fastapi import|\bFastAPI\(",
    "django": r"\bdjango\.core\b",
    "aspnet": r"Microsoft\.NET\.Sdk\.Web|WebApplication\.CreateBuilder",
    "spring-boot": r"spring-boot|@SpringBootApplication",
    "ktor": r"io\.ktor\.server",
    "vapor": r"import Vapor\b|github\.com/vapor/vapor",
    "flutter": r"package:flutter/|^\s*flutter:",
    "shelf": r"package:shelf/|^\s*shelf:",
    "crow": r"crow\.h|crow::",
    "drogon": r"drogon/|drogon::",
    "qt": r"\bQApplication\b|find_package\(Qt",
    "libmicrohttpd": r"microhttpd\.h",
}
STORE_SIGNALS = {
    "sqlite": r"\bsqlite3?\b|better-sqlite3|rusqlite",
    "postgres": r"\bpostgres(?:ql)?\b|psycopg|pgx/|lib/pq",
    # "mySqliteDB" names an SQLite module, not a MySQL store.
    "mysql": r"\bmysql(?!ite)\w*",
    "mongodb": r"\bmongo(?:db|ose)\b",
}
HTTP = re.compile(
    r"\.listen\s*\(|\bListenAndServe\(|\b(?:Threading)?HTTPServer\(|\bHttpServer\.bind\("
)
FIXED_PORT = re.compile(
    r"""(?:\b(?:Threading)?HTTPServer\(\s*\(\s*['"](?:127\.0\.0\.1|localhost|0\.0\.0\.0)?['"]\s*,|\b\w+\.listen\()\s*(\d{4,5})\s*[,)]"""
)
CLI = re.compile(r"""__name__\s*==\s*["']__main__|sys\.argv|argparse|process\.argv|^#!""")
MAIN = re.compile(r"\b(?:int|func|fun|void|fn)\s+main\s*\(|@main\b")


def _node_entries(text, root, files):
    package = inventory._json(text)
    binary = package.get("bin")
    if binary:
        choices = binary.values() if isinstance(binary, dict) else [binary]
        category = "cli"
    else:
        export = package.get("exports")
        for _ in range(5):
            if not isinstance(export, dict):
                break
            export = next(
                (export[k] for k in (".", "import", "node", "default", "require") if k in export),
                None,
            )
        choices = [export, package.get("main")]
        category = "library"
    entries = {}
    for value in choices:
        if type(value) is not str or len(value) > 1024:
            continue
        # Resolve solely by exact lookup in the admitted file map. Never follow a path.
        name = value.removeprefix("./")
        if name.startswith("/") or ".." in name.split("/"):
            continue
        for suffix in ("", ".js", ".ts", "/index.js"):
            path = str(root / (name + suffix))
            if path in files and PurePosixPath(path).suffix in {
                ".js",
                ".mjs",
                ".cjs",
                ".ts",
                ".mts",
                ".cts",
            }:
                entries[path] = category
                break
        if entries and not binary:
            break
    return entries


def _group():
    return {key: set() for key in ("evidence", "hints", "dependencies", "frameworks", "stores")}


def _manifest(group, text, path, declared, files):
    marker = inventory._marker(path.name)
    if not marker:
        return
    if marker == "package.json":
        declared.update(_node_entries(text, path.parent, files))
    _, _, runtime, dependencies, hints = inventory._details(marker, text)
    group["hints"].update(hints)
    if runtime:
        group["hints"].add("runtime-" + runtime)
    for dep in dependencies:
        key = dep.lower()
        if key in FRAMEWORKS:
            group["frameworks"].add(FRAMEWORKS[key])
        if key in inventory.KNOWN or key in FRAMEWORKS:
            group["dependencies"].add(key)
        else:
            group["hints"].add("other_dependencies")
        if key in inventory.STORES:
            group["stores"].add(inventory.STORES[key])


def _classify(entry, group, signals, language):
    if not entry:
        return "unknown"
    frameworks = group["frameworks"]
    if signals == "http" or frameworks & WEB:
        return "http"
    if signals == "cli":
        return "cli"
    if frameworks & FRONTEND:
        return "frontend"
    if signals == "library" or (
        language in {"python", "javascript", "typescript"}
        and PurePosixPath(entry).stem not in {"main", "cli", "server", "__main__"}
    ):
        return "library"
    return "cli"


def components(tree, files):
    groups = defaultdict(_group)
    declared, candidates, by_language = {}, defaultdict(dict), defaultdict(list)
    ports = {}
    remaining = inventory.TOTAL_BYTES
    inspected = 0

    def read(file):
        nonlocal remaining, inspected
        if inspected >= 512 or file["size"] > min(remaining, inventory.FILE_BYTES):
            tree.gaps.add("parse_limit")
            return ""
        inspected += 1
        remaining -= file["size"]
        try:
            return inventory._read(tree.dest / file["path"]).decode("utf-8-sig")
        except (OSError, UnicodeError):
            tree.gaps.add("unreadable_document")
            return ""

    def signals(group, text):
        group["frameworks"].update(
            name for name, pattern in SIGNALS.items() if re.search(pattern, text, re.MULTILINE)
        )
        group["stores"].update(
            name
            for name, pattern in STORE_SIGNALS.items()
            if re.search(pattern, text, re.IGNORECASE)
        )

    for file in files:
        path = PurePosixPath(file["path"])
        kind = EXTRA_MARKERS.get(path.name, inventory.MARKERS.get(inventory._marker(path.name)))
        if not kind:
            continue
        group = groups[path.parent, kind]
        group["evidence"].add(str(path))
        text = read(file)
        signals(group, text)
        if text:
            try:
                _manifest(group, text, path, declared, tree.rows)
            except (ValueError, TypeError, AttributeError, RecursionError, OverflowError):
                group["hints"].add("manual_review")

    roots = set(groups)
    for file in sorted(files, key=lambda f: f["role"] != "entrypoint"):
        path = PurePosixPath(file["path"])
        tech = SUFFIXES.get(path.suffix)
        if path.name == "artisan":
            tech = SUFFIXES[".php"]
        elif path.name == "rails" and path.parent.name == "bin":
            tech = SUFFIXES[".rb"]
        if (
            not tech
            or file["role"] in {"test", "documentation", "manifest", "ci"}
            or (file["role"] == "assets" and path.name != "index.php")
            or {"vendor", "third_party", "third-party"} & set(path.parts)
        ):
            continue
        kind = tech.ecosystem or tech.name
        root = next((p for p in path.parents if (p, kind) in roots), path.parent)
        key = (root, kind)
        by_language[key].append(path)
        text = read(file)
        category = declared.get(str(path))
        if HTTP.search(text):
            category = "http"
            if (m := FIXED_PORT.search(text)) and 1024 <= int(m[1]) <= 65535:
                ports[path] = int(m[1])
        elif CLI.search(text) or MAIN.search(text):
            category = "cli"
        if category or file["role"] == "entrypoint" or path.name in {"rails", "index.php"}:
            candidates[key][path] = category
        if key in groups or path in candidates[key] or root == PurePosixPath("."):
            signals(groups[key], text)

    for key, paths in by_language.items():
        if (
            not candidates[key]
            and len(paths) == 1
            and (key in groups or key[0] == PurePosixPath("."))
        ):
            candidates[key][paths[0]] = None
            groups[key]["hints"].add("inferred_entrypoint")
        # Keep manifest-backed libraries visible even without a known launcher.
        if not groups:
            groups[key]["evidence"].add(str(paths[0]))
    if not groups:
        groups[PurePosixPath("."), "unknown"] = _group()

    result = []
    detected = {root for root, kind in groups if kind != "unknown"}
    for key, group in sorted(groups.items()):
        root, kind = key
        if kind == "unknown" and root in detected:
            continue
        if kind == "unknown":
            tree.gaps.add("profile_required")
        for field, values in groups.get((root, "unknown"), {}).items():
            group[field].update(values)
        entries = candidates[key]
        # Explicit launchers take priority over convention-only module names.
        explicit = {p: s for p, s in entries.items() if str(p) in declared}
        if explicit:
            entries = explicit
        elif kind == "php" and root / "artisan" in entries:
            entries = {root / "artisan": "http"}
        elif kind == "ruby" and root / "bin/rails" in entries:
            entries = {root / "bin/rails": "http"}
        for path, signal in sorted(entries.items()) or [(None, None)]:
            entry = str(path) if path else None
            language = SUFFIXES[path.suffix].name if path and path.suffix else kind
            if not path and by_language[key]:
                languages = {SUFFIXES[p.suffix].name for p in by_language[key]}
                if len(languages) == 1:
                    language = next(iter(languages))
            if entry:
                tree.rows[entry]["role"] = "entrypoint"
            result.append(
                {
                    "id": f"component-{len(result) + 1}",
                    "root": str(root),
                    "kind": kind,
                    "language": language,
                    "entrypoint": entry,
                    "port": ports.get(path),
                    "architecture": _classify(entry, group, signal, language),
                    **{field: sorted(values) for field, values in group.items()},
                    "evidence": sorted(group["evidence"] | ({entry} if entry else set())),
                }
            )
    return result
