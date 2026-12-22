"""Session-only connections for the authenticated loopback repository viewer."""

import hmac
import os
import re
import secrets
import subprocess
import tempfile
import threading
from contextvars import ContextVar
from pathlib import Path

from . import session
from .auto_agents_workspace import AgentError, check

NAMES = {"codex": "BISIM_AGENT_CODEX_HOME", "claude": "BISIM_AGENT_CLAUDE_KEY"}


def ask_key():
    # A native masked entry keeps secrets out of HTTP, web storage and browser traces.
    try:
        import tkinter
        from tkinter.simpledialog import askstring

        window = tkinter.Tk()
        try:
            window.withdraw()
            window.attributes("-topmost", True)
            return askstring(
                "Bisim · Claude Code",
                "Anthropic API key for this viewer session",
                parent=window,
                show="*",
            )
        finally:
            window.destroy()
    except Exception:  # noqa: BLE001 - never forward desktop diagnostics
        raise AgentError("Open Bisim on a desktop with Tk installed.") from None


# A snapshot belongs to one authenticated viewer request and its background job.
# Absent outside the local viewer, including managed, relay and CLI jobs.
_current = ContextVar("viewer_accounts", default=None)


def binding(signature):
    # Keep account fingerprints unlinkable across viewer launches and out of public reports.
    return hmac.digest(_current.get()["salt"], signature.encode(), "sha256").hex()


def managed(provider):
    return bool(
        os.getenv(NAMES[provider])
        or (provider == "claude" and os.getenv("BISIM_AGENT_CLAUDE_TOKEN"))
    )


def selection(provider):
    values = _current.get()
    if values is None or managed(provider):
        return None
    return values.get(provider, "local")


def native(provider):
    return selection(provider) == "local"


def api_key():
    return (_current.get() or {}).get("key") or os.getenv(NAMES["claude"])


def profile(provider):
    variable = "CODEX_HOME" if provider == "codex" else "CLAUDE_CONFIG_DIR"
    path = Path(os.getenv(variable) or Path.home() / ("." + provider))
    check(path.is_absolute(), "Use an absolute client profile directory.")
    return path.resolve()


def login(provider, binary, directory):
    # Only the official client handles browser authentication and session storage.
    command = ["login"] if provider == "codex" else ["auth", "login", "--claudeai"]
    try:
        subprocess.run(
            [binary, *command],
            cwd=directory,
            env=session.provider_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        raise AgentError("Sign-in did not finish. Sign in through the CLI and refresh.") from None


class Accounts:
    def __init__(self):
        self.lock = threading.Lock()
        self.values = {"salt": secrets.token_bytes(32)}
        self.closed = False

    def close(self):
        self.closed = True
        self.values = {}

    def request(self, repository, data):
        check(not self.closed, "Viewer closed.")
        token = _current.set(self.values)
        try:
            result = repository.automatic(data)
            if data.get("action") == "capabilities":
                for row in result["providers"]:
                    row.pop("_binding", None)
                    mode = selection(row["provider"])
                    if mode == "off":
                        row.update(local="enable", connection="local", reason="")
                    elif mode:
                        row["local"] = "disconnect" if mode == "api" or row["models"] else "connect"
            return result
        finally:
            _current.reset(token)

    def change(self, data):
        check(set(data) == {"provider", "action"}, "Invalid connection request.")
        provider, action = data["provider"], data["action"]
        check(provider in NAMES and not managed(provider), "Refresh connections.")
        check(
            action in ("connect", "disconnect", "enable")
            or (action == "api" and provider == "claude"),
            "Invalid connection.",
        )
        check(self.lock.acquire(blocking=False), "Finish the open connection first.")
        try:
            check(not self.closed, "Viewer closed.")
            values = self.values.copy()
            if provider == "claude":
                values.pop("key", None)
            if action == "api":
                value = ask_key()
                if not value:
                    return {"changed": False}
                value = value.strip()
                check(
                    re.fullmatch(r"sk-ant-api[A-Za-z0-9_-]{20,500}", value),
                    "Enter an Anthropic API key from Claude Console.",
                )
                values["key"] = value
                values[provider] = "api"
            elif action == "disconnect":
                values[provider] = "off"
            else:
                if action == "connect":
                    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                        binary = session._executable(provider, Path.cwd().resolve())
                        check(binary, "Install the official agent client on this device.")
                        login(provider, binary, Path(folder).resolve())
                values[provider] = "local"
            check(not self.closed, "Viewer closed.")
            self.values = values
            return {"changed": True}
        finally:
            self.lock.release()
