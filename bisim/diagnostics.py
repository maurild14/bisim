"""Probe only Bisim's known local executable. Never execute a project-supplied command."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .connections import Access
from .installation import present
from .source import ConfigurationError


def _run(command, root, data=b""):
    try:
        return subprocess.run(
            command, input=data, capture_output=True, check=True, timeout=20, cwd=root
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


def diagnose(root: Path, client: str) -> dict:
    binary = shutil.which(client)
    version = None
    if binary and not Path(binary).resolve().is_relative_to(root):
        output = _run([binary, "--version"], root)
        match = re.search(rb"\b[0-9]+\.[0-9]+\.[0-9]+\b", output)
        if match:
            version = match[0].decode()
    local = present(root, client, "mcp", False)
    shared = client == "claude" and not local and present(root, client, "mcp", True)
    report = {
        "client": client,
        "client_version": version,
        "engine": __version__,
        "skill_installed": present(root, client, "skill", False),
        "registered": local or shared,
        "scope": "shared project" if shared else "project",
        "status": "absent",
        "tools": [],
        "verified_call": False,
        "probe": "local stdio",
    }
    if not report["registered"]:
        return report
    try:
        Access(root, client)
    except ConfigurationError:
        return {**report, "status": "awaiting_approval"}
    launcher = shutil.which("bisim")
    if not launcher or not Path(launcher).resolve().is_relative_to(Path(sys.executable).parent):
        return {**report, "status": "check_installation"}
    report["status"] = "unavailable"
    frames = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "clientInfo": {"name": "bisim-doctor", "version": __version__},
                "capabilities": {},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "get_capabilities", "arguments": {}}},
    ]
    data = b"".join((json.dumps({"jsonrpc": "2.0", **frame}) + "\n").encode() for frame in frames)
    output = _run([launcher, "mcp", "--client", client, "--engine", __version__], root, data)
    if len(output) > 3 * 16384 + 3:
        return report
    try:
        from .bridge import TOOLS

        responses = {
            item["id"]: item.get("result", {}) for item in map(json.loads, output.splitlines())
        }
        if responses[1]["serverInfo"]["version"] != __version__:
            return report
        report["status"] = "connected_without_tools"
        tools = sorted(t["name"] for t in responses[2]["tools"] if t["name"] in TOOLS)
        if tools:
            report.update(status="unverified", tools=tools)
            call = responses[3]["structuredContent"]
            if (
                call["engine"] == __version__
                and call["client"] == client
                and sorted(call["permissions"]) == tools
            ):
                report.update(
                    status="operational", verified_call=True, worker_ready=call["worker_ready"]
                )
    except (KeyError, TypeError, ValueError, ImportError):
        pass
    return report
