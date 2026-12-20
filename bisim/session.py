"""Open an ordinary interactive client after the user authorizes a project handoff."""

import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from threading import Thread, Timer

from .source import ConfigurationError
from .workload_env import is_proxy

# Leave authentication and project configuration in the installed client. Pass
# desktop and shell essentials, never inherited API credentials or endpoint overrides.
_ENV = {
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "HOMEDRIVE",
    "HOMEPATH",
    "PATH",
    "PATHEXT",
    "COMSPEC",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "TEMP",
    "TMP",
    "TMPDIR",
    "SHELL",
    "USER",
    "USERNAME",
    "LANG",
    "LC_ALL",
    "TERM",
    "COLORTERM",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "VIRTUAL_ENV",
    "BISIM_STATE_HOME",
    "CODEX_HOME",
    "CLAUDE_CONFIG_DIR",
}
_WINDOWS = sys.platform == "win32"


def provider_env(drop=()):
    """Allowlisted client environment. A provider keeps only its own signed-in profile."""
    return {
        k: v
        for k, v in os.environ.items()
        if k.upper() in _ENV and k.upper() not in drop and not is_proxy(k)
    }


def _executable(name: str, root: Path) -> str | None:
    # Never search cwd, invoke a .cmd shim, or launch a client from the checkout.
    for entry in os.get_exec_path():
        folder = Path(entry)
        if not folder.is_absolute():
            continue
        candidates = [folder / (name + ".exe" if _WINDOWS else name)]
        if _WINDOWS and name == "codex":
            # npm ships a native executable behind its PowerShell and .cmd shims.
            npm = folder / "node_modules/@openai/codex/node_modules/@openai"
            candidates.extend(npm.glob("codex-win32-*/vendor/*/bin/codex.exe"))
        for file in candidates:
            if (
                file.is_file()
                and os.access(file, os.X_OK)
                and not file.resolve().is_relative_to(root)
            ):
                return str(file)
    return None


def _signed_in(binary, provider, root, env):
    command = ["login", "status"] if provider == "codex" else ["auth", "status", "--json"]
    status = subprocess.run(
        [binary, *command],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=10,
    )
    # Status may include personal identifiers. Never print it or record it in history.
    if status.returncode:
        return False
    if provider == "codex":
        return (status.stdout + status.stderr).strip() == b"Logged in using ChatGPT"
    fields = json.loads(status.stdout)
    return (
        isinstance(fields, dict)
        and fields.get("loggedIn") is True
        and fields.get("authMethod") == "claude.ai"
        and fields.get("apiProvider", "firstParty") == "firstParty"
    )


def _model_flags(result):
    models = result.get("data") if isinstance(result, dict) else None
    for item in models if isinstance(models, list) else []:
        if not isinstance(item, dict) or item.get("isDefault") is not True:
            continue
        model = item.get("model")
        if not isinstance(model, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", model
        ):
            continue
        flags = ["--model", model]
        effort = item.get("defaultReasoningEffort")
        if effort in ("minimal", "low", "medium", "high", "xhigh"):
            flags += ["-c", f"model_reasoning_effort='{effort}'"]
        return flags
    raise ConfigurationError("No default Codex model available for this account.")


def _codex_default(binary, root, env, permission=nullcontext):
    """Ask the native client for its signed-in default without creating a conversation."""
    return _model_flags(_codex_catalog(binary, root, env, permission))


def _codex_catalog(binary, root, env, permission=nullcontext, *, identify=False):
    """Bound native discovery. Do not create threads, emit account details or submit tasks."""
    command = [binary, "app-server", "-c", "model_provider='openai'"]
    # Stop can revoke the attempt during login. Hold the lock only for spawning.
    with permission():
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    with process as client:
        timer = Timer(6, client.kill)
        timer.start()

        def send(**item):
            client.stdin.write((json.dumps(item) + "\n").encode())
            client.stdin.flush()

        def request(index, method, **params):
            send(id=index, method=method, params=params)
            for line in client.stdout:
                if len(line) > 2**20:
                    raise ConfigurationError("Oversized model catalog.")
                result = json.loads(line)
                if isinstance(result, dict) and result.get("id") == index:
                    return result.get("result")
            return None

        try:
            if not request(1, "initialize", clientInfo={"name": "bisim", "version": "1"}):
                raise ConfigurationError("Codex model lookup unavailable.")
            send(method="initialized", params={})
            cursor = None
            seen = set()
            models = []
            for index in range(2, 18):
                page = request(index, "model/list", **({"cursor": cursor} if cursor else {}))
                if not isinstance(page, dict) or not isinstance(page.get("data"), list):
                    break
                models.extend(page["data"])
                cursor = page.get("nextCursor")
                if cursor is None:
                    result = {"data": models}
                    if identify:
                        info = request(18, "account/read")
                        account = info.get("account") if isinstance(info, dict) else None
                        if not (
                            isinstance(account, dict)
                            and account.get("type") == "chatgpt"
                            and account.get("email")
                        ):
                            break
                        result["identity"] = hashlib.sha256(
                            json.dumps(account, sort_keys=True).encode()
                        ).hexdigest()
                    return result
                if not isinstance(cursor, str) or not cursor or cursor in seen:
                    break
                seen.add(cursor)
            raise ConfigurationError("Codex model lookup unavailable.")
        finally:
            try:
                client.stdin.close()
                client.wait()
            finally:
                timer.cancel()


def _terminal(root, env):
    if _WINDOWS:
        return [], {"creationflags": subprocess.CREATE_NEW_CONSOLE}
    if sys.platform == "linux" and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        for name, flags in [
            ("gnome-terminal", ["--wait", "--"]),
            ("konsole", ["--separate", "-e"]),
            ("xterm", ["-e"]),
        ]:
            binary = _executable(name, root)
            if binary:
                return [binary, *flags], {"start_new_session": True}
    raise ConfigurationError("No supported desktop terminal is available. Copy the task instead.")


def _windows_tab(root, provider, env, command):
    # Windows Terminal reparses double quotes and treats semicolons as
    # extra subcommands. Fall back to a plain console for either.
    if not _WINDOWS or "LOCALAPPDATA" not in env:
        return []
    alias = Path(env["LOCALAPPDATA"]) / "Microsoft/WindowsApps/wt.exe"
    if (
        not alias.is_absolute()
        or not alias.is_file()
        or alias.resolve().is_relative_to(root)
        or any(";" in part or '"' in part for part in [str(root), *command])
    ):
        return []
    title = "Codex" if provider == "codex" else "Claude Code"
    return [
        str(alias),
        "-w",
        "new",
        "new-tab",
        "--title",
        f"Bisim – {title} repair",
        "--suppressApplicationTitle",
        "--startingDirectory",
        str(root),
        "--",
    ]


def proposal_config(root, run, flow, attempt):
    """Configure a single stdio server for this invocation only. No shell or saved config."""
    if flow not in ("wholesale", "retail") or not all(
        re.fullmatch(r"[a-f0-9]{32}", value) for value in (run, attempt)
    ):
        raise ConfigurationError("Invalid proposal scope.")
    args = ["-I", "-m", "bisim", "proposal", run, flow, attempt, "--mcp"]

    # TOML literal strings keep Windows paths intact through wt.exe's second
    # argument parse. Other strings still work in a directly opened console.
    def literal(value):
        if isinstance(value, list):
            return "[" + ", ".join(literal(part) for part in value) + "]"
        if "'" in value or not value.isprintable():
            return json.dumps(value, ensure_ascii=False)
        return "'" + value + "'"

    config = {
        "command": sys.executable,
        "args": args,
        "cwd": str(root),
        "env_vars": ["BISIM_STATE_HOME", "LOCALAPPDATA", "XDG_STATE_HOME"],
    }
    parts = [f"{k}={literal(v)}" for k, v in config.items()]
    return "mcp_servers.bisim_repair={" + ", ".join(parts) + "}"


def launch_session(
    root: Path,
    provider: str,
    prompt: str,
    *,
    proposal=None,
    permission=nullcontext,
    application=None,
    repository_task=None,
) -> None:
    """Hand one server-generated task to a visible client. The user controls its lifetime."""
    if provider not in ("codex", "claude") or not prompt.strip() or prompt.lstrip().startswith("-"):
        raise ConfigurationError("Invalid session request.")
    try:
        root = root.resolve(strict=True)
        binary = _executable(provider, root)
        if not binary:
            raise ConfigurationError("Install the selected client outside the project.")
        env = provider_env()
        if repository_task:
            if not re.fullmatch("[0-9a-f]{32}", repository_task) or any(root.iterdir()):
                raise ConfigurationError("Expected an empty repository author workspace.")
            env["BISIM_REPO_TASK"] = repository_task
        if application:
            directory, namespace = application
            if not re.fullmatch(r"[a-f0-9]{64}", namespace) or any(directory.iterdir()):
                raise ConfigurationError("Expected an empty application workspace.")
            root = directory.resolve(strict=True)
            env["BISIM_APPLICATION_NAMESPACE"] = namespace
        if _WINDOWS and env.get("TERM") == "dumb":
            # The interactive console has its own capabilities, unlike a piped viewer.
            del env["TERM"]
        # An absolute invocation of the viewer can run outside an activated venv.
        scripts = Path(sys.executable).parent
        if (scripts / ("bisim.exe" if _WINDOWS else "bisim")).is_file():
            env["PATH"] = str(scripts) + os.pathsep + env.get("PATH", "")
        terminal, options = _terminal(root, env)
        if not _signed_in(binary, provider, root, env):
            raise ConfigurationError("Sign in with ChatGPT or Claude.ai in the selected client.")
        # Use the built-in provider for this launch even if Codex has a custom default.
        flags = []
        if provider == "codex":
            flags.extend(["-c", "model_provider='openai'"])
            flags.extend(_codex_default(binary, root, env, permission))
            flags.extend(["--sandbox", "read-only", "--ask-for-approval", "on-request"])
            if proposal:
                flags.extend(["-c", proposal_config(root, *proposal)])
        command = [binary, *flags, prompt]
        tab = _windows_tab(root, provider, env, command)
        # A login check can take seconds. Serialize the actual launch with Stop.
        with permission():
            if tab:
                process = subprocess.Popen([*tab, *command], cwd=root, env=env)
            else:
                process = subprocess.Popen([*terminal, *command], cwd=root, env=env, **options)
        try:
            if process.wait(timeout=0.25) == 0 and tab:
                return  # wt hands off the window and exits.
        except subprocess.TimeoutExpired:
            Thread(target=process.wait, daemon=True).start()
            return
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    raise ConfigurationError("Could not open the selected client. Copy the task instead.")
