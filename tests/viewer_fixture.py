"""Serve only a disposable full clone for the Playwright suite."""

import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from bisim.viewer import Server


def main():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        project = base / "pilot"
        env = {
            "BISIM_STATE_HOME": str(base / "private"),
            "HOME": str(base),
            "USERPROFILE": str(base),
            "CLAUDE_CONFIG_DIR": str(base / "claude"),
            "CODEX_HOME": str(base / "codex"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
        }
        with patch.dict(os.environ, env):
            subprocess.run(
                ["git", "clone", "--no-hardlinks", "--quiet", ".", str(project)],
                capture_output=True,
                check=True,
                timeout=40,
            )
            with Server(project) as app:
                thread = threading.Thread(target=app.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                try:
                    # A private pipe to the parent Playwright worker only.
                    print(app.link(), flush=True)
                    sys.stdin.readline()
                finally:
                    app.shutdown()
                    thread.join()


if __name__ == "__main__":
    main()
