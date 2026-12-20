"""M09 bundles: build, seals and content policy without Docker; cold installs when enabled.

Set BISIM_COLD_E2E=1 to run the Docker suite. It needs Docker with python:3.12-slim pulled,
Node with the viewer's Playwright for the journey browser, and network access once to fill
the wheel cache outside the repository.
"""

import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from bisim import app_package as ap

ROOT = Path(__file__).resolve().parents[1]
FLASK = ROOT / "examples" / "bookmarks" / "flask"
EXPRESS = ROOT / "examples" / "bookmarks" / "express"
SEED = ROOT / "examples" / "bookmarks" / "seed.json"
COLD = os.environ.get("BISIM_COLD_E2E") == "1"

_shared = {}


def shared_bundle():
    """One clean bundle per test process, reused by every test that only reads it."""
    if not _shared:
        work = Path(tempfile.mkdtemp(prefix="bisim-m09-"))
        key = Ed25519PrivateKey.generate()
        bundle, manifest = ap.build(FLASK, work / "out", seed=SEED, signing_key=key)
        _shared.update(work=work, key=key, bundle=bundle, manifest=manifest)
    return _shared


def copy_app(target, skip=()):
    shutil.copytree(FLASK, target, ignore=shutil.ignore_patterns("__pycache__", *skip))
    return target


def rewrite(data, *, drop=(), replace=None):
    """Bundle bytes with files changed after signing (seals kept as they were)."""
    files = ap.read_bundle(data)
    for name in drop:
        files.pop(name)
    files.update(replace or {})
    return ap.archive(files)


def reseal(data, key, *, drop=()):
    """An incomplete bundle sealed again by the key holder: verification alone passes."""
    files = ap.read_bundle(data)
    statement = json.loads(files["provenance.json"])
    manifest = json.loads(files["manifest.json"])
    definition = statement["predicate"]["buildDefinition"]
    for name in drop:
        files.pop(name)
    names = {n.split("/", 1)[1] for n in files if n.startswith("wheels/")}
    params = {
        "app": manifest["app"],
        "gaps": manifest["gaps"],
        "seed_sha256": definition["externalParameters"]["seed"]["sha256"],
        "requirements": definition["externalParameters"]["requirements"],
        "dependencies": [
            d
            for d in definition["resolvedDependencies"]
            if d["uri"].startswith("pkg:pypi/") and d["name"] in names
        ],
    }
    return ap.seal(files, params, key)[0]


class BuildTest(unittest.TestCase):
    def test_local_packages_are_not_dependencies(self):
        sources = {
            "app.py": b"import flask\nfrom tests.helpers import login\n",
            "tests/helpers.py": b"import json\n",
            "tests/test_app.py": b"from tests import helpers\n",
        }
        self.assertEqual(ap._imports(sources), {"flask"})

    @classmethod
    def setUpClass(cls):
        cls.s = shared_bundle()
        cls.data = cls.s["bundle"].read_bytes()
        cls.files = ap.read_bundle(cls.data)

    def test_dependencies_resolve_without_top_level_metadata(self):
        sources = {"app.py": b"import flask\n"}
        expected = ap.resolve_requirements(sources)
        self.assertTrue(expected[0].startswith("flask=="))
        with patch("importlib.metadata.packages_distributions", return_value={}):
            self.assertEqual(ap.resolve_requirements(sources), expected)
            with self.assertRaisesRegex(ap.PackageError, "unresolved_dependency"):
                ap.resolve_requirements({"app.py": b"import not_installed_anywhere\n"})

    def test_layout_holds_every_delivered_part(self):
        for name in (
            "app/app.py",
            "app/templates/form.html",
            "requirements.lock",
            "config.example.env",
            "BUILD.md",
            "build-recipe.json",
            "schema.sql",
            "tests/test_public.py",
            "NOTICE.md",
            "inventory.json",
            "RECOVERY.md",
            *ap.SEALS,
        ):
            self.assertIn(name, self.files)
        wheels = [n for n in self.files if n.startswith("wheels/")]
        self.assertTrue(any("flask-" in n for n in wheels))
        lock = self.files["requirements.lock"].decode()
        self.assertEqual(len(lock.splitlines()), len(wheels))
        self.assertTrue(
            all("==" in line and "--hash=sha256:" in line for line in lock.split("\n")[:-1])
        )
        if "importer_unavailable" not in self.s["manifest"]["gaps"]:
            self.assertIn("import_data.py", self.files)

    def test_build_is_deterministic(self):
        again, _ = ap.build(FLASK, self.s["work"] / "again", seed=SEED, signing_key=self.s["key"])
        self.assertEqual(again.read_bytes(), self.data)

    def test_manifest_and_provenance_cover_every_file(self):
        manifest = json.loads(self.files["manifest.json"])
        body = {n: raw for n, raw in self.files.items() if n not in ap.SEALS}
        self.assertEqual(set(manifest["files"]), set(body))
        for name, raw in body.items():
            self.assertEqual(manifest["files"][name]["sha256"], ap.sha256(raw))
        statement = json.loads(self.files["provenance.json"])
        self.assertEqual(statement["_type"], ap.STATEMENT)
        self.assertEqual(statement["predicateType"], "https://slsa.dev/provenance/v1")
        definition = statement["predicate"]["buildDefinition"]
        self.assertEqual(definition["buildType"], ap.BUILD_TYPE)
        self.assertIn("internalParameters", definition)
        self.assertEqual(statement["predicate"]["runDetails"]["builder"]["id"], ap.BUILDER_ID)
        subjects = {s["name"] for s in statement["subject"]}
        self.assertEqual(subjects, set(body) | {"manifest.json"})
        purls = [d for d in definition["resolvedDependencies"] if d["uri"].startswith("pkg:")]
        self.assertTrue(purls and all("sha256" in d["digest"] for d in purls))

    def test_returned_manifest_carries_the_public_key(self):
        signing = self.s["manifest"]["signing"]
        raw = base64.b64decode(signing["public_key"])
        self.assertEqual(raw, ap._raw_public(self.s["key"].public_key()))
        for form in (self.s["manifest"], signing["public_key"], raw, self.s["key"].public_key()):
            self.assertEqual(ap.verify(self.data, form)["keyid"], signing["keyid"])

    def test_recovery_kit_stays_outside_and_no_local_paths(self):
        kits = list((self.s["work"] / "out" / "recovery-kit").glob("*.json"))
        secret = json.loads(kits[0].read_text())["secrets"]["APP_SECRET"]
        self.assertTrue(all(secret.encode() not in raw for raw in self.files.values()))
        home = str(Path.home()).encode().lower()
        self.assertTrue(
            all(home not in raw.lower() for n, raw in self.files.items() if "wheels/" not in n)
        )


class SignatureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = shared_bundle()
        cls.data = cls.s["bundle"].read_bytes()
        cls.public = cls.s["key"].public_key()

    def refused(self, data, code, key=None):
        with self.assertRaises(ap.PackageError) as caught:
            ap.verify(data, key or self.public)
        self.assertEqual(caught.exception.code, code)

    def test_clean_bundle_verifies(self):
        self.assertEqual(ap.verify(self.data, self.public)["bundle_sha256"], ap.sha256(self.data))

    def test_file_changed_after_signing(self):
        tampered = rewrite(self.data, replace={"app/app.py": b"print('replaced')\n"})
        self.refused(tampered, "file_digest_mismatch")

    def test_added_removed_or_resigned_parts(self):
        self.refused(rewrite(self.data, replace={"extra.txt": b"x"}), "unlisted_file")
        self.refused(rewrite(self.data, drop=["schema.sql"]), "listed_file_missing")
        manifest = json.loads(ap.read_bundle(self.data)["manifest.json"])
        manifest["gaps"] = ["edited"]
        edited = rewrite(self.data, replace={"manifest.json": json.dumps(manifest).encode()})
        self.refused(edited, "signature_payload_mismatch")
        other = Ed25519PrivateKey.generate().public_key()
        self.refused(self.data, "signature_key_mismatch", other)
        signature = json.loads(ap.read_bundle(self.data)["signature.json"])
        signature["sig"] = base64.b64encode(b"\0" * 64).decode()
        forged = rewrite(self.data, replace={"signature.json": json.dumps(signature).encode()})
        self.refused(forged, "signature_invalid")

    def test_resealed_incomplete_bundle_still_verifies(self):
        wheel = next(n for n in ap.read_bundle(self.data) if n.startswith("wheels/markupsafe"))
        incomplete = reseal(self.data, self.s["key"], drop=[wheel])
        self.assertTrue(ap.verify(incomplete, self.public))


class ContentPolicyTest(unittest.TestCase):
    def test_policy_codes(self):
        cases = {
            "app/__pycache__/app.cpython-312.pyc": "forbidden_cache",
            "app/node_modules/x/index.js": "forbidden_cache",
            "app/.git/config": "forbidden_vcs",
            "app/AGENTS.md": "forbidden_author_tool",
            "app/CLAUDE.md": "forbidden_author_tool",
            "app/.codex/config.toml": "forbidden_author_tool",
            "app/.claude/settings.json": "forbidden_author_tool",
            "app/data.sqlite": "forbidden_data",
            "app/.env": "forbidden_secret",
            "../escape.py": "unsafe_path",
        }
        for name, code in cases.items():
            with self.subTest(name=name), self.assertRaises(ap.PackageError) as caught:
                ap.check_contents({name: b"x"})
            self.assertEqual(caught.exception.code, code)

    def test_reference_source_is_refused_under_any_name(self):
        raw = (EXPRESS / "server.mjs").read_bytes()
        with self.assertRaises(ap.PackageError) as caught:
            ap.check_contents({"app/static/vendor.js": raw})
        self.assertEqual(caught.exception.code, "forbidden_reference_source")

    def test_build_refuses_cache_and_author_tools(self):
        for extra, code in (
            ("__pycache__/app.cpython-312.pyc", "forbidden_cache"),
            ("AGENTS.md", "forbidden_author_tool"),
            (".claude/settings.json", "forbidden_author_tool"),
            ("server.mjs", "forbidden_reference_source"),
        ):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as tmp:
                project = copy_app(Path(tmp) / "app")
                target = project / extra
                target.parent.mkdir(parents=True, exist_ok=True)
                source = EXPRESS / "server.mjs"
                target.write_bytes(source.read_bytes() if extra == "server.mjs" else b"x")
                with self.assertRaises(ap.PackageError) as caught:
                    ap.build(project, Path(tmp) / "out", seed=SEED)
                self.assertEqual(caught.exception.code, code)
                self.assertFalse((Path(tmp) / "out").exists())


@unittest.skipUnless(COLD, "set BISIM_COLD_E2E=1 to run cold installs in Docker")
class ColdInstallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = shared_bundle()
        cls.data = cls.s["bundle"].read_bytes()
        cls.public = cls.s["key"].public_key()
        cls.work = Path(tempfile.mkdtemp(prefix="bisim-m09-cold-"))
        cls.history = cls.work / "history.sqlite"
        ap.make_history(EXPRESS, SEED, cls.history)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def install(self, bundle, name, **kwargs):
        if isinstance(bundle, bytes):
            path = self.work / f"{name}.zip"
            path.write_bytes(bundle)
            bundle = path
        kwargs.setdefault("public_key", self.public)
        key = kwargs.pop("public_key")
        report = ap.cold_install(
            bundle, key, self.work / name, history=self.history, seed=SEED, **kwargs
        )
        self.assertTrue((self.work / name / "cold-install.json").is_file())
        return report

    def phase(self, report, name):
        return next((p for p in report["phases"] if p["name"] == name), None)

    def test_clean_bundle_passes_every_phase(self):
        report = self.install(self.s["bundle"], "clean", public_key=self.s["manifest"])
        self.assertEqual(report["failure"], None, report["summary"])
        names = [p["name"] for p in report["phases"] if p["status"] == "pass"]
        expected = ["verify", "transfer", "install", "public_tests", "empty_start"]
        expected += ["history_start", "journeys", "restart", "challenge", "restore"]
        expected += ["write_again"]
        for name in expected:
            self.assertIn(name, names)
        journeys = self.phase(report, "journeys")["journeys"]
        self.assertEqual(sorted(journeys), [f"J{n:02d}" for n in range(1, 11)])
        self.assertTrue(all(j["status"] == "matched" for j in journeys.values()))
        if "importer_unavailable" in report["gaps"]:
            self.assertEqual(report["status"], "incomplete")
        else:
            self.assertEqual(self.phase(report, "import")["status"], "pass")
            self.assertTrue(report["passed"])
            self.assertEqual(report["status"], "passed")

    def test_tampered_bundle_never_reaches_a_machine(self):
        tampered = rewrite(self.data, replace={"app/app.py": b"print('replaced')\n"})
        report = self.install(tampered, "tampered")
        self.assertEqual(report["failure"], "file_digest_mismatch")
        self.assertEqual([p["name"] for p in report["phases"]], ["verify"])

    def test_missing_wheel_fails_install(self):
        wheel = next(n for n in ap.read_bundle(self.data) if n.startswith("wheels/markupsafe"))
        report = self.install(reseal(self.data, self.s["key"], drop=[wheel]), "no-wheel")
        self.assertEqual(report["failure"], "install_failed")
        self.assertEqual(self.phase(report, "verify")["status"], "pass")

    def test_missing_template_fails_journeys(self):
        project = copy_app(self.work / "no-template-src", skip=("form.html",))
        bundle, manifest = ap.build(project, self.work / "no-template-out", seed=SEED)
        report = self.install(bundle, "no-template", public_key=manifest, journeys=["J03"])
        self.assertEqual(report["failure"], "journeys_failed")
        self.assertEqual(self.phase(report, "public_tests")["status"], "pass")

    def test_source_wrapper_fails_without_the_original(self):
        holder = self.work / "wrapper-src"
        copy_app(holder / "original")
        candidate = holder / "candidate"
        candidate.mkdir()
        (candidate / "bisim-pilot.json").write_bytes((FLASK / "bisim-pilot.json").read_bytes())
        (candidate / "app.py").write_text(
            '"""Wrapper: delegates to source outside its own tree."""\n\n'
            "import runpy\nimport sys\nfrom pathlib import Path\n\n"
            'sys.argv[0] = str(Path(__file__).resolve().parents[1] / "original" / "app.py")\n'
            'runpy.run_path(sys.argv[0], run_name="__main__")\n',
            "utf8",
        )
        bundle, manifest = ap.build(candidate, self.work / "wrapper-out", seed=SEED)
        self.assertNotIn("original", json.dumps(sorted(manifest["files"])))
        report = self.install(bundle, "wrapper", public_key=manifest, journeys=["J01"])
        self.assertEqual(report["failure"], "public_tests_failed")


if __name__ == "__main__":
    unittest.main()
