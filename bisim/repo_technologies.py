"""Trusted language recipes. Imports supply evidence, never executable command templates."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class Technology:
    """One side of a comparison. A new language requires no source/target pair table."""

    name: str
    suffixes: tuple[str, ...]
    entry: str
    files: tuple[str, ...]
    invoke: tuple[str, ...]
    build: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    ecosystem: str = ""


TECHNOLOGIES = (
    Technology(
        "python",
        (".py",),
        "main.py",
        ("pyproject.toml", "tests/test_main.py"),
        ("python3", "{entry}"),
        aliases=("py", "python3"),
    ),
    Technology(
        "javascript",
        (".js", ".mjs", ".cjs", ".jsx"),
        "index.js",
        ("package.json", "test/index.test.js"),
        ("node", "{entry}"),
        aliases=("js", "node", "node.js", "nodejs"),
    ),
    Technology(
        "typescript",
        (".ts", ".mts", ".cts", ".tsx"),
        "index.ts",
        ("package.json", "tsconfig.json", "test/index.test.ts"),
        ("node", "{entry}"),
        aliases=("ts",),
        ecosystem="javascript",
    ),
    Technology(
        "go",
        (".go",),
        "main.go",
        ("go.mod", "main_test.go"),
        ("./application",),
        ("go", "build", "-buildvcs=false", "-o", "application", "{entry}"),
        ("golang",),
    ),
    Technology(
        "rust",
        (".rs",),
        "src/main.rs",
        ("Cargo.toml", "tests/application.rs"),
        ("./application",),
        ("rustc", "--edition=2021", "{entry}", "-o", "application"),
    ),
    Technology(
        "c",
        (".c",),
        "main.c",
        ("Makefile", "tests/test.c"),
        ("./application",),
        ("cc", "{entry}", "-o", "application", "-lm"),
    ),
    Technology(
        "cpp",
        (".cpp", ".cc", ".cxx"),
        "main.cpp",
        ("CMakeLists.txt", "tests/test.cpp"),
        ("./application",),
        ("c++", "-std=c++17", "{entry}", "-o", "application"),
        ("c++", "cxx"),
        "c",
    ),
    Technology(
        "csharp",
        (".cs",),
        "Program.cs",
        ("App.csproj", "tests/Tests.csproj", "tests/Program.cs"),
        ("dotnet", "run", "--no-build", "--no-launch-profile", "--"),
        ("dotnet", "build", "--nologo"),
        ("c#", "cs", ".net", "dotnet"),
        "dotnet",
    ),
    Technology(
        "java",
        (".java",),
        "Main.java",
        ("MainTest.java",),
        ("java", "{class}"),
        ("javac", "-d", ".", "{entry}"),
        ecosystem="jvm",
    ),
    Technology(
        "kotlin",
        (".kt",),
        "Main.kt",
        ("MainTest.kt",),
        ("java", "-jar", "application.jar"),
        ("kotlinc", "{entry}", "-include-runtime", "-d", "application.jar"),
        ("kt",),
        "jvm",
    ),
    Technology(
        "php", (".php",), "index.php", ("composer.json", "tests/test.php"), ("php", "{entry}")
    ),
    Technology(
        "ruby",
        (".rb",),
        "main.rb",
        ("Gemfile", "test/test_main.rb"),
        ("ruby", "{entry}"),
        aliases=("rb",),
    ),
    Technology(
        "swift",
        (".swift",),
        "main.swift",
        ("Tests/Test.swift",),
        ("./application",),
        ("swiftc", "{entry}", "-o", "application"),
    ),
    Technology(
        "dart",
        (".dart",),
        "bin/main.dart",
        ("pubspec.yaml", "test/main_test.dart"),
        ("dart", "{entry}"),
    ),
)
REGISTRY = {item.name: item for item in TECHNOLOGIES}
ALIASES = {alias: item.name for item in TECHNOLOGIES for alias in item.aliases}
SUFFIXES = {suffix: tech for tech in TECHNOLOGIES for suffix in tech.suffixes}


def canonical(language):
    name = (language or "").strip().casefold()
    return ALIASES.get(name, name)


def languages():
    return list(REGISTRY)


def layout(language):
    item = REGISTRY.get(canonical(language))
    return [item.entry, *item.files] if item else []


def details(info):
    """Select only unambiguous entry points, retaining all components for manual review."""
    components = info.get("components", [])
    entries = [c for c in components if c.get("entrypoint")]
    options = entries or components
    component = options[0] if len(options) == 1 else {}
    warnings = list(info.get("gaps", []))
    if len(options) > 1:
        warnings.append("select_component")
    elif not entries:
        warnings.append("entrypoint_required")
    return {
        "language": component.get("language", component.get("kind", "unknown")),
        "root": component.get("root", "."),
        "entrypoint": component.get("entrypoint"),
        "port": component.get("port"),
        "architecture": component.get("architecture", "unknown"),
        "frameworks": component.get("frameworks", []),
        "dependencies": component.get("dependencies", []),
        "stores": component.get("stores", []),
        "warnings": sorted(set(warnings + component.get("hints", []))),
    }


def _prepare(item, entry, names, env):
    """Only install from reviewed images, with network isolation enforced by the worker."""
    args = {"entry": entry, "class": PurePosixPath(entry).stem}
    command = [part.format(**args) for part in item.invoke]
    build = [[part.format(**args) for part in item.build]] if item.build else []
    if item.name in ("javascript", "typescript"):
        if names & {"package-lock.json", "npm-shrinkwrap.json"}:
            build.append(["npm", "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"])
        elif "pnpm-lock.yaml" in names:
            build.append(["pnpm", "install", "--offline", "--frozen-lockfile", "--ignore-scripts"])
    elif item.name == "python" and "requirements.txt" in names:
        build.append(
            [
                "python3",
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-cache-dir",
                "--only-binary=:all:",
                "--find-links=/opt/wheels",
                "--target=.deps",
                "-r",
                "requirements.txt",
            ]
        )
        env["PYTHONPATH"] = ".deps"
    elif item.name == "go":
        env.update(GOTOOLCHAIN="local", GOCACHE="/work/.go-cache")
        if "go.mod" in names:
            build[0][-1] = str(PurePosixPath(entry).parent)
            if build[0][-1] != ".":
                build[0][-1] = "./" + build[0][-1]
    elif item.name == "rust" and "Cargo.toml" in names:
        flag = "--frozen" if "Cargo.lock" in names else "--offline"
        build = [["cargo", "build", flag]]
        command = ["cargo", "run", flag, "--quiet", "--"]
    elif item.name == "csharp":
        env.update(HOME="/work", DOTNET_CLI_HOME="/work/.dotnet", DOTNET_CLI_TELEMETRY_OPTOUT="1")
        if "packages.lock.json" in names:
            build = [["dotnet", "restore", "--locked-mode"], [*build[0], "--no-restore"]]
    elif item.name == "ruby" and "Gemfile.lock" in names:
        env.update(BUNDLE_FROZEN="true")
        build.append(["bundle", "install", "--local"])
        command = ["bundle", "exec", *command]
    elif item.name == "php" and "composer.lock" in names:
        env["COMPOSER_DISABLE_NETWORK"] = "1"
        build.append(["composer", "install", "--no-interaction", "--no-plugins", "--no-scripts"])
    elif item.name == "dart" and "pubspec.yaml" in names:
        env.update(HOME="/work", DART_SUPPRESS_ANALYTICS="true")
        build.append(["dart", "pub", "get", "--offline"])
    elif item.name == "swift":
        env["HOME"] = "/work"
        if "Package.swift" in names:
            build = [["swift", "build", "--disable-automatic-resolution"]]
            command = ["swift", "run", "--skip-build"]
    return build, command


def _server(item, entry, frameworks, command, build, names):
    if item.name in ("java", "kotlin"):
        if "spring-boot" in frameworks and "pom.xml" in names:
            build[:] = [["mvn", "--offline", "compile"]]
            return ["env", "SERVER_PORT={port}", "mvn", "--offline", "spring-boot:run"]
        if names & {"build.gradle", "build.gradle.kts"}:
            gradle = ["gradle", "--offline", "--no-daemon"]
            build[:] = [[*gradle, "classes"]]
            task = "bootRun" if "spring-boot" in frameworks else "run"
            return ["env", "SERVER_PORT={port}", "PORT={port}", *gradle, task]
    if item.name == "python":
        if "django" in frameworks and entry == "manage.py":
            return [*command, "runserver", "127.0.0.1:{port}", "--noreload"]
        if "fastapi" in frameworks:
            return [
                "python3",
                "-m",
                "uvicorn",
                PurePosixPath(entry).stem + ":app",
                "--app-dir",
                str(PurePosixPath(entry).parent),
                "--port",
                "{port}",
            ]
        if "flask" in frameworks:
            return [
                "python3",
                "-m",
                "flask",
                "--app",
                entry,
                "run",
                "--port",
                "{port}",
                "--no-reload",
            ]
    if "next" in frameworks:
        build.append(["./node_modules/.bin/next", "build"])
        return ["./node_modules/.bin/next", "start", "-p", "{port}"]
    if "rails" in frameworks:
        return ["ruby", "bin/rails", "server", "-p", "{port}"]
    if item.name == "php":
        if "laravel" in frameworks:
            return ["php", "artisan", "serve", "--port={port}"]
        return ["php", "-S", "127.0.0.1:{port}", entry]
    if item.name == "csharp":
        return [*command, "--urls", "http://127.0.0.1:{port}"]
    return ["env", "PORT={port}", *command]


def _environment(info, role, detected):
    root = detected["root"]
    entries = info.get("files", [])
    result = {
        "image": os.environ.get(f"BISIM_{role}_IMAGE", ""),
        "root": root,
        "locks": {f["path"]: f["sha256"] for f in entries if f["role"] == "lock"},
        "invoke": [],
        "start": [],
        "ready": "",
        "build": [],
        "env": {},
    }
    item = REGISTRY.get(canonical(detected["language"]))
    if item and not result["image"]:
        result["image"] = os.environ.get("BISIM_TOOLCHAIN_" + item.name.upper(), "")
    if not item or not detected["entrypoint"]:
        return result
    entry = str(PurePosixPath(detected["entrypoint"]).relative_to(root))
    # An option-like repository name must always be passed as a file argument.
    if entry.startswith(("-", "@")):
        entry = "./" + entry
    names = {p.name for f in entries if str((p := PurePosixPath(f["path"])).parent) == root}
    build, command = _prepare(item, entry, names, result["env"])
    if detected["architecture"] == "http":
        result["start"] = _server(item, entry, detected["frameworks"], command, build, names)
        result["port"] = detected.get("port")
        result["ready"] = "/"
    else:
        result["invoke"] = command
    result["build"] = build
    return result


def profile(ws):
    """Produce an editable runner-profile/v1. No build or environment checks occur here."""
    source = ws["inputs"]["source"]
    target = ws["inputs"].get("target", {})
    left, right = details(source), details(target)
    if not target.get("files") and ws.get("mode") == "migrate":
        language = canonical(ws["target"].get("language"))
        if item := REGISTRY.get(language):
            framework = (ws["target"].get("framework") or "").strip().casefold()
            right.update(
                language=language,
                entrypoint=item.entry,
                frameworks=[framework],
                architecture="http" if left["architecture"] == "http" else "cli",
            )
            target = {"files": [{"path": p, "role": "source"} for p in layout(language)]}
    return {
        "schema": "runner-profile/v1",
        "release": os.environ.get("BISIM_REPO_RELEASE", ""),
        "source": _environment(source, "SOURCE", left),
        "target": _environment(target, "TARGET", right),
    }
