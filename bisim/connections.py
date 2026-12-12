"""Project installation receipts and revocable, account-local MCP grants."""

import re
import secrets
import shutil
from pathlib import Path

from . import __version__
from .project import defaults, private_directory, read_settings, save_settings
from .source import ConfigurationError

CLIENTS = ("codex", "claude")
DENIED = "Project access denied. Review the connection and pinned revisions."


def _record(root: Path, client: str, method: str) -> Path:
    if client not in CLIENTS or method not in ("mcp", "skill"):
        raise ConfigurationError("Unknown connection target.")
    return private_directory(root, create=False) / f"{client}-{method}.json"


def _receipt(path: Path) -> dict:
    return read_settings(path) if path.exists() or path.is_symlink() else {}


def revoke(root: Path, client: str, *, confirm: bool) -> dict:
    path = _record(root, client, "mcp")
    current = _receipt(path)
    if confirm and current.get("grant"):
        save_settings(path, {**current, "grant": None})
    return {"client": client, "action": "revoke", "confirmed": confirm}


def configure(
    root: Path,
    client: str,
    method: str,
    *,
    shared: bool = False,
    remove: bool = False,
    confirm: bool = False,
    read_only: bool = False,
) -> dict:
    from .installation import plan_change, skill_digest

    path = _record(root, client, method)
    receipt = _receipt(path)
    if shared and (client, method) != ("claude", "mcp"):
        raise ConfigurationError("Shared scope requires Claude Code MCP.")
    if read_only and (method != "mcp" or remove):
        raise ConfigurationError("Read-only scope applies to MCP installation.")
    if receipt and shared != receipt["shared"]:
        raise ConfigurationError(
            "Different registration scope. Disconnect the existing scope first."
        )
    owned = receipt.get("owned", False)
    if remove and confirm and method == "mcp":
        # A manual edit can prevent file removal. Still cut off every open pipe.
        revoke(root, client, confirm=True)
    change = plan_change(root, client, method, shared, remove, owned, receipt.get("digest"))
    report = {
        "client": client,
        "client_found": bool(shutil.which(client)),
        "method": method,
        "scope": "shared project" if shared else "project",
        "target": change.target,
        "action": change.action,
        "confirmed": confirm,
    }
    record = {"owned": owned or change.action == "install", "shared": shared}
    if method == "skill":
        record["digest"] = skill_digest()
    if method == "mcp":
        report["command"] = ["bisim", "mcp", "--client", client, "--engine", __version__]
        prior = receipt.get("grant") or {}
        report["access_change"] = "revoke" if prior else "unchanged"
        if not remove:
            profile = defaults(path.parent)
            pinned = all(
                re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", profile[k] or "")
                for k in ("reference", "candidate")
            )
            report["permissions"] = "read" if read_only else "compare, read, repeat, cancel"
            report["revisions"] = (
                {k: profile[k] for k in ("reference", "candidate")} if pinned else None
            )
            same = (
                change.action == "unchanged"
                and prior.get("profile") == profile
                and prior.get("engine") == __version__
            )
            if not pinned:
                report["access_change"] = "requires_pinned_revisions"
            elif same and prior["read_only"] == read_only:
                report["access_change"] = "unchanged"
            else:
                report["access_change"] = "replace" if prior else "grant"
            if confirm:
                if not pinned:
                    raise ConfigurationError(
                        "Pin both revisions with init --write before granting MCP access."
                    )
                grant = {"profile": profile, "read_only": read_only, "engine": __version__}
                if report["access_change"] == "unchanged":
                    record["grant"] = prior
                else:
                    # Permission changes fence open pipes without losing history.
                    owner = prior["owner"] if same else secrets.token_hex(24)
                    record["grant"] = {**grant, "id": secrets.token_hex(24), "owner": owner}
                report["authorized"] = True
    if not confirm:
        return report

    if not remove:
        private_directory(root)
    change.apply()
    if remove:
        path.unlink(missing_ok=True)
    elif method == "mcp" or record["owned"]:
        save_settings(path, record)
    return report


class Access:
    """Bind this pipe to one grant. Recheck it for every operation."""

    def __init__(self, root: Path, client: str):
        self.root = root
        self.client = client
        self.path = _record(root, client, "mcp")
        self.grant = _receipt(self.path).get("grant")
        self.check()
        self.owner = self.grant["owner"]
        self.profile = self.grant["profile"]
        self.read_only = self.grant["read_only"]

    def check(self, *, write: bool = False) -> None:
        current = _receipt(_record(self.root, self.client, "mcp")).get("grant")
        if (
            not self.grant
            or current != self.grant
            or current["engine"] != __version__
            or defaults(self.path.parent) != current["profile"]
            or (write and current["read_only"])
        ):
            raise ConfigurationError(DENIED)
