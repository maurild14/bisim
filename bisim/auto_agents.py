"""Account-bound capability resolver and disposable file-capable client sessions."""

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

from . import auto_agents_workspace as rooms
from . import repo_codex, session
from .auto_agents_workspace import AgentError, check
from .source import ConfigurationError

ROLES = ("analyst", "author", "reviewer")
SELECTORS = ("provider", "model", "effort")
DISABLED = repo_codex.DISABLED + (
    "goals",
    "memories",
    "view_image",
    "image_generation",
    "skill_mcp_dependency_install",
)
STALE = "Agent settings changed. Refresh connections and select again."
UNKNOWN = "Unsupported agent selection. Refresh connections and select again."
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
    RecursionError,
    ConfigurationError,
    subprocess.SubprocessError,
    http.client.HTTPException,
)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _token(value):
    return isinstance(value, str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", value)


def _models(provider, entries, supported=()):
    models = {}
    duplicates = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or entry.get("hidden", False) is not False
            or entry.get("selectable", True) is not True
            or entry.get("lifecycle", "active") != "active"
        ):
            continue
        if provider == "codex":
            model = entry.get("model")
            choices = entry.get("supportedReasoningEfforts", [])
            if not isinstance(choices, list):
                continue
            efforts = [row.get("reasoningEffort") for row in choices if isinstance(row, dict)]
            default = entry.get("defaultReasoningEffort")
            is_default = entry.get("isDefault") is True
        else:
            model = entry.get("id")
            if not isinstance(model, str) or not model.startswith("claude-"):
                continue
            caps = entry.get("capabilities")
            levels = caps.get("effort") if isinstance(caps, dict) else None
            efforts = [
                level
                for level in supported
                if isinstance(levels, dict)
                and levels.get("supported") is True
                and levels.get(level) == {"supported": True}
            ]
            default, is_default = None, False
        if not _token(model) or model == "auto":
            continue
        if model in models:
            duplicates.add(model)
        efforts = list(
            dict.fromkeys(
                effort
                for effort in efforts
                if isinstance(effort, str)
                and re.fullmatch("[a-z]{1,24}", effort)
                and effort != "auto"
            )
        )
        models[model] = {
            "id": model,
            "label": model,
            "efforts": efforts,
            "is_default": is_default,
            "default_effort": default if default in efforts else None,
        }
    return [item for name, item in models.items() if name not in duplicates]


def _claude_catalog(key):
    # Exact API account and installed CLI, no prompt, no redirect or browser-auth flow.
    entries = []
    cursor = None
    for _ in range(8):
        client = http.client.HTTPSConnection("api.anthropic.com", timeout=6)
        try:
            params = {"limit": 100}
            if cursor:
                params["after_id"] = cursor
            client.request(
                "GET",
                "/v1/models?" + urlencode(params),
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                },
            )
            response = client.getresponse()
            check(response.status == 200, "Check Claude API access and refresh.")
            payload = json.loads(response.read(2**20))
        finally:
            client.close()
        entries.extend(payload["data"])
        if not payload.get("has_more"):
            return entries
        cursor = payload["last_id"]
        check(_token(cursor), UNKNOWN)
    raise AgentError(UNKNOWN)


def _environment(provider, directory):
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper()
        in {
            "SYSTEMROOT",
            "SYSTEMDRIVE",
            "PROGRAMFILES",
            "PROGRAMDATA",
            "WINDIR",
            "COMSPEC",
            "PATHEXT",
            "PATH",
            "LANG",
            "LC_ALL",
        }
    }
    env.update(
        HOME=str(directory),
        USERPROFILE=str(directory),
        LOCALAPPDATA=str(directory),
        APPDATA=str(directory),
        TEMP=str(directory),
        TMPDIR=str(directory),
        TMP=str(directory),
    )
    if provider == "codex":
        home = Path(os.environ.get("BISIM_AGENT_CODEX_HOME", ""))
        check(
            home.is_absolute()
            and home.is_dir()
            and home == home.resolve()
            and not any(
                (home / name).exists()
                for name in (
                    "config.toml",
                    "AGENTS.md",
                    "hooks.json",
                    "AGENTS.override.md",
                )
            ),
            "Use a dedicated Codex login directory without user configuration.",
        )
        env["CODEX_HOME"] = str(home)
    else:
        env.update(
            ANTHROPIC_API_KEY=os.environ["BISIM_AGENT_CLAUDE_KEY"],
            CLAUDE_CONFIG_DIR=str(directory),
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        )
    return env


def _query(binary, arg, directory, env):
    return subprocess.run(
        [binary, arg],
        cwd=directory,
        env=env,
        timeout=8,
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    ).stdout.decode()


def _inspect(provider, directory, row):
    binary = session._executable(provider, directory)
    check(binary, "Install the official agent client on the assigned runner.")
    env = _environment(provider, directory)
    version = re.search(r"\b\d+\.\d+\.\d+\b", _query(binary, "--version", directory, env))
    check(version, "Check the installed client version.")
    row["version"] = version[0]
    if provider == "codex":
        check(
            session._signed_in(binary, provider, directory, env),
            "Sign in with ChatGPT on the dedicated Codex runner.",
        )
        catalog = session._codex_catalog(binary, directory, env, identify=True)
        identity = catalog["identity"]
        models = _models(provider, catalog["data"])
        check(sum(item["is_default"] for item in models) == 1, UNKNOWN)
    else:
        help_text = _query(binary, "--help", directory, env)
        check(
            all(
                option in help_text
                for option in (
                    "--bare",
                    "--strict-mcp-config",
                    "--no-session-persistence",
                    "--tools",
                )
            ),
            "Update Claude Code to enable isolated sessions.",
        )
        levels = re.search(r"--effort [^\n]*\n?\s*\(([a-z, ]+)\)", help_text)
        supported = re.findall("[a-z]+", levels[1]) if levels else []
        key = env["ANTHROPIC_API_KEY"]
        identity = _hash(key)
        models = _models(provider, _claude_catalog(key), supported)
        check(models, "No active Claude Code models were confirmed.")
    # Optional runner constraints can only narrow what the connection advertises.
    allowed = os.getenv(f"BISIM_AGENT_{provider.upper()}_EFFORTS")
    if allowed is not None:
        levels = set(allowed.split(","))
        for item in models:
            item["efforts"] = [v for v in item["efforts"] if v in levels]
            if item["default_effort"] not in levels:
                item["default_effort"] = None
    row.update(state="ready", models=models, reason="")
    return _hash([identity, binary])


def capabilities(refresh=False):
    """Always query the assigned runner. No shared account catalog or stale cache."""
    configured = {
        "codex": ("BISIM_AGENT_CODEX_HOME", "Runner owner's ChatGPT subscription"),
        "claude": ("BISIM_AGENT_CLAUDE_KEY", "Runner owner's Anthropic API account"),
    }
    providers = []
    binding = []
    worker = None
    if any(os.getenv(key) for key, _ in configured.values()):
        try:
            worker = rooms.worker()
        except ERRORS:
            pass
    for provider, (key, billing) in configured.items():
        row = {
            "provider": provider,
            "version": "",
            "billing": billing,
            "models": [],
            "state": "setup",
            "connection": "native" if provider == "codex" else "api",
            "reason": (
                "Connect a dedicated Codex login on the runner."
                if provider == "codex"
                else "Connect a user-owned Claude API account on the runner."
            ),
        }
        providers.append(row)
        if not os.getenv(key):
            continue
        if not worker:
            row.update(state="restricted", reason=rooms.UNAVAILABLE)
            continue
        try:
            with tempfile.TemporaryDirectory() as folder:
                binding.append(_inspect(provider, Path(folder).resolve(), row))
        except AgentError as error:
            row.update(state="restricted", reason=str(error))
        except ERRORS:
            row.update(state="offline", reason="Check the runner connection and refresh.")
    return {
        "schema": "agent-capabilities/v1",
        "catalog_revision": _hash(
            [
                providers,
                binding,
                worker,
                os.getenv("BISIM_AGENT_REQUIRE_TELEMETRY"),
                os.getenv("BISIM_AGENT_CODEX_EFFORTS"),
                os.getenv("BISIM_AGENT_CLAUDE_EFFORTS"),
            ]
        ),
        "refreshed_at": int(time.time()),
        "providers": providers,
    }


def _resolve(settings, catalog):
    check(
        isinstance(settings, dict)
        and set(settings)
        <= {
            *SELECTORS,
            "catalog_revision",
            "roles",
        },
        UNKNOWN,
    )
    revision = catalog["catalog_revision"]
    check(settings.get("catalog_revision", revision) == revision, STALE)
    overrides = settings.get("roles", {})
    check(isinstance(overrides, dict) and set(overrides) <= set(ROLES), UNKNOWN)
    ready = {row["provider"]: row for row in catalog["providers"] if row["state"] == "ready"}
    check(ready, "Connect an authorized agent and isolated runner, then refresh.")
    roles = {}
    for role in ROLES:
        override = overrides.get(role, {})
        check(isinstance(override, dict) and set(override) <= set(SELECTORS), UNKNOWN)
        requested = {key: settings.get(key, "auto") for key in SELECTORS}
        for index, key in enumerate(SELECTORS):
            if key in override and override[key] != requested[key]:
                requested[key] = override[key]
                for dependent in SELECTORS[index + 1 :]:
                    requested[dependent] = "auto"
        check(all(_token(value) for value in requested.values()), UNKNOWN)
        provider = requested["provider"]
        if provider == "auto":
            provider = next(iter(ready))
        check(provider in ready, "The selected provider is unavailable. Refresh connections.")
        row = ready[provider]
        selected = requested["model"]
        model = next(
            (
                item
                for item in row["models"]
                if (item["is_default"] if selected == "auto" else item["id"] == selected)
            ),
            None,
        )
        check(model or (selected == "auto" and provider == "claude"), UNKNOWN)
        effort = requested["effort"]
        if effort == "auto":
            effort = model["default_effort"] if model else None
            check(
                effort or os.getenv(f"BISIM_AGENT_{provider.upper()}_EFFORTS") is None,
                "Choose an explicit model and effort within the runner policy.",
            )
        else:
            check(model and effort in model["efforts"], UNKNOWN)
        roles[role] = {
            "provider": provider,
            "model": model["id"] if model else None,
            "effort": effort,
            "version": row["version"],
            "connection": row["connection"],
            "billing": row["billing"],
            "requested": requested,
        }
    return {"catalog_revision": revision, "roles": roles}


def resolve(settings):
    return _resolve(settings, capabilities(refresh=True))


def _command(binary, setting, directory):
    args = ["-I", str(Path(__file__).with_name("auto_agents_bridge.py").resolve()), str(directory)]
    model, effort = setting["model"], setting["effort"]
    if setting["provider"] == "claude":
        server = {"command": sys.executable, "args": args}
        return [
            binary,
            "--bare",
            "--print",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps({"mcpServers": {"bisim": server}}),
            "--tools",
            "",
            "--allowedTools",
            "mcp__bisim__workspace",
            "--permission-mode",
            "dontAsk",
            *(["--model", model] if model else []),
            *(["--effort", effort] if effort else []),
        ]
    return [
        binary,
        "exec",
        "--ignore-user-config",
        "--ignore-rules",
        "--ephemeral",
        "--skip-git-repo-check",
        "--json",
        *repo_codex.model_flags(model, effort),
        "-c",
        'model_provider="openai"',
        "-c",
        'approval_policy="never"',
        "-c",
        'web_search="disabled"',
        "-c",
        'default_permissions="bisim"',
        "-c",
        'permissions.bisim.filesystem={ ":workspace_roots" = { "." = "read" } }',
        "-c",
        "permissions.bisim.network.enabled=false",
        *(["-c", 'windows.sandbox="mxc"'] if os.name == "nt" else []),
        "-c",
        f"mcp_servers.bisim.command={json.dumps(sys.executable)}",
        "-c",
        f"mcp_servers.bisim.args={json.dumps(args)}",
        "-c",
        "mcp_servers.bisim.required=true",
        "-c",
        'mcp_servers.bisim.default_tools_approval_mode="approve"',
        "--enable",
        "skip_host_skill_discovery",
        *(arg for feature in DISABLED for arg in ("--disable", feature)),
        "-",
    ]


def _telemetry(raw, setting):
    check(len(raw) < 2**22, "Agent telemetry exceeded the safe limit.")
    packets = [json.loads(line) for line in raw.splitlines() if line.strip()]
    event = "turn.completed" if setting["provider"] == "codex" else "result"
    check(
        packets and all(isinstance(packet, dict) for packet in packets),
        "The agent returned no result.",
    )
    result = packets[-1]
    check(
        result.get("type") == event
        and not result.get("is_error")
        and result.get("subtype", "success") == "success",
        "The agent did not finish.",
    )
    observed = {}
    for key in ("model", "effort"):
        values = {p[key] for p in packets if _token(p.get(key))}
        if key == "model" and isinstance(result.get("modelUsage"), dict):
            values.update(name for name in result["modelUsage"] if _token(name))
        check(
            len(values) <= 1 and (not values or not setting[key] or setting[key] in values),
            "The observed agent settings differ from the authorized selection.",
        )
        observed[key] = next(iter(values), None)
        check(
            observed[key] or os.getenv("BISIM_AGENT_REQUIRE_TELEMETRY") != "1",
            "The client did not report the required model and effort evidence.",
        )
    usage = result.get("usage") or {}
    return observed, {
        k: usage[k]
        for k in ("input_tokens", "output_tokens")
        if type(usage.get(k)) is int and 0 <= usage[k] < 2**53
    }


def _run(command, cwd, env, prompt, deadline, cancelled):
    check(not cancelled() and time.monotonic() < deadline, "Agent start cancelled or expired.")
    with subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        data = prompt.encode()
        try:
            while not cancelled() and time.monotonic() < deadline:
                try:
                    raw, _ = proc.communicate(data, timeout=0.25)
                    check(
                        proc.returncode == 0, "Agent session failed. Check the runner connection."
                    )
                    return raw
                except subprocess.TimeoutExpired:
                    data = None
            raise AgentError("Session interrupted. Provider usage may still be charged.")
        finally:
            if proc.poll() is None:
                proc.kill()


def launch(role, resolved, view_dir, *, timeout=300, cancelled=lambda: False):
    """One invocation, no paid retry or context reuse. Caller owns the durable reservation."""
    started = time.monotonic()
    check(role in ROLES and 0 < timeout <= 1800, UNKNOWN)
    try:
        requested = {name: item["requested"] for name, item in resolved["roles"].items()}
        settings = {"catalog_revision": resolved["catalog_revision"], "roles": requested}
        check(resolved == resolve(settings), STALE)
        setting = resolved["roles"][role]
        provider = setting["provider"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            client = root / "client"
            client.mkdir()
            binary = session._executable(provider, root)
            check(binary, STALE)
            command = _command(binary, setting, root)
            env = _environment(provider, client)
            with rooms.workspace(role, Path(view_dir).absolute(), root, timeout) as (prompt, get):
                raw = _run(command, client, env, prompt, started + timeout, cancelled)
                observed, usage = _telemetry(raw, setting)
                calls = len(list(root.glob("call-*")))
                check(calls > 0, "Agent did not access its isolated workspace.")
                check(not cancelled(), "Agent session cancelled.")
                digest = get()
        return {
            "role": role,
            "provider": provider,
            "version": setting["version"],
            "connection": setting["connection"],
            "billing": setting["billing"],
            "requested": setting["requested"],
            "resolved": {"model": setting["model"], "effort": setting["effort"]},
            "observed": observed,
            "usage": usage,
            "tool_calls": calls,
            "tree_digest": digest,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except AgentError:
        raise
    except ERRORS:
        raise AgentError("Check the isolated workspace, client and account connection.") from None
