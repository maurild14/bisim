"""Exercise supervised repair without a provider session, Docker or a live checkout."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_coordinator import Browser

from bisim.coordinator import execute
from bisim.project import DEFAULT_STORE, make_plan, resolve
from bisim.registry import RegistryError
from bisim.repair import Repairs, handoff
from bisim.review import Review
from bisim.source import ConfigurationError
from bisim.viewer import Server

CHOICE = {"provider": "codex", "file": "lib/checkout.js"}
RUNTIME = {
    "image": "sha256:" + "1" * 64,
    "node": "v24.0.1",
    "chromium": "154.0.2.3",
    "reader": "sqlite",
    "network": "loopback",
    "privileged": False,
}
PASS = [9000] * 6 + [10000] * 3


class Project(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project"
        self.root.mkdir()
        env = patch.dict(os.environ, BISIM_STATE_HOME=str(self.root.parent / "state"))
        env.start()
        self.addCleanup(env.stop)


class RepairTests(Project):
    @classmethod
    def setUpClass(cls):
        cls.stores = resolve(
            Path(__file__).resolve().parents[1],
            {"folder": DEFAULT_STORE, "reference": "4968138", "candidate": "1c9ef49"},
        )

    def setUp(self):
        super().setUp()
        # Serve immutable revisions from memory. Working-copy checks still read real files.
        revisions = {store.revision: store for store in self.stores.values()}
        for module in ("project", "repair"):
            read = patch(
                f"bisim.{module}.snapshot",
                lambda root, revision, folder, **kwargs: revisions[revision],
            )
            read.start()
            self.addCleanup(read.stop)
        for name, data in self.stores["candidate"].files().items():
            path = self.root / DEFAULT_STORE / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.file = self.root / DEFAULT_STORE / CHOICE["file"]
        self.before = self.file.read_bytes()
        self.change = self.before.decode().replace('    setDraft({ tier: "Retail" });\n', "", 1)
        self.assertNotEqual(self.before, self.change.encode())
        self.change += "// private-marker\n"
        self.viewer = Review(self.root, providers=("codex", "claude"))
        self.registry = self.viewer.registry
        self.browser = Browser(PASS)
        self.browser.diagnose = lambda: RUNTIME
        self.viewer.repairs.runner = lambda cancelled: self.browser
        self.parent = self.regression()
        self.scope = (self.parent["id"], "wholesale")
        self.workers = []

    def regression(self):
        plan = make_plan(self.stores, DEFAULT_STORE, "compare", ["wholesale"], [], RUNTIME)
        row, _ = self.registry.register(plan)
        return execute(self.registry, row["id"], self.stores, Browser([9000, 9000, 10000]))

    def request(self, op, **data):
        payload = {"id": self.scope[0], "flow": self.scope[1], **data}
        if op == "repairstart":
            # Hold the controller until the test has submitted, stopped or expired the task.
            with patch("threading.Thread.start", lambda thread: self.workers.append(thread)):
                return self.viewer.dispatch(op, payload)
        return self.viewer.dispatch(op, payload)

    def start(self, launch=False):
        preview = self.request("repairpreview", **CHOICE)
        proof = preview["launch_proof" if launch else "proof"]
        state = self.request("repairstart", **CHOICE, proof=proof, launch=launch)
        return state["attempts"][-1]["id"]

    def proposal(self, key, content=None):
        return handoff(self.root, self.registry, self.scope, key, content)

    def run_attempt(self, expected="verified", content=None):
        key = self.start()
        self.assertEqual(self.proposal(key, content or self.change), {"submitted": True})
        self.workers.pop().run()
        item = self.request("repairs")["attempts"][-1]
        self.assertEqual(item["state"], expected, item["reason"])
        self.assertEqual(self.file.read_bytes(), self.before)
        return item

    def apply(self, item, **overrides):
        data = {"attempt": item["id"], "fingerprint": item["fingerprint"], "reviewed": True}
        return self.request("repairapply", **{**data, **overrides})["attempts"][-1]

    def test_disabled_by_default(self):
        disabled = Repairs(self.root, self.registry)
        state = disabled.state(self.scope)
        self.assertFalse(state["enabled"])
        self.assertEqual(state["files"], [])
        with self.assertRaises(ConfigurationError):
            disabled.dispatch("repairpreview", {"id": self.scope[0], "flow": "wholesale", **CHOICE})

    def test_authorization_binds_run_provider_file_and_launch_even_on_retry(self):
        preview = self.request("repairpreview", **CHOICE)
        request = dict(CHOICE, proof=preview["proof"], launch=False)
        for change in (
            {"id": self.regression()["id"]},
            {"flow": "retail"},
            {"provider": "claude"},
            {"file": "lib/orders.js"},
            {"launch": True},
            {"proof": preview["launch_proof"]},
        ):
            with self.subTest(change=list(change)), self.assertRaises(ConfigurationError):
                self.request("repairstart", **{**request, **change})
        self.assertEqual(self.workers, [])
        first = self.request("repairstart", **request)
        self.assertEqual(self.request("repairstart", **request), first)
        with self.assertRaises(ConfigurationError):
            self.request("repairstart", **{**request, "launch": True})
        self.assertEqual(len(self.workers), 1)

    def test_handoff_exposes_only_the_previewed_file_and_failure(self):
        preview = self.request("repairpreview", **CHOICE)
        key = self.start()
        prompt = self.request("repairs")["attempts"][0]["prompt"]
        self.assertIn(f"bisim proposal {self.scope[0]} wholesale {key} --json", prompt)
        self.assertIn("Wholesale, Review, Back, Review, then Confirm purchase", prompt)
        self.assertIn("--submit", prompt)
        self.assertNotIn(self.before.decode(), prompt)
        task = self.proposal(key)
        self.assertEqual(
            task, {**CHOICE, "source": self.before.decode(), "failure": preview["failure"]}
        )
        self.assertEqual(set(task["failure"]), {"flow", "rule", "step", "expected", "actual"})
        self.proposal(key, self.change)
        with self.assertRaises(ConfigurationError):
            self.proposal(key, self.change + "// replaced\n")
        self.request("repairstop", attempt=key)
        with self.assertRaises(ConfigurationError):
            self.proposal(key)

    def test_stop_during_login_prevents_spawning_or_submitting(self):
        key = self.start(launch=True)

        def login(*args):
            self.request("repairstop", attempt=key)
            return True

        with (
            patch("bisim.session._executable", return_value="synthetic"),
            patch("bisim.session._terminal", return_value=([], {})),
            patch("bisim.session._signed_in", side_effect=login) as signed_in,
            patch("bisim.session.subprocess.Popen") as spawn,
        ):
            self.workers.pop().run()
        signed_in.assert_called_once()
        self.assertFalse(spawn.called)
        item = self.request("repairs")["attempts"][0]
        self.assertFalse(item["launched"])
        self.assertIn("revoked", item["reason"])
        with self.assertRaises(ConfigurationError):
            self.proposal(key, self.change)

    def test_stop_during_model_lookup_prevents_opening_a_terminal(self):
        key = self.start(launch=True)

        def lookup(*args):
            self.request("repairstop", attempt=key)
            return ["--model", "account-default"]

        with (
            patch("bisim.session._executable", return_value="synthetic"),
            patch("bisim.session._terminal", return_value=([], {})),
            patch("bisim.session._signed_in", return_value=True),
            patch("bisim.session._codex_default", side_effect=lookup) as default,
            patch("bisim.session.subprocess.Popen") as spawn,
        ):
            self.workers.pop().run()
        default.assert_called_once()
        spawn.assert_not_called()
        item = self.request("repairs")["attempts"][0]
        self.assertFalse(item["launched"])
        self.assertIn("revoked", item["reason"])

    def test_codex_tools_bind_one_launched_task_and_respect_revocation(self):
        from test_protocol import META, message

        from bisim.proposal_tools import ProposalTools

        manual = self.start()
        listing = message("tools/list", {"_meta": META})
        disabled = ProposalTools(self.root, *self.scope, manual)
        self.assertIn("error", disabled.reply(listing))
        self.request("repairstop", attempt=manual)
        key = self.start(launch=True)
        tools = ProposalTools(self.root, *self.scope, key)
        names = [t["name"] for t in tools.reply(listing)["result"]["tools"]]
        self.assertEqual(names, ["read_repair", "submit_repair"])

        def call(name, **data):
            return tools.reply(
                message("tools/call", {"_meta": META, "name": name, "arguments": data})
            )

        for name, data in (
            ("start_comparison", {}),
            ("repairapply", {}),
            ("read_repair", {"path": "other"}),
            ("submit_repair", {"content": self.change, "file": "other"}),
            ("submit_repair", {"content": None}),
        ):
            self.assertIn("error", call(name, **data))
        task = call("read_repair")["result"]["structuredContent"]
        self.assertEqual(task, self.proposal(key))
        self.assertNotIn(key, json.dumps(task))
        for content in (self.change.rstrip("\n"), self.change.replace("\n", "\r\n")):
            self.assertEqual(
                call("submit_repair", content=content)["result"]["structuredContent"],
                {"submitted": True},
            )
        self.assertTrue(call("submit_repair", content="different")["result"]["isError"])
        self.request("repairstop", attempt=key)
        self.assertIn("error", call("read_repair"))
        self.assertIn("error", call("submit_repair", content=self.change))
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_interruption_does_not_reset_the_shared_fifteen_minutes(self):
        with patch("time.time", return_value=self.parent["finished_at"]) as clock:
            self.start()
            clock.return_value += 21
            first = self.request("repairs")["attempts"][0]
            self.assertIn("interrupted", first["reason"])
            self.assertEqual(self.request("repairpreview", **CHOICE)["remaining_seconds"], 879)
            key = self.start()
            clock.return_value += 879
            state = self.request("repairs")
            self.assertIn("15-minute", state["blocked"])
            self.assertEqual(state["attempts"][-1]["state"], "stopped")
            with self.assertRaises(ConfigurationError):
                self.proposal(key, self.change)
            with self.assertRaises(ConfigurationError):
                self.request("repairpreview", **CHOICE)
        self.assertEqual(self.registry.list_runs(), [self.parent])

    def test_same_patch_and_difference_twice_block_another_attempt(self):
        self.browser.amounts = iter([9000, 9000, 10000] * 2)
        for _ in range(2):
            item = self.run_attempt("failed")
            self.assertIsNone(item["suite"])
            self.request("repairdiscard", attempt=item["id"])
        self.assertIn("same patch", self.request("repairs")["blocked"])
        with self.assertRaises(ConfigurationError):
            self.start()
        self.assertEqual(self.registry.get(self.scope[0]), self.parent)

    def test_three_different_failures_exhaust_the_attempt_budget(self):
        self.browser.amounts = iter([9000, 9000, 10000] * 3)
        for i in range(3):
            self.run_attempt("failed", self.change + f"// {i}\n")
        with self.assertRaisesRegex(ConfigurationError, "three"):
            self.start()

    def test_retail_regression_and_incomplete_suite_both_prevent_application(self):
        for amounts, state, reason in (
            (PASS[:-1] + [9000], "failed", "Retail"),
            (PASS[:-2] + [9000], "stopped", "incomplete"),
        ):
            self.browser.amounts = iter(amounts)
            item = self.run_attempt(state)
            self.assertEqual(self.registry.get(item["check"])["exit_code"], 0)
            self.assertIn(reason, item["reason"])
            with self.assertRaises(ConfigurationError):
                self.apply(item)
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_review_and_receipt_retries_do_not_repeat_verification_or_application(self):
        item = self.run_attempt()
        key = item["id"]
        self.assertEqual(self.proposal(key, self.change), {"submitted": True})
        with self.assertRaises(ConfigurationError):
            self.proposal(key, self.change + "// different\n")
        for change in ({"reviewed": False}, {"fingerprint": "0" * 64}):
            with self.assertRaises(ConfigurationError):
                self.apply(item, **change)
        self.assertEqual(self.file.read_bytes(), self.before)
        self.assertEqual(self.apply(item)["state"], "applied")
        # Applying a worktree proposal invalidates its original source snapshot.
        with patch("bisim.repair.restore", side_effect=ConfigurationError("changed")):
            self.assertEqual(self.proposal(key, self.change), {"submitted": True})
        self.assertEqual(self.file.read_bytes(), self.change.encode())
        self.file.write_bytes(b"new work")
        self.assertEqual(self.apply(item)["state"], "applied")
        self.assertEqual(self.file.read_bytes(), b"new work")
        self.assertEqual(len(self.registry.list_runs()), 3)
        self.assertEqual(
            [flow for _, flow in self.browser.calls], ["wholesale"] * 6 + ["retail"] * 3
        )

    def test_conflict_and_discard_preserve_concurrent_edits(self):
        item = self.run_attempt()
        self.file.write_bytes(b"pending")
        self.assertEqual(self.apply(item)["state"], "conflict")
        discarded = self.request("repairdiscard", attempt=item["id"])["attempts"][0]
        self.assertIsNone(discarded["diff"])
        with self.assertRaises(ConfigurationError):
            self.apply(item)
        self.assertEqual(self.file.read_bytes(), b"pending")

    def test_recompute_evidence_instead_of_trusting_cached_pass(self):
        item = self.run_attempt()
        child = self.registry.get(item["suite"])
        child["result"]["cases"][0]["evidence"]["candidate"]["orders"][0]["amount"] += 1
        with self.registry._transaction() as (db, _):
            db.execute(
                "UPDATE runs SET result=? WHERE id=?", (json.dumps(child["result"]), child["id"])
            )
        with self.assertRaises(ConfigurationError):
            self.apply(item)
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_editor_save_after_final_snapshot_survives_application(self):
        from bisim.repair_patch import snapshot

        def racing_snapshot(*args, **kwargs):
            result = snapshot(*args, **kwargs)
            if probe.call_count == 2:
                self.file.write_bytes(b"concurrent save")
            return result

        item = self.run_attempt()
        with patch("bisim.repair_patch.snapshot", side_effect=racing_snapshot) as probe:
            self.assertEqual(self.apply(item)["state"], "conflict")
        self.assertEqual(self.file.read_bytes(), b"concurrent save")

    def test_purged_child_invalidates_review(self):
        item = self.run_attempt()
        self.registry.purge(item["suite"])
        with self.assertRaises(ConfigurationError):
            self.apply(item)
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_unavailable_or_changed_runtime_preserves_the_proposal_without_approval(self):
        for probe in (ConfigurationError("private detail"), {**RUNTIME, "node": "changed"}):
            with patch.object(self.browser, "diagnose", side_effect=[probe]):
                item = self.run_attempt("stopped")
            self.assertIn("runtime", item["reason"])
            self.assertNotIn("private detail", item["reason"])
            self.assertIn("private-marker", item["diff"])
            self.assertIsNone(item["check"])
            self.assertIsNone(item["suite"])
            with self.assertRaises(ConfigurationError):
                self.apply(item)
        self.assertEqual(self.registry.list_runs(), [self.parent])
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_private_proposal_stays_out_of_reports_and_is_erased_with_parent(self):
        item = self.run_attempt()
        self.assertIn("private-marker", item["diff"])
        reports = [self.viewer.dispatch("history", {})]
        for key in (self.scope[0], item["check"], item["suite"]):
            reports.extend(self.viewer.dispatch(op, {"id": key}) for op in ("read", "export"))
            reports.append(self.registry.history(key))
        for text in ("private-marker", item["id"], item["fingerprint"], CHOICE["file"]):
            self.assertNotIn(text, json.dumps(reports))
        self.assertTrue(b"private-marker" in self.registry.path.read_bytes())
        self.registry.purge(self.scope[0])
        self.assertFalse(b"private-marker" in self.registry.path.read_bytes())
        with self.assertRaises(RegistryError):
            self.request("repairs")

    def test_stop_while_queued_cancels_only_the_waiting_check(self):
        blocker, _ = self.registry.register(self.parent["plan"])
        key = self.start()
        self.proposal(key, self.change)

        def stop_once():
            yield self.request("repairstop", attempt=key)

        with patch("bisim.coordinator.time") as clock:
            clock.sleep.side_effect = stop_once()
            self.workers.pop().run()
        item = self.request("repairs")["attempts"][0]
        self.assertEqual(item["state"], "stopped")
        self.assertEqual(self.registry.get(item["check"])["state"], "cancelled")
        self.assertEqual(self.registry.get(blocker["id"]), blocker)
        self.assertIsNone(item["suite"])
        self.assertEqual(self.browser.calls, [])


class FolderTests(Project):
    def test_cancel_or_choose_another_project_without_rebinding_the_original_tab(self):
        other = self.root.parent / "another"
        other.mkdir()
        with (
            Server(self.root, providers=("codex",)) as original,
            patch("bisim.viewer.choose_folder", side_effect=[None, self.root, other]),
            patch("bisim.viewer.webbrowser.open", return_value=True) as browser,
        ):
            self.assertEqual(original.folder(), {"opened": False})
            self.assertEqual(original.folder(), {"opened": False})
            browser.assert_not_called()
            self.assertEqual(original.folder(), {"opened": True})
            (child,) = original.children
            self.assertEqual(browser.call_count, 1)
            self.assertTrue(browser.call_args.args == (child.link() + "project",))
            self.assertNotEqual(original.origin, child.origin)
            self.assertNotEqual(original.session, child.session)
            self.assertEqual(original.review.root, self.root)
            self.assertEqual(child.review.root, other)
            self.assertNotEqual(original.review.registry.path, child.review.registry.path)
        self.assertTrue(child.review.repairs.closed.is_set())
