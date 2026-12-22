"""Provider adapters: capabilities, prepare, start, observe, interrupt, reconcile and close.

Each adapter turns one authorized role setting into one isolated client session whose only
tool is the bisim workspace bridge. Telemetry keeps requested, resolved and reported values
apart. A field the client did not report is ``"unknown"``, never omitted or zero.
"""

import hashlib
import http.client
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

from . import local_accounts, repo_codex, session
from .auto_agents_workspace import AgentError, check

UNKNOWN = "unknown"
CHANGED = "The observed agent settings differ from the authorized selection."
SELECTION = "Unsupported agent selection. Refresh connections and select again."
TOOL = "mcp__bisim__workspace"
DISABLED = repo_codex.DISABLED + (
    "goals",
    "memories",
    "view_image",
    "image_generation",
    "skill_mcp_dependency_install",
)
# Explicit Claude ids for subscription runners whose account refuses the Models API.
# Aliases such as "opus" are never accepted as ids. Runners may narrow or replace this list.
CLAUDE_PINNED = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")
SUBSCRIPTION_FLAGS = (
    "--setting-sources",
    "--strict-mcp-config",
    "--no-session-persistence",
    "--tools",
    "--disable-slash-commands",
    "--permission-mode",
)
API_FLAGS = ("--bare", "--strict-mcp-config", "--no-session-persistence", "--tools")
USAGE = ("input_tokens", "output_tokens", "cached_tokens", "turns", "duration_ms")
RECONCILED = ("sent", "unsent", "unknown")


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _token(value):
    return isinstance(value, str) and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", value)


def _count(value):
    return value if type(value) is int and 0 <= value < 2**53 else UNKNOWN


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


def _base_environment(directory):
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
    return env


def _bridge(directory):
    return [
        "-I",
        str(Path(__file__).with_name("auto_agents_bridge.py").resolve()),
        str(directory),
    ]


def _state_root():
    configured = os.getenv("BISIM_AGENT_STATE")
    root = Path(configured) if configured else Path.home() / ".bisim" / "agent-attempts"
    check(root.is_absolute(), "Use an absolute runner state directory.")
    return root


class Journal:
    """Durable per-attempt dispatch evidence. Event types only, never prompts or output."""

    def __init__(self, attempt):
        check(_token(attempt), SELECTION)
        self.folder = _state_root() / attempt
        self.folder.mkdir(parents=True, exist_ok=True)

    def mark(self, name, **fields):
        path = self.folder / f"{name}.json"
        with path.open("w", encoding="utf8") as stream:
            json.dump({"at": time.time(), **fields}, stream)
            stream.flush()
            os.fsync(stream.fileno())

    def event(self, kind):
        with (self.folder / "events.jsonl").open("a", encoding="utf8") as stream:
            stream.write(json.dumps({"type": kind[:64]}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


@dataclass
class Prepared:
    role: str
    setting: dict
    root: Path
    client: Path
    binary: str
    command: list
    env: dict
    journal: Journal | None = None
    lines: list = field(default_factory=list)


class Adapter:
    provider = ""
    # Events proving the client has reached the provider, not only started locally.
    SENT = frozenset()

    # Discovery -----------------------------------------------------------------------------
    def configured(self):
        raise NotImplementedError

    def describe(self):
        """Static connection row before discovery."""
        raise NotImplementedError

    def capabilities(self, directory, row):
        """Fill ``row`` for the runner account. Return an opaque account binding."""
        raise NotImplementedError

    # One session ---------------------------------------------------------------------------
    def environment(self, directory):
        raise NotImplementedError

    def command(self, binary, setting, directory):
        raise NotImplementedError

    def prepare(self, role, setting, view=None, *, attempt=None):
        root = Path(tempfile.mkdtemp(prefix="bisim-agent-")).resolve()
        try:
            client = root / "client"
            client.mkdir()
            binary = session._executable(self.provider, root)
            check(binary, "Agent settings changed. Refresh connections and select again.")
            journal = Journal(attempt) if attempt else None
            prepared = Prepared(
                role,
                setting,
                root,
                client,
                binary,
                self.command(binary, setting, root),
                self.environment(client),
                journal,
            )
            if journal:
                journal.mark("prepared", provider=self.provider, role=role)
            return prepared
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise

    def start(self, prepared, prompt):
        if prepared.journal:
            # Written before spawning: a crash after this point is never proof of unsent.
            prepared.journal.mark("spawning")
        try:
            proc = subprocess.Popen(
                prepared.command,
                cwd=prepared.client,
                env=prepared.env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            if prepared.journal:
                prepared.journal.mark("spawn_failed")
            raise
        if prepared.journal:
            prepared.journal.mark("spawned", pid=proc.pid)
        try:
            proc.stdin.write(prompt.encode())
            proc.stdin.close()
        except OSError:
            pass
        return proc

    def run(self, prepared, prompt, deadline, cancelled):
        """Stream events until exit, cancellation or deadline. Return raw stdout."""
        check(not cancelled() and time.monotonic() < deadline, "Agent start cancelled or expired.")
        proc = self.start(prepared, prompt)
        lines = queue.Queue()

        def pump():
            size = 0
            for line in proc.stdout:
                size += len(line)
                if size > 2**22:
                    lines.put(None)
                    return
                lines.put(line)
            lines.put(b"")

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        chunks = []
        try:
            while not cancelled() and time.monotonic() < deadline:
                try:
                    line = lines.get(timeout=0.25)
                except queue.Empty:
                    continue
                check(line is not None, "Agent telemetry exceeded the safe limit.")
                if line == b"":
                    proc.wait(timeout=10)
                    check(
                        proc.returncode == 0, "Agent session failed. Check the runner connection."
                    )
                    return b"".join(chunks)
                chunks.append(line)
                if prepared.journal:
                    try:
                        kind = json.loads(line).get("type")
                    except (ValueError, AttributeError):
                        kind = None
                    if isinstance(kind, str):
                        prepared.journal.event(kind)
            raise AgentError("Session interrupted. Provider usage may still be charged.")
        finally:
            if proc.poll() is None:
                self.interrupt(proc)
            reader.join(timeout=5)
            with _suppress():
                proc.stdout.close()
            prepared.lines = chunks

    def interrupt(self, proc):
        """Stop the local client. A request already sent may still be charged."""
        with _suppress():
            proc.terminate()
            proc.wait(timeout=3)
        if proc.poll() is None:
            with _suppress():
                proc.kill()
                proc.wait(timeout=3)

    def observe(self, raw):
        """Normalize the client's event stream. Does not judge it, see ``verify``."""
        raise NotImplementedError

    def reconcile(self, attempt):
        """Decide whether an ambiguous dispatch reached the provider. Never guess unsent."""
        ident = attempt.get("id") if isinstance(attempt, dict) else attempt
        if not _token(ident):
            return UNKNOWN
        try:
            folder = _state_root() / ident
        except AgentError:
            return UNKNOWN
        if not folder.is_dir():
            return UNKNOWN
        events = []
        with _suppress():
            for line in (folder / "events.jsonl").read_text(encoding="utf8").splitlines():
                with _suppress():
                    events.append(json.loads(line)["type"])
        if any(kind in self.SENT for kind in events) or (folder / "completed.json").exists():
            return "sent"
        if (folder / "prepared.json").exists() and not (folder / "spawning.json").exists():
            return "unsent"
        if (folder / "spawn_failed.json").exists() and not (folder / "spawned.json").exists():
            return "unsent"
        return UNKNOWN

    def close(self, prepared, outcome=None):
        if prepared.journal and outcome is not None:
            prepared.journal.mark("completed" if outcome else "ended")
        shutil.rmtree(prepared.root, ignore_errors=True)


class _suppress:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        return kind is not None and issubclass(
            kind, (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)
        )


def _record():
    return {
        "model": UNKNOWN,
        "models": [],
        "effort": UNKNOWN,
        "usage": dict.fromkeys(USAGE, UNKNOWN),
        "cost_usd": UNKNOWN,
        "cost_basis": UNKNOWN,
        "tools": [],
        "available_tools": UNKNOWN,
        "denied": [],
        "status": "incomplete",
    }


def _packets(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf8", "replace")
    check(len(raw) < 2**22, "Agent telemetry exceeded the safe limit.")
    packets = []
    for line in raw.splitlines():
        if line.strip():
            try:
                packet = json.loads(line)
            except ValueError:
                continue
            if isinstance(packet, dict):
                packets.append(packet)
    return packets


def _same_model(authorized, reported):
    # A dated snapshot of the authorized id is the same model, anything else is a substitute.
    return re.fullmatch(re.escape(authorized) + r"(?:-\d{8})?", reported) is not None


def verify(record, setting):
    """Reject unfinished turns, substituted models and contradicted efforts."""
    check(record["status"] != "incomplete", "The agent returned no result.")
    check(record["status"] == "completed", "The agent did not finish.")
    models = set(record["models"])
    check(len(models) <= 1, CHANGED)
    if setting.get("model") and models:
        check(_same_model(setting["model"], next(iter(models))), CHANGED)
    effort = record["effort"]
    check(effort == UNKNOWN or not setting.get("effort") or effort == setting["effort"], CHANGED)
    if os.getenv("BISIM_AGENT_REQUIRE_TELEMETRY") == "1":
        check(
            record["model"] != UNKNOWN and record["effort"] != UNKNOWN,
            "The client did not report the required model and effort evidence.",
        )
    return record


class Codex(Adapter):
    provider = "codex"
    SENT = frozenset({"item.started", "item.updated", "item.completed", "turn.completed"})

    def configured(self):
        return local_accounts.native(self.provider) or local_accounts.managed(self.provider)

    def describe(self):
        return {
            "provider": "codex",
            "version": "",
            "billing": "Runner owner's ChatGPT subscription",
            "models": [],
            "state": "setup",
            "connection": "native",
            "catalog": "app-server",
            "reason": "Connect a dedicated Codex login on the runner.",
        }

    def home(self):
        if local_accounts.native(self.provider):
            return local_accounts.profile(self.provider)
        home = Path(os.getenv("BISIM_AGENT_CODEX_HOME", ""))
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
                    "rules",
                )
            )
            # The client installs its own bundled skills under skills/.system only.
            and all(item.name == ".system" for item in (home / "skills").glob("*")),
            "Use a dedicated Codex login directory without user configuration.",
        )
        return home

    def environment(self, directory):
        env = _base_environment(directory)
        env["CODEX_HOME"] = str(self.home())
        return env

    def capabilities(self, directory, row):
        binary = session._executable("codex", directory)
        check(binary, "Install the official agent client on the assigned runner.")
        env = self.environment(directory)
        version = re.search(r"\b\d+\.\d+\.\d+\b", _query(binary, "--version", directory, env))
        check(version, "Check the installed client version.")
        row["version"] = version[0]
        check(
            session._signed_in(binary, "codex", directory, env),
            "Sign in with ChatGPT."
            if local_accounts.native(self.provider)
            else "Sign in with ChatGPT on the dedicated Codex runner.",
        )
        catalog = session._codex_catalog(binary, directory, env, identify=True)
        models = _models("codex", catalog["data"])
        check(sum(item["is_default"] for item in models) == 1, SELECTION)
        if local_accounts.native(self.provider):
            for item in models:
                name = item["id"]
                if re.fullmatch(r"gpt-[0-9.]+(?:-[a-z]+)*", name):
                    version, *suffix = name[4:].split("-")
                    item["label"] = " ".join(["GPT-" + version, *[s.title() for s in suffix]])
        row["models"] = models
        return _hash([catalog["identity"], binary])

    def command(self, binary, setting, directory):
        model, effort = setting["model"], setting["effort"]
        args = _bridge(directory)
        return [
            binary,
            "exec",
            "--ignore-user-config",
            "--ignore-rules",
            "--ephemeral",
            "--skip-git-repo-check",
            "--json",
            *repo_codex.model_flags(model, effort),
            *ISOLATION,
            *(
                ["-c", "project_doc_max_bytes=0", "--no-subagents"]
                if setting.get("connection") == "local"
                else []
            ),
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

    def observe(self, raw):
        record = _record()
        packets = _packets(raw)
        models, efforts, tools = set(), set(), []
        turns = 0
        for packet in packets:
            kind = packet.get("type")
            for key, bucket in (("model", models), ("effort", efforts)):
                if _token(packet.get(key)):
                    bucket.add(packet[key])
            if kind == "item.completed" and isinstance(packet.get("item"), dict):
                item = packet["item"]
                name = {
                    "command_execution": "shell",
                    "file_change": "apply_patch",
                    "web_search": "web_search",
                }.get(item.get("type"))
                if item.get("type") == "mcp_tool_call":
                    name = f"mcp__{item.get('server')}__{item.get('tool')}"
                if name:
                    tools.append(name)
            elif kind == "turn.completed":
                turns += 1
                usage = packet.get("usage") if isinstance(packet.get("usage"), dict) else {}
                record["usage"].update(
                    input_tokens=_count(usage.get("input_tokens")),
                    output_tokens=_count(usage.get("output_tokens")),
                    cached_tokens=_count(usage.get("cached_input_tokens")),
                )
                record["status"] = "completed"
            elif kind in ("turn.failed", "error"):
                record["status"] = "failed"
        if turns:
            record["usage"]["turns"] = turns
        record.update(
            models=sorted(models),
            model=next(iter(models)) if len(models) == 1 else UNKNOWN,
            effort=next(iter(efforts)) if len(efforts) == 1 else UNKNOWN,
            tools=tools,
        )
        check(len(efforts) <= 1, CHANGED)
        return record


ISOLATION = (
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
)


def _claude_models(entries):
    # A CLI alias and its versioned id may describe the same model. Always pin the id.
    models = {}
    for entry in entries:
        model = entry.get("resolvedModel")
        if not _token(model) or not re.fullmatch(r"claude-[a-z]+(?:-[0-9]+)+", model):
            continue
        default = entry.get("value") == "default"
        if model in models and not default:
            continue
        levels = entry.get("supportedEffortLevels") if entry.get("supportsEffort") is True else []
        if not isinstance(levels, list):
            levels = []
        label = model.removeprefix("claude-").split("-")
        models[model] = {
            "id": model,
            "label": label[0].title() + " " + ".".join(label[1:]),
            "efforts": [e for e in levels if e in ("low", "medium", "high", "xhigh", "max")],
            "is_default": default,
            "default_effort": None,
        }
    return list(models.values())


class Claude(Adapter):
    provider = "claude"
    SENT = frozenset({"assistant", "user", "result", "stream_event"})

    def mode(self):
        if local_accounts.native(self.provider):
            return "local"
        key = local_accounts.api_key()
        token = os.getenv("BISIM_AGENT_CLAUDE_TOKEN")
        check(
            not (key and token),
            "Configure either a Claude API key or a subscription token on the runner.",
        )
        return "subscription" if token else "api"

    def configured(self):
        return local_accounts.selection(self.provider) in (
            "local",
            "api",
        ) or local_accounts.managed(self.provider)

    def describe(self):
        subscription = bool(os.getenv("BISIM_AGENT_CLAUDE_TOKEN"))
        return {
            "provider": "claude",
            "version": "",
            "billing": (
                "Runner owner's Claude subscription"
                if subscription
                else "Runner owner's Anthropic API account"
            ),
            "models": [],
            "state": "setup",
            "connection": "subscription" if subscription else "api",
            "catalog": "api",
            "reason": "Connect a Claude subscription token or API account on the runner.",
        }

    def environment(self, directory):
        env = _base_environment(directory)
        env.update(
            CLAUDE_CONFIG_DIR=str(directory),
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
            DISABLE_AUTOUPDATER="1",
        )
        mode = self.mode()
        if mode == "local":
            env["CLAUDE_CONFIG_DIR"] = str(local_accounts.profile(self.provider))
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
        elif mode == "subscription":
            # Long-lived token from `claude setup-token`. Environment only, never argv.
            env["CLAUDE_CODE_OAUTH_TOKEN"] = os.environ["BISIM_AGENT_CLAUDE_TOKEN"]
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
        else:
            env["ANTHROPIC_API_KEY"] = local_accounts.api_key()
        return env

    def catalog(self, credential, subscription):
        """Active models for this account. Returns (entries, basis) or (None, None)."""
        headers = {"anthropic-version": "2023-06-01"}
        if subscription:
            headers.update(
                {"authorization": f"Bearer {credential}", "anthropic-beta": "oauth-2025-04-20"}
            )
        else:
            headers["x-api-key"] = credential
        entries = []
        cursor = None
        for _ in range(8):
            client = http.client.HTTPSConnection("api.anthropic.com", timeout=6)
            try:
                params = {"limit": 100}
                if cursor:
                    params["after_id"] = cursor
                client.request("GET", "/v1/models?" + urlencode(params), headers=headers)
                response = client.getresponse()
                if response.status != 200:
                    check(subscription, "Check Claude API access and refresh.")
                    return None
                payload = json.loads(response.read(2**20))
            finally:
                client.close()
            entries.extend(payload["data"])
            if not payload.get("has_more"):
                return entries
            cursor = payload["last_id"]
            check(_token(cursor), SELECTION)
        raise AgentError(SELECTION)

    def local_catalog(self, binary, directory, env, row):
        # Request only the native control handshake. No user turn, MCP tools or API request.
        status = subprocess.run(
            [binary, "--setting-sources", "", "auth", "status", "--json"],
            cwd=directory,
            env=session.provider_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=10,
        )
        info = json.loads(status.stdout) if status.returncode == 0 else {}
        check(
            info.get("loggedIn") is True
            and info.get("authMethod") == "claude.ai"
            and info.get("apiProvider") == "firstParty"
            and not info.get("apiKeySource")
            and info.get("email")
            and info.get("subscriptionType"),
            "Sign in to Claude Code with your subscription.",
        )
        request = {
            "type": "control_request",
            "request_id": "catalog",
            "request": {"subtype": "initialize"},
        }
        response = subprocess.run(
            [
                binary,
                "--safe-mode",
                "--print",
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--verbose",
                "--no-session-persistence",
                "--setting-sources",
                "",
                "--strict-mcp-config",
                "--tools",
                "",
            ],
            cwd=directory,
            env=env,
            timeout=18,
            check=False,
            input=(json.dumps(request) + "\n").encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        message = "Refresh or update Claude Code to load subscription models."
        check(response.returncode == 0 and len(response.stdout) <= 2**20, message)
        for line in response.stdout.splitlines():
            packet = json.loads(line)
            reply = packet.get("response", {})
            if packet.get("type") != "control_response" or reply.get("request_id") != "catalog":
                continue
            result = reply["response"]
            account = result.get("account") or {}
            check(
                account.get("subscriptionType")
                and not account.get("apiKeySource")
                and account.get("apiProvider") == "firstParty",
                "Check your Claude subscription.",
            )
            row["models"] = _claude_models(result["models"])
            check(row["models"], message)
            return _hash(
                [info["email"], info.get("orgId"), account.get("subscriptionType"), binary]
            )
        raise AgentError(message)

    def pinned(self, binary, supported):
        """Explicit ids the installed CLI ships with. Never aliases."""
        configured = os.getenv("BISIM_AGENT_CLAUDE_MODELS")
        names = configured.split(",") if configured else CLAUDE_PINNED
        names = [n for n in names if _token(n) and n.startswith("claude-")]
        check(names, "Pin explicit Claude model ids on the runner.")
        content = Path(binary).read_bytes()
        return [
            {
                "id": name,
                "label": name,
                "efforts": list(supported),
                "is_default": False,
                "default_effort": None,
            }
            for name in dict.fromkeys(names)
            if name.encode() in content
        ]

    def capabilities(self, directory, row):
        mode = self.mode()
        binary = session._executable("claude", directory)
        check(binary, "Install the official agent client on the assigned runner.")
        env = self.environment(directory)
        version = re.search(r"\b\d+\.\d+\.\d+\b", _query(binary, "--version", directory, env))
        check(version, "Check the installed client version.")
        row["version"] = version[0]
        if mode == "local":
            return self.local_catalog(binary, directory, env, row)
        help_text = _query(binary, "--help", directory, env)
        check(
            all(
                option in help_text
                for option in (SUBSCRIPTION_FLAGS if mode == "subscription" else API_FLAGS)
            ),
            "Update Claude Code to enable isolated sessions.",
        )
        levels = re.search(r"--effort [^\n]*\n?\s*\(([a-z, ]+)\)", help_text)
        supported = re.findall("[a-z]+", levels[1]) if levels else []
        if mode == "subscription":
            credential = env["CLAUDE_CODE_OAUTH_TOKEN"]
            entries = self.catalog(credential, True)
            if entries is None:
                row["catalog"] = "cli"
                models = self.pinned(binary, supported)
            else:
                models = _models("claude", entries, supported)
        else:
            credential = env["ANTHROPIC_API_KEY"]
            models = _models("claude", self.catalog(credential, False), supported)
        check(models, "No active Claude Code models were confirmed.")
        row["models"] = models
        return _hash([_hash(credential), binary])

    def command(self, binary, setting, directory):
        model, effort = setting["model"], setting["effort"]
        server = {"command": sys.executable, "args": _bridge(directory)}
        subscription = setting.get("connection") in ("subscription", "local")
        return [
            binary,
            *(() if subscription else ("--bare",)),
            "--print",
            "--output-format",
            "stream-json",
            "--verbose",
            "--no-session-persistence",
            # --bare never reads OAuth. Subscription mode rebuilds its isolation explicitly.
            *(
                (
                    "--setting-sources",
                    "",
                    "--disable-slash-commands",
                    "--settings",
                    json.dumps({"disableAllHooks": True}),
                )
                if subscription
                else ()
            ),
            *(
                [
                    "--system-prompt",
                    "Use only the Bisim workspace tool to complete the assigned role.",
                ]
                if setting.get("connection") == "local"
                else []
            ),
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps({"mcpServers": {"bisim": server}}),
            "--tools",
            "",
            "--allowedTools",
            TOOL,
            "--permission-mode",
            "dontAsk",
            *(["--model", model] if model else []),
            *(["--effort", effort] if effort else []),
        ]

    def observe(self, raw):
        record = _record()
        packets = _packets(raw)
        models, efforts, tools = set(), set(), []
        result = None
        for packet in packets:
            kind = packet.get("type")
            if _token(packet.get("effort")):
                efforts.add(packet["effort"])
            if kind == "system" and packet.get("subtype") == "init":
                if _token(packet.get("model")):
                    models.add(packet["model"])
                if isinstance(packet.get("tools"), list):
                    record["available_tools"] = [t for t in packet["tools"] if isinstance(t, str)]
            elif kind == "assistant" and isinstance(packet.get("message"), dict):
                message = packet["message"]
                if _token(message.get("model")):
                    models.add(message["model"])
                for block in message.get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tools.append(str(block.get("name"))[:96])
            elif kind == "result":
                result = packet
        if result is not None:
            record["status"] = (
                "completed"
                if not result.get("is_error") and result.get("subtype", "success") == "success"
                else "failed"
            )
            if isinstance(result.get("modelUsage"), dict):
                models.update(name for name in result["modelUsage"] if _token(name))
            usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
            cached = [
                _count(usage.get(k))
                for k in ("cache_read_input_tokens", "cache_creation_input_tokens")
                if k in usage
            ]
            record["usage"].update(
                input_tokens=_count(usage.get("input_tokens")),
                output_tokens=_count(usage.get("output_tokens")),
                cached_tokens=(sum(cached) if cached and UNKNOWN not in cached else UNKNOWN),
                turns=_count(result.get("num_turns")),
                duration_ms=_count(result.get("duration_ms")),
            )
            cost = result.get("total_cost_usd")
            if type(cost) in (int, float) and 0 <= cost < 1e6:
                # Exact decimal text: records are hashed canonically and admit no floats.
                record["cost_usd"] = f"{cost:.6f}"
                record["cost_basis"] = "client_estimate"
            denials = result.get("permission_denials")
            if isinstance(denials, list):
                record["denied"] = [
                    str(d.get("tool_name"))[:96] for d in denials if isinstance(d, dict)
                ]
        record.update(
            models=sorted(models),
            model=next(iter(models)) if len(models) == 1 else UNKNOWN,
            effort=next(iter(efforts)) if len(efforts) == 1 else UNKNOWN,
            tools=tools,
        )
        check(len(efforts) <= 1, CHANGED)
        return record


ADAPTERS = {"codex": Codex(), "claude": Claude()}


def adapter(provider):
    check(provider in ADAPTERS, SELECTION)
    return ADAPTERS[provider]


def handoff(source, destination, files, *, goal):
    """File-only transfer: copy named collected files into a fresh view. Nothing else moves."""
    source, destination = Path(source), Path(destination)
    check(not destination.exists() or not any(destination.iterdir()), SELECTION)
    (destination / "job").mkdir(parents=True, exist_ok=True)
    (destination / "job/goal.md").write_text(goal, encoding="utf8")
    for name in files:
        check(isinstance(name, str) and name.startswith("work/project/"), SELECTION)
        origin = (source / name).resolve()
        check(origin.is_relative_to(source.resolve()) and origin.is_file(), SELECTION)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(origin.read_bytes())
    return destination


# Codex App Server qualification ----------------------------------------------------------------

APP_REQUESTS = ("initialize", "model/list", "thread/start", "turn/start", "turn/interrupt")


def app_server_schema(binary, directory, env):
    """Generate the protocol schema from the installed binary and confirm the methods we use."""
    out = Path(directory) / "schema"
    subprocess.run(
        [binary, "app-server", "generate-json-schema", "--out", str(out)],
        cwd=directory,
        env=env,
        timeout=30,
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )

    def methods(name):
        document = json.loads((out / name).read_bytes())
        return {
            value
            for variant in document.get("oneOf", [])
            for value in variant.get("properties", {}).get("method", {}).get("enum", [])
        }

    requests, notes = methods("ClientRequest.json"), methods("ServerNotification.json")
    check(
        set(APP_REQUESTS) <= requests and "turn/completed" in notes,
        "Update Codex to a qualified App Server protocol.",
    )
    params = {}
    for name in ("ThreadStartParams", "TurnStartParams", "TurnInterruptParams"):
        document = json.loads((out / "v2" / f"{name}.json").read_bytes())
        params[name] = set(document.get("properties", {}))
    return {"requests": sorted(requests), "notifications": sorted(notes), "params": params}


class AppServer:
    """Minimal JSON-RPC client over stdio for one isolated App Server process."""

    def __init__(self, binary, directory, env):
        self.proc = subprocess.Popen(
            [binary, "app-server", *ISOLATION],
            cwd=directory,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.inbox = queue.Queue()
        self.notes = []
        self.index = 0
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            if len(line) > 2**20:
                break
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def send(self, **item):
        self.proc.stdin.write((json.dumps(item) + "\n").encode())
        self.proc.stdin.flush()

    def _next(self, deadline):
        remaining = deadline - time.monotonic()
        check(remaining > 0, "Codex App Server did not answer in time.")
        try:
            message = self.inbox.get(timeout=remaining)
        except queue.Empty:
            raise AgentError("Codex App Server did not answer in time.") from None
        check(message is not None, "Codex App Server closed unexpectedly.")
        return message

    def request(self, method, timeout=20, **params):
        self.index += 1
        ident = self.index
        self.send(id=ident, method=method, params=params)
        deadline = time.monotonic() + timeout
        while True:
            message = self._next(deadline)
            if not isinstance(message, dict):
                continue
            if message.get("id") == ident and "method" not in message:
                check("error" not in message, f"Codex App Server refused {method}.")
                return message.get("result")
            if "method" in message:
                if "id" in message:
                    # Never approve anything on behalf of the runner.
                    self.send(id=message["id"], error={"code": -32601, "message": "Denied"})
                else:
                    self.notes.append(message)

    def wait(self, method, match, timeout=60):
        for note in self.notes:
            if note.get("method") == method and match(note.get("params") or {}):
                return note["params"]
        deadline = time.monotonic() + timeout
        while True:
            message = self._next(deadline)
            if isinstance(message, dict) and "method" in message:
                if "id" in message:
                    self.send(id=message["id"], error={"code": -32601, "message": "Denied"})
                    continue
                self.notes.append(message)
                if message["method"] == method and match(message.get("params") or {}):
                    return message["params"]

    def close(self):
        with _suppress():
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        with _suppress():
            self.proc.stdout.close()


def qualify_app_server(binary, directory, env, *, model, effort, roles=("analyst", "author")):
    """Schema, initialize, paginated catalog, fresh thread per role, interrupt to completion."""
    directory = Path(directory)
    schema = app_server_schema(binary, directory, env)
    catalog = session._codex_catalog(binary, directory, env)
    models = _models("codex", catalog["data"])
    check(any(item["id"] == model and effort in item["efforts"] for item in models), SELECTION)
    report = {"schema": schema, "models": [item["id"] for item in models], "roles": {}}
    server = AppServer(binary, directory, env)
    try:
        check(
            server.request("initialize", clientInfo={"name": "bisim", "version": "1"}),
            "Codex App Server did not initialize.",
        )
        server.send(method="initialized", params={})
        threads = set()
        for role in roles:
            cwd = directory / f"role-{role}"
            cwd.mkdir()
            started = server.request(
                "thread/start",
                model=model,
                cwd=str(cwd),
                ephemeral=True,
                approvalPolicy="never",
                sandbox="read-only",
            )
            thread = started["thread"]["id"]
            check(thread not in threads, "Codex reused a thread across roles.")
            threads.add(thread)
            turn = server.request(
                "turn/start",
                threadId=thread,
                effort=effort,
                input=[{"type": "text", "text": "Reply with the single word ready."}],
            )["turn"]["id"]
            server.request("turn/interrupt", threadId=thread, turnId=turn)
            done = server.wait(
                "turn/completed",
                lambda p, t=turn: isinstance(p.get("turn"), dict) and p["turn"].get("id") == t,
            )
            report["roles"][role] = {
                "thread_fresh": True,
                "model": started.get("model"),
                "effort": started.get("reasoningEffort"),
                "status": done["turn"].get("status"),
            }
            check(
                done["turn"].get("status") in ("interrupted", "completed"),
                "Codex did not complete the interrupted turn.",
            )
    finally:
        server.close()
    return report
