"""Allowlist environment for every workload subprocess (V05).

Workloads never inherit proxies, credentials or user configuration. A process
receives the few variables it needs, a fresh empty HOME and empty tool configs.
"""

import atexit
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

_KEEP = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "COMSPEC",
    "WINDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
)
_PROXY = re.compile(r"(?:^|_)proxy$", re.IGNORECASE)
_BLOCKED = re.compile(
    r"token|secret|key|password|credential|auth|cookie|session|^aws_|^github_|^gh_"
    r"|^openai_|^anthropic_",
    re.IGNORECASE,
)
_ROOT = []


def _root():
    if not _ROOT:
        path = Path(tempfile.mkdtemp(prefix="bisim-env-"))
        _ROOT.append(path)
        atexit.register(shutil.rmtree, path, True)
    return _ROOT[0]


def is_proxy(name):
    return bool(_PROXY.search(name))


def clean_env(extra=None, *, docker_config=True):
    """Return a new environment. Extras are explicit, may carry a provider's own
    auth, and can never carry a proxy. Set docker_config=False only for local
    endpoint discovery, which creates no container."""
    root = _root()
    env = {k: v for k in _KEEP if (v := os.environ.get(k)) is not None}
    home = root / "home"
    home.mkdir(exist_ok=True)
    empty = root / "empty"
    empty.write_text("", encoding="utf8")
    # npm refuses one file loaded as both user and global configuration.
    npmrc = root / "npmrc-global"
    npmrc.write_text("", encoding="utf8")
    null = os.devnull
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        TEMP=str(root),
        TMP=str(root),
        TMPDIR=str(root),
        GIT_CONFIG_GLOBAL=null,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        NPM_CONFIG_USERCONFIG=str(empty),
        NPM_CONFIG_GLOBALCONFIG=str(npmrc),
        PIP_CONFIG_FILE=str(empty),
        PYTHONDONTWRITEBYTECODE="1",
    )
    if docker_config:
        config = root / "docker"
        config.mkdir(exist_ok=True)
        env["DOCKER_CONFIG"] = str(config)
    else:
        # Local context lookup must find the user's selected endpoint. It starts
        # no container, so no configured proxy or credential can be injected.
        for key in ("HOME", "USERPROFILE", "DOCKER_CONFIG", "DOCKER_CONTEXT"):
            if key in os.environ:
                env[key] = os.environ[key]
    if sys.platform != "win32":
        env.pop("SYSTEMROOT", None)
    for key, value in (extra or {}).items():
        if is_proxy(key):
            raise ValueError("proxy variables are never passed to workloads")
        env[key] = value
    return env


def has_secret_name(name):
    return bool(_BLOCKED.search(name)) or is_proxy(name)
