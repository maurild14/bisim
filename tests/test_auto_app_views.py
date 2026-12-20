import json
import tempfile
import unittest
from pathlib import Path

from bisim import auto_agents_workspace, auto_app_views

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "bookmarks" / "express"
ROUTE = [{"method": "POST", "path": "/bookmarks"}]


class RetrieveTests(unittest.TestCase):
    def test_handler_and_helper_with_line_provenance(self):
        found = auto_app_views.retrieve(SOURCE, ROUTE)
        by = {p["symbol"]: p for p in found["provenance"]}
        self.assertEqual(by["POST /bookmarks"]["basis"], "route")
        self.assertIn("insertBookmark", by)
        self.assertIn("SCHEMA", by)
        lines = (SOURCE / "server.mjs").read_text("utf8").splitlines()
        a, b = by["insertBookmark"]["lines"]
        self.assertTrue(lines[a - 1].startswith("function insertBookmark"))
        self.assertEqual(lines[b - 1], "}")
        a, b = by["POST /bookmarks"]["lines"]
        self.assertTrue(lines[a - 1].startswith("app.post("))
        self.assertFalse(found["truncated"])
        self.assertTrue(all(k.startswith("reference/source/") for k in found["files"]))

    def test_limits_report_truncation(self):
        small = auto_app_views.retrieve(SOURCE, ROUTE, limit_symbols=2)
        self.assertTrue(small["truncated"])
        self.assertEqual(len(small["provenance"]), 2)
        tiny = auto_app_views.retrieve(SOURCE, ROUTE, limit_bytes=100)
        self.assertTrue(tiny["truncated"])

    def test_scanner_ignores_brackets_in_strings_and_comments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.js").write_text(
                'function helper() { return "}"; }\n'
                'app.get("/x", (req, res) => { /* } */ const s = `${"}"}}`; helper(); });\n'
                "function other() {}\n",
                encoding="utf8",
            )
            found = auto_app_views.retrieve(root, [{"method": "GET", "path": "/x"}])
            names = [p["symbol"] for p in found["provenance"]]
            self.assertEqual(names, ["GET /x", "helper"])


class ViewTests(unittest.TestCase):
    def build(self, role, project=None, result=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        view = Path(folder.name).resolve() / "view"
        view.mkdir()
        files = auto_app_views.build(
            view,
            role,
            slice={"id": "s1", "routes": ROUTE, "paths": ["templates/*.html"], "base": "a" * 64},
            source_root=SOURCE,
            project_dir=project,
            public_result=result,
            contract={"surface": "html"},
        )
        return view, files

    def test_author_view_passes_projection(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "app.py").write_text("print(1)\n", encoding="utf8")
            (project / "AGENTS.md").write_text("hidden rules\n", encoding="utf8")
            result = {"failures": ["status 500"], "hidden_cases": ["x"], "history": [1]}
            view, files = self.build("author", project, result)
            self.assertEqual(files, auto_agents_workspace.projection(view))
            self.assertIn("work/project/app.py", files)
            self.assertNotIn("work/project/AGENTS.md", files)
            public = json.loads(files["evidence/public/result.json"])
            self.assertEqual(public, {"failures": ["status 500"]})
            self.assertIn("job/slice.json", files)
            self.assertTrue(any(k.startswith("reference/source/") for k in files))

    def test_analyst_gets_no_project(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "app.py").write_text("x\n", encoding="utf8")
            _, files = self.build("analyst", Path(folder))
        self.assertFalse(any(k.startswith("work/") for k in files))

    def test_unknown_role_denied(self):
        with self.assertRaises(ValueError):
            auto_app_views.goal("owner", {})


if __name__ == "__main__":
    unittest.main()
