"""Session-only connections for the authenticated loopback repository viewer."""

import os
import re
import subprocess
import tempfile
import threading
import weakref
from pathlib import Path

from . import auto_providers as providers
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


def login(binary, home):
    env = providers._base_environment(home)
    env["CODEX_HOME"] = str(home)
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if key in os.environ:
            env[key] = os.environ[key]
    try:
        subprocess.run(
            [binary, "login"],
            cwd=home,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        raise AgentError("ChatGPT sign-in did not finish. Try again.") from None


class LoginHome:
    """Retain the directory until all authorized job snapshots release it."""

    def __init__(self, binary):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(folder.name).resolve()
        cleanup = weakref.finalize(self, folder.cleanup)
        try:
            login(binary, self.path)
        except Exception:
            cleanup()
            raise


class Accounts:
    """One viewer owns its credentials. Jobs inherit a snapshot, never a new login."""

    def __init__(self):
        self.lock = threading.Lock()
        self.values = {}
        self.closed = False

    def close(self):
        self.closed = True
        self.values = {}

    def request(self, repository, data):
        values = self.values.copy()
        token = providers.local_accounts.set(values)
        try:
            result = repository.automatic(data)
            if data.get("action") == "capabilities":
                for row in result["providers"]:
                    provider = row["provider"]
                    if NAMES[provider] in values:
                        row["local"] = "disconnect"
                    elif row["state"] == "setup":
                        row["local"] = "connect"
            return result
        finally:
            providers.local_accounts.reset(token)

    def change(self, data):
        check(set(data) == {"provider", "action"}, "Invalid connection request.")
        provider, action = data["provider"], data["action"]
        check(provider in NAMES and action in ("connect", "disconnect"), "Invalid connection.")
        check(self.lock.acquire(blocking=False), "Finish the open connection first.")
        try:
            check(not self.closed, "Viewer closed.")
            name = NAMES[provider]
            if action == "disconnect":
                check(name in self.values, "Refresh connections.")
                self.values = {k: v for k, v in self.values.items() if k != name}
                return {"changed": True}
            check(
                name not in self.values and not providers.adapter(provider).configured(),
                "Refresh connections.",
            )
            binary = session._executable(provider, Path.cwd().resolve())
            check(binary, "Install the official agent client on this device.")
            if provider == "codex":
                value = LoginHome(binary)
            else:
                value = ask_key()
                if not value:
                    return {"changed": False}
                value = value.strip()
                check(
                    re.fullmatch(r"sk-ant-api[A-Za-z0-9_-]{20,500}", value),
                    "Enter an Anthropic API key from Claude Console.",
                )
            check(not self.closed, "Viewer closed.")
            self.values = {**self.values, name: value}
            return {"changed": True}
        finally:
            self.lock.release()
