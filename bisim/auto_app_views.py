"""Minimal per-operation role views and bounded symbol retrieval for the web-app profile."""

import hashlib
import json
import re
import shutil
import stat
from collections import deque
from pathlib import Path

from . import auto_agents_workspace as workspace
from . import repo_intake
from .repo_store import require

ROLES = ("analyst", "scaffold", "author", "reviewer", "integrator", "repair")
WITH_PROJECT = ("author", "repair", "reviewer", "scaffold", "integrator")
SOURCES = (".js", ".mjs", ".cjs")
SKIP = {"node_modules", ".git", "dist", "build"}
LIMITS = {"bytes": 65536, "symbols": 48, "files": 64, "source": 262144, "project": 128}
GOALS = {
    "analyst": "Describe the observable behavior of the slice from the reference excerpts.",
    "scaffold": "Create the minimal Flask, Jinja and SQLite skeleton for the slice.",
    "author": "Implement the slice in work/project. Edit only the permitted paths.",
    "reviewer": "Challenge the candidate in work/project and write public findings only.",
    "integrator": "Combine accepted slice work without widening permitted paths.",
    "repair": "Fix the public failure in work/project. Do not weaken tests or prior evidence.",
}
EXCLUDED = ("hidden", "histor", "credential", "secret", "token", "controller", "password")
HEAD = re.compile(r"\b(?:app|router)\s*\.\s*(get|post|put|patch|delete)\s*\(", re.IGNORECASE)
FUNCTION = re.compile(
    r"^(?:export\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)", re.MULTILINE
)
CONST = re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=", re.MULTILINE)
IDENT = re.compile(r"[A-Za-z_$][\w$]*")


def goal(role: str, slice: dict) -> str:
    require(role in ROLES, "invalid_role")
    name = slice.get("id", "slice")
    return f"# {role.title()}: {name}\n\n{GOALS[role]}\n\nExit when: {slice.get('exit', 'public checks pass')}.\n"


def _end(src, i):
    """Index just after a string, comment or template literal starting at i, else i."""
    pair = src[i : i + 2]
    if pair == "//":
        j = src.find("\n", i)
        return len(src) if j < 0 else j
    if pair == "/*":
        j = src.find("*/", i + 2)
        return len(src) if j < 0 else j + 2
    if src[i] in "'\"":
        j = i + 1
        while j < len(src) and src[j] != src[i] and src[j] != "\n":
            j += 2 if src[j] == "\\" else 1
        return j + 1
    if src[i] == "`":
        j = i + 1
        while j < len(src) and src[j] != "`":
            if src[j] == "\\":
                j += 2
            elif src[j : j + 2] == "${":
                j = _match(src, j + 1) + 1
            else:
                j += 1
        return j + 1
    return i


def _match(src, i):
    """Index of the bracket closing the one at i. Brackets in strings and comments are ignored."""
    depth, j = 0, i
    while j < len(src):
        skip = _end(src, j)
        if skip != j:
            j = skip
            continue
        depth += src[j] in "({["
        depth -= src[j] in ")}]"
        if depth == 0:
            return j
        j += 1
    return len(src) - 1


def _statement_end(src, i):
    """End of a top-level `const` initializer: the first `;` outside any bracket."""
    j = i
    while j < len(src):
        skip = _end(src, j)
        if skip != j:
            j = skip
        elif src[j] in "({[":
            j = _match(src, j) + 1
        elif src[j] == ";":
            return j + 1
        else:
            j += 1
    return len(src)


def _definitions(src):
    found = {}
    for match in FUNCTION.finditer(src):
        paren = src.find("(", match.end())
        brace = src.find("{", _match(src, paren) + 1) if paren >= 0 else -1
        if brace >= 0:
            found[match.group(1)] = (match.start(), _match(src, brace) + 1)
    for match in CONST.finditer(src):
        found.setdefault(match.group(1), (match.start(), _statement_end(src, match.end())))
    return found


def _template(literal):
    """Normalize a route path so that parameters and template holes compare equal."""
    literal = re.sub(r"\$\{[^}]*\}", ":", literal.strip("'\"`"))
    return re.sub(r":[\w$]*", ":", literal)


def _routes(src):
    for match in HEAD.finditer(src):
        paren = match.end() - 1
        j = paren + 1
        while src[j : j + 1].isspace():
            j += 1
        if src[j : j + 1] not in "'\"`":
            continue
        path = src[j : _end(src, j)]
        yield match.group(1).upper(), _template(path), match.start(), _match(src, paren) + 1


def _line(src, offset):
    return src.count("\n", 0, offset) + 1


def _name(text):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "item"


def _source_files(root):
    files = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        info = path.lstat()
        if (
            path.suffix in SOURCES
            and stat.S_ISREG(info.st_mode)
            and not SKIP & set(rel.parts)
            and info.st_size <= LIMITS["source"]
        ):
            files.append((rel.as_posix(), path.read_text("utf8", errors="replace")))
    return files[: LIMITS["files"]]


def retrieve(source_root: Path, routes: list, *, limit_bytes=65536, limit_symbols=48) -> dict:
    """Route handlers first, then the top-level helpers and schema they reference."""
    sources = dict(_source_files(source_root))
    defs = {n: (f, *span) for f, s in sources.items() for n, span in _definitions(s).items()}
    queue, seen = deque(), set()
    for route in routes:
        method, path = route["method"].upper(), _template(route["path"])
        for file, src in sources.items():
            for m, p, a, b in _routes(src):
                if (m, p) == (method, path):
                    queue.append((f"{method} {route['path']}", file, a, b, "route"))
    for name, (file, a, b) in defs.items():
        if "CREATE TABLE" in sources[file][a:b]:
            queue.append((name, file, a, b, "symbol"))
    return _walk(queue, seen, sources, defs, limit_bytes, limit_symbols)


TEXT = {*SOURCES, ".ejs", ".html", ".htm", ".hbs", ".handlebars", ".mustache", ".njk", ".pug"}
TEXT |= {".css", ".sql"}


def whole_source(source_root: Path) -> tuple[dict, bool]:
    """Every small code, template and style file, with credential-like values redacted."""
    files, size, truncated = {}, 0, False
    for path in sorted(source_root.rglob("*")):
        rel = path.relative_to(source_root)
        if (
            path.is_symlink()
            or not path.is_file()
            or (path.suffix and path.suffix.lower() not in TEXT and rel.name != "package.json")
            or SKIP & set(rel.parts)
            or any(part.startswith(".") for part in rel.parts)
            or repo_intake._exclude(rel.as_posix())
        ):
            continue
        raw = path.read_bytes()
        # Files without a suffix count only when they are scripts, such as bin/www.
        if not path.suffix and not raw.startswith(b"#!"):
            continue
        try:
            text = raw.decode("utf8")
        except UnicodeDecodeError:
            truncated = True
            continue
        if len(raw) > LIMITS["bytes"] or size + len(raw) > LIMITS["source"]:
            truncated = True
            continue
        size += len(raw)
        files["reference/source/" + rel.as_posix()] = re.sub(workspace.DENY, "[redacted]", text)
    return files, truncated


def _walk(queue, seen, sources, defs, limit_bytes, limit_symbols):
    files, provenance, size, truncated = {}, [], 0, False
    while queue:
        symbol, file, a, b, basis = queue.popleft()
        if (file, a) in seen:
            continue
        seen.add((file, a))
        src = sources[file]
        text = src[a:b]
        if len(provenance) >= limit_symbols or size + len(text.encode()) > limit_bytes:
            truncated = True
            continue
        size += len(text.encode())
        view = f"reference/source/{_name(file)}#{_name(symbol)}.txt"
        shown = re.sub(workspace.DENY, "[redacted]", text)
        files[view] = shown + "\n"
        provenance.append(
            {
                "symbol": symbol,
                "path": file,
                "lines": [_line(src, a), _line(src, b - 1)],
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "basis": basis,
                "redacted": shown != text,
            }
        )
        for word in dict.fromkeys(IDENT.findall(text)):
            if word in defs and word != symbol:
                f, x, y = defs[word]
                queue.append((word, f, x, y, "symbol"))
    return {"files": files, "provenance": provenance, "truncated": truncated}


def _clean(value):
    if isinstance(value, dict):
        return {
            k: _clean(v)
            for k, v in value.items()
            if not any(x in str(k).casefold() for x in EXCLUDED)
        }
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _copy_project(project, target):
    count = 0
    for path in sorted(project.rglob("*")):
        rel = path.relative_to(project)
        info = path.lstat()
        name = rel.as_posix()
        if (
            not stat.S_ISREG(info.st_mode)
            or any(p.startswith(".") for p in rel.parts)
            or "__pycache__" in rel.parts
            or workspace.INSTRUCTIONS.search(name)
            or repo_intake._exclude(name)
        ):
            continue
        count += 1
        require(count <= LIMITS["project"], "input_limit")
        dest = target.joinpath(*rel.parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)


def _put(view, name, text):
    path = view.joinpath(*name.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf8", newline="\n")


def build(
    view: Path,
    role,
    *,
    slice,
    source_root,
    project_dir,
    public_result,
    contract,
    inputs=None,
    extra=None,
):
    """Write the smallest view this role needs. Nothing outside the public prefixes.

    `inputs` are public synthetic startup inputs both sides load, such as the seed file.
    `extra` are screened public files at their view path, such as whole source files.
    """
    require(role in ROLES, "invalid_role")
    for name, text in (inputs or {}).items():
        _put(view, "reference/inputs/" + name, text)
    for name, text in (extra or {}).items():
        _put(view, name, text)
    found = retrieve(source_root, slice.get("routes", []))
    _put(view, "job/goal.md", goal(role, slice))
    job = {
        "role": role,
        "goals": slice.get("goals", []),
        "contract": contract,
        "paths": slice.get("paths", []),
        "base": slice.get("base"),
        "base_hashes": slice.get("base_index", {}),
        "accepted": slice.get("accepted", []),
        "tests": slice.get("tests", []),
        "limits": slice.get("limits", {}),
        "exit": slice.get("exit", []),
        "retrieval": {"provenance": found["provenance"], "truncated": found["truncated"]},
    }
    _put(view, "job/slice.json", json.dumps(_clean(job), indent=2, sort_keys=True) + "\n")
    for name, text in found["files"].items():
        _put(view, name, text)
    if role in WITH_PROJECT and project_dir is not None:
        _copy_project(project_dir, view / "work" / "project")
    if public_result is not None:
        _put(
            view, "evidence/public/result.json", json.dumps(_clean(public_result), indent=2) + "\n"
        )
    return workspace.projection(view)
