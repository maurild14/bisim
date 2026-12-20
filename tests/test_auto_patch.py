import tempfile
import unittest
from pathlib import Path

from bisim import auto_patch, repo_intake
from bisim.repo_store import Denied

SCOPE = {
    "kinds": ["markup", "style", "service", "schema", "asset"],
    "paths": ["templates/*", "static/*", "*.py", "schema.sql", "migrations/*", "tests/*", "*.txt"],
    "deletions": ["old.py"],
}
BASE = {"app.py": b"print(1)\n", "old.py": b"x\n", "templates/list.html": b"<p>a</p>\n"}
INDEX = {k: auto_patch.sha(v) for k, v in BASE.items()}


def check(after, scope=SCOPE, base="b0", before=BASE, index=INDEX, current="b0", **limits):
    patch = auto_patch.derive(before, after, base)
    kwargs = {"limits": {**auto_patch.LIMITS, **limits}}
    return auto_patch.validate(
        patch, after, base_index=index, current_base=current, scope=scope, **kwargs
    )


def code(after, **kwargs):
    with unittest.TestCase().assertRaises(Denied) as caught:
        check(after, **kwargs)
    return str(caught.exception)


class ValidateTests(unittest.TestCase):
    def test_allows_scoped_kinds(self):
        after = {
            **BASE,
            "templates/new.html": b"<h1>x</h1>\n",
            "static/site.css": b"body{}\n",
            "app.py": b"print(2)\n",
            "schema.sql": b"CREATE TABLE t(id INTEGER);\n",
            "migrations/001.sql": b"SELECT 1;\n",
            "tests/test_a.py": b"pass\n",
        }
        edits = check(after)
        kinds = {e["kind"] for e in edits}
        self.assertEqual(kinds, {"markup", "style", "service", "schema"})
        self.assertEqual(auto_patch.kind("static/app.js"), "asset")

    def test_authorized_deletion(self):
        after = {k: v for k, v in BASE.items() if k != "old.py"}
        self.assertEqual(check(after)[0]["op"], "delete")

    def test_denies_unapproved_deletion(self):
        after = {k: v for k, v in BASE.items() if k != "app.py"}
        self.assertEqual(code(after), "deletion_not_authorized")

    def test_denies_stale(self):
        self.assertEqual(code({**BASE, "app.py": b"2\n"}, current="b1"), "stale_patch")
        self.assertEqual(
            code({**BASE, "app.py": b"2\n"}, index={**INDEX, "app.py": "0" * 64}), "stale_patch"
        )

    def test_denies_out_of_scope(self):
        self.assertEqual(code({**BASE, "Dockerfile": b"FROM x\n"}), "path_out_of_scope")
        narrow = {**SCOPE, "kinds": ["markup"]}
        self.assertEqual(code({**BASE, "app.py": b"2\n"}, scope=narrow), "path_out_of_scope")
        narrow = {**SCOPE, "paths": ["templates/*"]}
        self.assertEqual(code({**BASE, "app.py": b"2\n"}, scope=narrow), "path_out_of_scope")

    def test_denies_hidden_evidence(self):
        for path in ("evidence/public/a.py", "hidden/cases.py", ".bisim/x.py", "receipts/a.py"):
            self.assertEqual(code({**BASE, path: b"x\n"}), "hidden_evidence", path)
        for path in ("AGENTS.md", "CLAUDE.md", "tests/CLAUDE.md"):
            self.assertEqual(code({**BASE, path: b"x\n"}), "hidden_evidence", path)
        secret = b"key = 'AKIA" + b"A" * 16 + b"'\n"
        self.assertEqual(code({**BASE, "app.py": secret}), "hidden_evidence")

    def test_denies_unsafe_aliases(self):
        for path in (
            "/abs.py",
            "../x.py",
            "a/../b.py",
            "a\\b.py",
            "C:/x.py",
            "a\x00.py",
            "dir./x.py",
            "x.py ",
            "tests/con.py",
            "tests/NUL.txt",
            "tests/com1.py",
            "tests/.hidden.py",
            "tests/./a.py",
            "tests//a.py",
            "tests/cafe\u0301.py",
        ):
            self.assertEqual(code({**BASE, path: b"x\n"}), "unsafe_alias", repr(path))

    def test_denies_case_collisions(self):
        self.assertEqual(code({**BASE, "App.py": b"x\n"}), "unsafe_alias")
        self.assertEqual(code({**BASE, "tests/a.py": b"1\n", "tests/A.py": b"2\n"}), "unsafe_alias")

    def test_denies_sizes_and_content(self):
        self.assertEqual(code({**BASE, "app.py": b"x" * 20}, file=10), "patch_too_large")
        self.assertEqual(code({**BASE, "app.py": b"x" * 20}, bytes=10), "patch_too_large")
        self.assertEqual(code({**BASE, "tests/a.py": b"1"}, files=0), "patch_too_large")
        self.assertEqual(code({**BASE, "app.py": b"\xff\xfe"}), "invalid_content")
        self.assertEqual(code({**BASE, "app.py": b"a\0b"}), "invalid_content")

    def test_tampered_content_denied(self):
        after = {**BASE, "app.py": b"2\n"}
        patch = auto_patch.derive(BASE, after, "b0")
        with self.assertRaises(Denied):
            auto_patch.validate(
                patch,
                {**after, "app.py": b"3\n"},
                base_index=INDEX,
                current_base="b0",
                scope=SCOPE,
            )


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.project = Path(self.folder.name).resolve() / "project"
        for name, data in BASE.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.base = repo_intake.tree_digest(self.project)

    def patch(self, after, base=None):
        return auto_patch.derive(BASE, after, base or self.base), after

    def test_apply_swaps_atomically(self):
        after = {**BASE, "app.py": b"print(2)\n"}
        patch, _ = self.patch(after)
        digest = auto_patch.apply(self.project, patch, after, expected_base=self.base)
        self.assertEqual(digest, repo_intake.tree_digest(self.project))
        self.assertEqual((self.project / "app.py").read_bytes(), b"print(2)\n")
        self.assertEqual([p.name for p in self.project.parent.iterdir()], ["project"])

    def test_apply_delete(self):
        after = {k: v for k, v in BASE.items() if k != "old.py"}
        patch, _ = self.patch(after)
        auto_patch.apply(self.project, patch, after, expected_base=self.base)
        self.assertFalse((self.project / "old.py").exists())

    def test_cas_rejects_concurrent_change(self):
        after = {**BASE, "app.py": b"print(2)\n"}
        patch, _ = self.patch(after)
        (self.project / "extra.py").write_bytes(b"concurrent\n")
        with self.assertRaises(Denied) as caught:
            auto_patch.apply(self.project, patch, after, expected_base=self.base)
        self.assertEqual(str(caught.exception), "stale_patch")
        self.assertEqual((self.project / "app.py").read_bytes(), b"print(1)\n")
        self.assertEqual([p.name for p in self.project.parent.iterdir()], ["project"])

    def test_integrate_disjoint_rebases_and_overlap_denied(self):
        a = {**BASE, "app.py": b"print(2)\n"}
        b = {**BASE, "templates/list.html": b"<p>b</p>\n"}
        items = [self.patch(a), self.patch(b)]
        digest = auto_patch.integrate(self.project, items, scope=SCOPE)
        self.assertEqual(digest, repo_intake.tree_digest(self.project))
        self.assertEqual((self.project / "templates/list.html").read_bytes(), b"<p>b</p>\n")
        self.assertEqual((self.project / "app.py").read_bytes(), b"print(2)\n")

    def test_integrate_overlap(self):
        a = {**BASE, "app.py": b"print(2)\n"}
        b = {**BASE, "app.py": b"print(3)\n"}
        with self.assertRaises(Denied) as caught:
            auto_patch.integrate(self.project, [self.patch(a), self.patch(b)], scope=SCOPE)
        self.assertEqual(str(caught.exception), "overlapping_patch")


if __name__ == "__main__":
    unittest.main()
