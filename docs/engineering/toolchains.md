# Repository toolchains

A language recipe suggests a program to run in the [reviewed Linux worker](repository-driver.md). Each side has its own recipe. The same rules and independent readers compare their behavior. Detecting an entry point or compiling a program leaves behavior, installation from scratch and migration coverage open.

## Input and setup

Use a local directory, an HTTPS GitHub repository URL, a `/commit/<full-sha>` permalink or `/tree/<ref>/<folder>`. A tree URL treats the first segment as the ref. For branch names containing slashes supply the complete `--source-ref` or `--target-ref` to disambiguate the split. Conflicting explicit paths or refs stop intake. Prefer immutable full commit permalinks. Public access still requires fetch authorization. [Intake limits](repositories.md) apply to the full archive.

The [detector](../../bisim/repo_detect.py) groups entry points under nearby manifests. It inspects up to 512 text files and 2 MiB in aggregate, with a 64 KiB per-file ceiling. Commands in package scripts never become launch arguments. The inventory displays a controlled list of dependency names, framework and database hints. Multiple runnable components require selecting a subtree or editing the profile. A single inferred file may be a library. Only a compatible adapter can demonstrate its behavior.

The [registry](../../bisim/repo_technologies.py) supplies build and launch argument arrays and a proposed target layout. To add a language, register its suffixes, aliases, entry file, suggested output files and launch command. Add specialized manifest, offline build or server handling only when needed. Include a positive and ambiguous input and a real launch test. Imported files cannot register a recipe. For an unlisted runtime, use an explicit reviewed profile and scope.

- The operator prepares approved image IDs for source, target and observer. All launches use the resolved local image digests, with external networking disabled. Missing packages require a reviewed offline cache, wheel directory or replacement image. Never pass a developer home or credentials into the worker.
- An npm lock selects [npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci/) offline with lifecycle scripts disabled. The pnpm recipe also freezes the lock. [Node type stripping](https://nodejs.org/api/typescript.html) covers erasable TypeScript syntax. JSX, decorators, path mappings and framework compilation need separate tooling.
- A Python requirements file selects [pip with no index](https://pip.pypa.io/en/stable/cli/pip_install/), binary wheels in `/opt/wheels` and a private `.deps` directory. Preinstall dependencies of isolated Python library adapters in the image. The generated Go launcher uses the local toolchain. [Cargo](https://doc.rust-lang.org/cargo/commands/cargo-build.html) uses frozen mode with a lock and offline mode otherwise.
- Service hints include Flask, FastAPI, Django, Express, Next.js, ASP.NET, Spring Boot, Ktor, Laravel, Rails, Gin, Axum, Vapor and Shelf. Most recipes require an application that honors `PORT`. The observer can use a literal unprivileged port inferred from a loopback Python HTTPServer or a Node listener. It never publishes the port to the host. Check readiness, service dependencies, framework-specific launchers and side effects independently.
- Existing projects with multiple build targets, native add-ons, custom package registries, generated sources or nonstandard launchers may need an edited profile. A chosen framework, runtime version or toolchain does not establish that the exported application uses it.

## Local evidence

The [planning tests](../../tests/test_repo_technologies.py) checked both sides of 196 language combinations with synthetic inputs, including C# and C++ aliases. They checked generated profiles and target files only.

The [launch tests](../../tests/test_repo_toolchains.py) ran on Windows with Docker Desktop Linux containers, an explicit desktop isolation choice and synthetic programs only. Each probe staged a fresh snapshot and used the real worker to build and invoke the program. CLI checks required exit code zero, exactly `OK` followed by a newline, empty stderr and no files. The Python HTTP check required a 200 response and the expected JSON body. The JS test included a failing install hook that would have stopped the build if run. There were no third-party npm packages in the test lock.

| Probe | Local image | Image ID prefix | Launch |
| --- | --- | --- | --- |
| Python CLI and HTTP | `python:3.12-slim` | `5b5fe805d367` | Passed |
| JavaScript and TypeScript | `node:24-slim` | `115c0283a426` | Passed |
| Go | `golang:1.25-alpine` | `1ae0735f00da` | Passed |
| C and C++ | `gcc:14` | `ae5dd864170e` | Passed |
| Java | `eclipse-temurin:21-jdk-alpine` | `c07bb82e004a` | Passed |
| Kotlin | `bisim-kotlin:2.2.21` | `42f834f655e7` | Passed |
| Ruby | `ruby:3.4-alpine` | `5b2b45b94810` | Passed |
| PHP | `php:8.4-cli-alpine` | `dd23a8c78d75` | Passed |
| Rust | `rust:1-alpine` | `b8769b1979dc` | Passed |
| C# | `mcr.microsoft.com/dotnet/sdk:10.0-alpine` | `044eb0d119ad` | Passed |
| Dart | `dart:stable` | `95c84167b55b` | Passed |
| Swift | `swift:6.2-bookworm` | `fa0727d39eaf` | Passed |

These single-generation launch probes do not verify framework compatibility, migration quality, production isolation or application behavior beyond the tiny programs. The default isolation mode remains `runsc`.

For a repeat, prepare local images separately and compare their full IDs before execution. Tags can move. The Kotlin build uses a pinned JDK and the [JetBrains compiler](https://kotlinlang.org/docs/command-line.html) archive with a fixed checksum. Its image build downloads the archive. Use the reviewed Dockerfile alone as build input. The test itself never pulls images.

```sh
docker build --network=none -t bisim-kotlin:2.2.21 - < runtime/toolchains/Kotlin.Dockerfile
BISIM_TOOLCHAIN_E2E=all python -m unittest discover -s tests -p test_repo_toolchains.py -v
```

Use `BISIM_TOOLCHAIN_E2E=python,http,javascript,typescript` to run a subset. The local rehearsals used `BISIM_REPO_ISOLATION=desktop` for these reviewed synthetic fixtures. Use dedicated isolation for unfamiliar projects.

## Browser checks on static sites

The [frontend adapter](../../bisim/repo_frontend.py) handles small sites with a root `index.html`. It suggests one flow using the first button or a local HTML link. Button cases read the initial state and the state after one and two clicks. Navigation cases read the original page, follow a link and return via browser history. Read targets include test IDs and accessible roles. An unchanged source across every case, an unresolved selector or a missing browser blocks automatic confirmation. Browser checks compare status and text. They leave appearance, external services, unselected controls and persistence unverified.

Use Python 3 images for both static trees. An empty migration target instead uses the destination launcher and a `PORT` environment variable. The author must implement the server and interface, with a separately reviewed description of the required behavior. The automatic brief omits content from the page. The adapter requests manual review for package manifests, forms, embedded frames and common storage or network APIs. Static detection cannot identify every effect. Select independent readers before testing workflows that change stored data.

For the [browser regression](../../tests/test_repo_frontend.py), build the independent observer separately with [Playwright's headless Chromium shell](https://playwright.dev/python/docs/browsers). This build needs package and browser downloads. Application jobs remain offline. Pass the Dockerfile through stdin to avoid sending any project files as build context. Review dependencies and compare the resulting image ID before use. System packages and transitive dependencies can change between builds.

```sh
docker build -t bisim-frontend-browser:1.65.3 - <<'EOF'
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browser HOME=/tmp
RUN python3 -m pip install --no-cache-dir --only-binary=:all: playwright==1.65.3
RUN apt-get update && apt-get install --no-install-recommends -y libstdc++6 libatomic1 ca-certificates
RUN python3 -m playwright install --only-shell --with-deps chromium
USER 10001:10001
EOF
docker image inspect bisim-frontend-browser:1.65.3 --format '{{.Id}}'
BISIM_FRONTEND_E2E=bisim-frontend-browser:1.65.3 python -m unittest discover -s tests -p test_repo_frontend.py -v
```

The local trial used the desktop isolation option on reviewed synthetic trees, Chrome Headless Shell 159.0.8154.6, observer `716dcc85a954`, Python image `5b5fe805d367`, worker `fc854070029b` and controller `153363be8b23`. A direct observer check read `2` after two clicks on the original and `4` on the deliberately changed counter. Both pages returned HTTP 200.

An end-to-end Compare run on the same fixtures opened the sites with `--auto`, captured six checks from two fresh references, approved the generated digest for the test and returned `regression` with exit code 1. Four checks matched. The first observed discrepancy was at `/body`. The static-site migration test exercised draft generation for a Go server only.
