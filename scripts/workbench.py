"""Launch an installed Bisim controller from a trusted checkout with process-local settings."""

import argparse
import hashlib
import os
import re
import subprocess
from pathlib import Path


def image_id(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_./:@-]{0,254}", name):
        raise ValueError
    proc = subprocess.run(
        ["docker", "image", "inspect", name, "--format", "{{.Id}}"],
        capture_output=True,
        check=True,
        timeout=15,
    )
    identity = proc.stdout.decode("ascii").strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", identity):
        raise ValueError
    return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Permit reviewed workloads inside the local Docker Desktop Linux VM",
    )
    parser.add_argument("--observer", required=True, help="Trusted local observer image")
    parser.add_argument("--source-image", help="Default local builder for a new profile")
    parser.add_argument("--target-image", help="Default local builder for a new profile")
    parser.add_argument(
        "--codex-model",
        help="Use a low-effort subscription turn when an approved task selects Codex",
    )
    parser.add_argument("--workers", choices=("1", "2"), default="1")
    parser.add_argument(
        "command", nargs=argparse.REMAINDER, help="Repository command. Defaults to view."
    )
    args = parser.parse_args()
    if args.codex_model and not re.fullmatch("gpt-[a-z0-9.-]{1,48}", args.codex_model):
        parser.error("Use a valid Codex model name.")
    driver = Path(__file__).resolve().with_name("repository_driver.py")
    try:
        endpoint = (
            subprocess.run(
                ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                capture_output=True,
                check=True,
                timeout=10,
            )
            .stdout.decode()
            .strip()
        )
        if (
            not endpoint.startswith(("unix:///", "npipe:////./pipe/"))
            or os.getenv("DOCKER_HOST", endpoint) != endpoint
        ):
            raise ValueError
        os.environ.update(
            BISIM_OBSERVER_IMAGE=image_id(args.observer),
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_REPO_ISOLATION="desktop" if args.desktop else "runsc",
            BISIM_REPO_WORKERS=args.workers,
        )
        for key, image in (
            ("BISIM_SOURCE_IMAGE", args.source_image),
            ("BISIM_TARGET_IMAGE", args.target_image),
        ):
            if image:
                os.environ[key] = image_id(image)
        if args.codex_model:
            os.environ["BISIM_CODEX_MODEL"] = args.codex_model
    except (OSError, subprocess.SubprocessError, ValueError):
        parser.error(
            "Check the local Linux engine, reviewed driver and installed image names. No images were pulled."
        )
    from bisim.cli import main as cli

    return cli(["repo", *(args.command or ["view"])])


if __name__ == "__main__":
    raise SystemExit(main())
