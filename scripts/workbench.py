"""Launch an installed Bisim controller from a trusted checkout with process-local settings."""

import argparse
import hashlib
import os
import re
import subprocess
import sys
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


def configure_catalog(install):
    """Resolve only operator-selected digests, before any untrusted project is opened."""
    from bisim.repo_images import IMAGES
    from bisim.repo_technologies import canonical

    selected = {canonical(s) for s in install.split(",")} if install else set()
    if not selected <= IMAGES.keys():
        raise ValueError
    if selected:
        selected.add("python")
    for ref in sorted({IMAGES[lang] for lang in selected}):
        subprocess.run(["docker", "pull", ref], check=True, timeout=900, stdout=sys.stderr)
    resolved = {}
    for lang, ref in IMAGES.items():
        if ref not in resolved:
            try:
                resolved[ref] = image_id(ref)
            except subprocess.CalledProcessError:
                if lang in selected or lang == "python":
                    raise
                continue
        os.environ["BISIM_TOOLCHAIN_" + lang.upper()] = resolved[ref]
    return resolved[IMAGES["python"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Permit reviewed workloads inside the local Docker Desktop Linux VM",
    )
    parser.add_argument("--observer", help="Trusted local observer image")
    parser.add_argument(
        "--catalog", action="store_true", help="Use installed starter images pinned by Bisim"
    )
    parser.add_argument(
        "--install",
        metavar="LANGUAGES",
        help="Pull listed starter images and Python observer by digest, then enable the catalog. Example: python,js,go",
    )
    parser.add_argument("--source-image", help="Default local builder for a new profile")
    parser.add_argument("--target-image", help="Default local builder for a new profile")
    parser.add_argument(
        "--toolchain",
        action="append",
        default=[],
        metavar="LANGUAGE=IMAGE",
        help="Trust a local builder for a detected language. Repeat for additional languages.",
    )
    parser.add_argument(
        "--codex-model",
        help="Use a low-effort subscription turn when an approved task selects Codex",
    )
    parser.add_argument("--workers", choices=("1", "2"), default="1")
    parser.add_argument(
        "command", nargs=argparse.REMAINDER, help="Repository command. Defaults to view."
    )
    args = parser.parse_args()
    if not (args.observer or args.catalog or args.install):
        parser.error("Select --observer IMAGE, --catalog or --install LANGUAGES.")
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
        observer = configure_catalog(args.install) if args.catalog or args.install else None
        os.environ.update(
            BISIM_OBSERVER_IMAGE=image_id(args.observer) if args.observer else observer,
            BISIM_REPO_DRIVER=str(driver),
            BISIM_REPO_RELEASE=hashlib.sha256(driver.read_bytes()).hexdigest(),
            BISIM_REPO_ISOLATION="desktop" if args.desktop else "runsc",
            BISIM_REPO_WORKERS=args.workers,
        )
        if observer:
            os.environ.setdefault("BISIM_AGENT_IMAGE", observer)
        for key, image in (
            ("BISIM_SOURCE_IMAGE", args.source_image),
            ("BISIM_TARGET_IMAGE", args.target_image),
        ):
            if image:
                os.environ[key] = image_id(image)
        if args.codex_model:
            os.environ["BISIM_CODEX_MODEL"] = args.codex_model
        if args.toolchain:
            from bisim.repo_technologies import canonical, languages

            configured = set()
            for pair in args.toolchain:
                language, _, image = pair.partition("=")
                language = canonical(language)
                if language not in languages() or language in configured or not image:
                    parser.error("Supply one reviewed image per known language.")
                configured.add(language)
                os.environ["BISIM_TOOLCHAIN_" + language.upper()] = image_id(image)
    except (OSError, subprocess.SubprocessError, ValueError):
        parser.error(
            "Check the local Linux engine, reviewed driver and image catalog. Only --install permits image downloads."
        )
    from bisim.cli import main as cli

    return cli(["repo", *(args.command or ["view"])])


if __name__ == "__main__":
    raise SystemExit(main())
