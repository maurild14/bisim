"""The pilot can share and replace one reviewed synthetic file per attempt."""

import difflib
import hashlib
import os
import stat
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import mkdtemp

from .project import DEFAULT_STORE
from .source import ConfigurationError, Snapshot, freeze, snapshot

# Exact public file contents, including the historical display-only patch.
# A path or an operator-provided revision alone never authorizes disclosure.
_APPROVED = {
    "lib/checkout.js": {
        "2861e7caaf0c00093ca07eae5e496f2933e76735bbd3795ab6e31e44eff43b1e",
        "b3eddaf4b255d77824876247fa6e6b17a3992199fbb0dc44d281a3d277b6950d",
        "df247d52849850544b4a6ed5d7a2da446860e43c2d5083cd0d556d175a125e60",
    },
    "lib/orders.js": {
        "4dc183f7a3ec0b9d40ca37df527633cb5bf2b94f815f580dc6954d7757f93653",
        "56b437d4afdda03873584d6ace41e57e235aabc39b4a79f8689375ac0cbc7e73",
        "ceab2c0e4211a9075dad538b7b3e1123233a28b3a736951371304a5f764f61a9",
    },
}


def editable(candidate: Snapshot) -> list[str]:
    if candidate.router != "app":
        return []
    files = candidate.files()
    return [
        name
        for name, hashes in _APPROVED.items()
        if hashlib.sha256(files[name]).hexdigest() in hashes
    ]


def approved_source(candidate: Snapshot, name: str) -> str:
    if name not in editable(candidate):
        raise ConfigurationError("Only reviewed synthetic files may be shared.")
    return candidate.files()[name].decode("utf-8")


@dataclass(frozen=True)
class Patch:
    candidate: Snapshot
    diff: str = field(repr=False)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.diff.encode()).hexdigest()


def propose(candidate: Snapshot, name: str, content: str) -> Patch:
    before = approved_source(candidate, name)
    return replacement(candidate, DEFAULT_STORE, name, before, content)


def replacement(candidate: Snapshot, folder: str, name: str, before: str, content: str) -> Patch:
    """Build a one-file overlay after the caller has authorized this exact source."""
    if (
        candidate.files().get(name) != before.encode()
        or type(content) is not str
        or not content.strip()
        or len(content) > 32768
        or not content.endswith("\n")
        or any(
            c not in "\t\n" and unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
            for c in content
        )
        or content == before
    ):
        raise ConfigurationError("Expected one changed, reviewable source file.")
    path = f"{folder}/{name}"
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(True), content.splitlines(True), "a/" + path, "b/" + path
        )
    )
    return Patch(freeze({**candidate.files(), name: content.encode()}), diff)


def apply_patch(root: Path, base: Snapshot, name: str, patch: Patch) -> bool:
    """Publish just the reviewed bytes. Leave the index and all other files alone."""
    approved_source(base, name)
    target = root / DEFAULT_STORE / name
    data = patch.candidate.files()[name]
    if propose(base, name, data.decode()) != patch:
        raise ConfigurationError("Patch no longer matches the reviewed change.")

    def matches():
        return snapshot(root, "", DEFAULT_STORE, worktree=True).digest == base.digest

    try:
        if not matches():
            return False
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        mode = stat.S_IMODE(info.st_mode) & 0o777
        # Claim the editor's actual version, not the version seen by the
        # earlier snapshot. A concurrent creation always wins publication.
        work = Path(mkdtemp(dir=root, prefix=".bisim-recovery-"))
        staged, original = work / "proposed", work / "original"

        def install(path):
            if os.name == "nt":
                # Unlike POSIX rename, Windows fails if an editor saved first.
                path.rename(target)
            else:
                os.link(path, target, follow_symlinks=False)
                path.unlink()

        def unchanged():
            old = original.lstat()
            return (
                os.path.samestat(old, info)
                and old.st_mode == info.st_mode
                and old.st_nlink == 1
                and old.st_size == info.st_size
                and old.st_mtime_ns == info.st_mtime_ns
                and original.read_bytes() == base.files()[name]
            )

        try:
            staged.write_bytes(data)
            os.chmod(staged, mode)
            if os.name != "nt":
                # Refuse before moving the original on filesystems without hard links.
                os.link(staged, original)
                original.unlink()
            if not matches() or staged.read_bytes() != data:
                return False
            target.rename(original)
            published = False
            try:
                if not unchanged():
                    return False
                install(staged)
                published = True
                if not unchanged():
                    return False
                original.unlink()
                return True
            finally:
                if not published:
                    # Never clobber another save during rollback. If the name
                    # was taken, retain both versions for manual recovery.
                    install(original)
        finally:
            staged.unlink(missing_ok=True)
            if not os.path.lexists(original):
                work.rmdir()
    except (ConfigurationError, OSError):
        return False
