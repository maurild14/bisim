"""Account-bound capability resolver and disposable file-capable client sessions."""

import http.client
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import auto_agents_workspace as rooms
from . import auto_providers as providers
from . import (
    local_accounts,
    session,  # noqa: F401  (tests and native suites reach the executable lookup here)
)
from .auto_agents_workspace import AgentError, check
from .auto_providers import DISABLED, _hash, _models, _token  # noqa: F401
from .source import ConfigurationError

# Base roles are always resolved. Extra roles resolve only when explicitly overridden and
# otherwise borrow the settings of the role they extend.
BASE_ROLES = ("analyst", "author", "reviewer")
EXTRA_ROLES = {"scaffold": "author", "repair": "author", "integrator": "reviewer"}
ROLES = (*BASE_ROLES, *EXTRA_ROLES)
SELECTORS = ("provider", "model", "effort")
STALE = "Agent settings changed. Refresh connections and select again."
UNKNOWN = providers.SELECTION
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


def _environment(provider, directory):
    return providers.adapter(provider).environment(directory)


def _inspect(provider, directory, row):
    binding = providers.adapter(provider).capabilities(directory, row)
    models = row["models"]
    # Optional runner constraints can only narrow what the connection advertises.
    allowed = os.getenv(f"BISIM_AGENT_{provider.upper()}_EFFORTS")
    if allowed is not None:
        levels = set(allowed.split(","))
        for item in models:
            item["efforts"] = [v for v in item["efforts"] if v in levels]
            if item["default_effort"] not in levels:
                item["default_effort"] = None
    row.update(state="ready", reason="")
    return binding


def capabilities(refresh=False):
    """Always query the assigned runner. No shared account catalog or stale cache."""
    rows = []
    binding = []
    worker = None
    if any(item.configured() for item in providers.ADAPTERS.values()):
        try:
            worker = rooms.worker()
        except ERRORS:
            pass
    for provider, adapter in providers.ADAPTERS.items():
        row = adapter.describe()
        rows.append(row)
        if local_accounts.native(provider):
            row.update(
                connection="local",
                catalog="cli",
                reason="",
                billing="Your ChatGPT subscription"
                if provider == "codex"
                else "Your Claude subscription",
            )
        if not adapter.configured():
            continue
        if not worker and not local_accounts.selection(provider):
            row.update(state="restricted", reason=rooms.UNAVAILABLE)
            continue
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                signature = _inspect(provider, Path(folder).resolve(), row)
                if local_accounts.selection(provider):
                    signature = local_accounts.binding(signature)
                    row["_binding"] = signature
                binding.append(signature)
                if not worker:
                    # Local users can prepare preferences before provisioning Docker.
                    row.update(state="restricted", reason=rooms.UNAVAILABLE)
        except AgentError as error:
            row.update(state="restricted", reason=str(error), models=[])
        except ERRORS:
            row.update(
                state="offline", reason="Check the runner connection and refresh.", models=[]
            )
    return {
        "schema": "agent-capabilities/v1",
        "catalog_revision": _hash(
            [
                rows,
                binding,
                worker,
                os.getenv("BISIM_AGENT_REQUIRE_TELEMETRY"),
                os.getenv("BISIM_AGENT_CODEX_EFFORTS"),
                os.getenv("BISIM_AGENT_CLAUDE_EFFORTS"),
            ]
        ),
        "refreshed_at": int(time.time()),
        "providers": rows,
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
    for role in (*BASE_ROLES, *(r for r in EXTRA_ROLES if r in overrides)):
        override = overrides.get(role, {})
        check(isinstance(override, dict) and set(override) <= set(SELECTORS), UNKNOWN)
        if role in EXTRA_ROLES:
            requested = dict(roles[EXTRA_ROLES[role]]["requested"])
        else:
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
            **({"_binding": row["_binding"]} if "_binding" in row else {}),
        }
    return {"catalog_revision": revision, "roles": roles}


def resolve(settings):
    return _resolve(settings, capabilities(refresh=True))


def unchanged(resolved, *, tries=3, pause=5):
    """True when every approved role still resolves to the same provider, model, effort, client
    version, connection and billing. Other catalog entries may change during a job. A failed
    lookup is repeated: it costs nothing and starts no model."""
    requested = {name: item.get("requested", {}) for name, item in resolved["roles"].items()}
    for left in reversed(range(tries)):
        try:
            return resolve({"roles": requested})["roles"] == resolved["roles"]
        except AgentError:
            if left:
                time.sleep(pause)
    return False


def setting_for(resolved, role):
    """Per-role setting. Older plans without an extra role reuse the role it extends."""
    check(role in ROLES, UNKNOWN)
    roles = resolved["roles"]
    setting = roles.get(role) or roles.get(EXTRA_ROLES.get(role, ""))
    check(isinstance(setting, dict), UNKNOWN)
    return setting


def _command(binary, setting, directory):
    return providers.adapter(setting["provider"]).command(binary, setting, directory)


def _telemetry(raw, setting):
    """Compatibility view: (observed model/effort, usage). Unreported values are unknown."""
    record = providers.verify(providers.adapter(setting["provider"]).observe(raw), setting)
    return {"model": record["model"], "effort": record["effort"]}, record["usage"]


def _run(command, cwd, env, prompt, deadline, cancelled):
    provider = "claude" if "--print" in command else "codex"
    prepared = providers.Prepared("", {}, cwd, cwd, "", command, env)
    return providers.adapter(provider).run(prepared, prompt, deadline, cancelled)


def reconcile(attempt):
    """sent, unsent or unknown for an attempt whose dispatch state is ambiguous."""
    provider = attempt.get("provider") if isinstance(attempt, dict) else None
    if provider not in providers.ADAPTERS:
        return providers.UNKNOWN
    return providers.adapter(provider).reconcile(attempt)


def launch(role, resolved, view_dir, *, timeout=300, cancelled=lambda: False, attempt=None):
    """One invocation, no paid retry or context reuse. Caller owns the durable reservation."""
    started = time.monotonic()
    check(role in ROLES and 0 < timeout <= 1800, UNKNOWN)
    try:
        check(unchanged(resolved), STALE)
        setting = setting_for(resolved, role)
        provider = setting["provider"]
        adapter = providers.adapter(provider)
        if provider == "codex" and setting["connection"] == "local":
            rooms.screen_codex_instructions(local_accounts.profile(provider))
        prepared = adapter.prepare(role, setting, view_dir, attempt=attempt)
        outcome = None
        try:
            with rooms.workspace(role, Path(view_dir).absolute(), prepared.root, timeout) as (
                prompt,
                get,
            ):
                raw = adapter.run(prepared, prompt, started + timeout, cancelled)
                outcome = False
                record = providers.verify(adapter.observe(raw), setting)
                outcome = True
                calls = len(list(prepared.root.glob("call-*")))
                check(calls > 0, "Agent did not access its isolated workspace.")
                check(
                    all(tool == providers.TOOL for tool in record["tools"]),
                    "The agent used a tool outside the workspace bridge.",
                )
                check(not cancelled(), "Agent session cancelled.")
                digest = get()
        finally:
            adapter.close(prepared, outcome)
        return {
            "role": role,
            "provider": provider,
            "version": setting["version"],
            "connection": setting["connection"],
            "billing": setting["billing"],
            "requested": setting["requested"],
            "resolved": {"model": setting["model"], "effort": setting["effort"]},
            "observed": {"model": record["model"], "effort": record["effort"]},
            "reported": {
                key: record[key]
                for key in ("models", "tools", "available_tools", "denied", "status")
            },
            "usage": record["usage"],
            "cost": {"usd": record["cost_usd"], "basis": record["cost_basis"]},
            "tool_calls": calls,
            "tree_digest": digest,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except AgentError:
        raise
    except ERRORS:
        if time.monotonic() - started >= timeout:
            # The sandbox expires with the session: name the real cause.
            raise AgentError("Agent session reached its time limit.") from None
        raise AgentError("Check the isolated workspace, client and account connection.") from None
