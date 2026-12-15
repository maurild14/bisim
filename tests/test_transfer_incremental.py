"""One bounded PostgreSQL profile. No live databases are required for decoder tests."""

import os
import unittest
from unittest.mock import patch

from bisim import transfer_incremental as replay
from bisim.source import ConfigurationError

LOG = """0/30|4|BEGIN 4
0/30|4|table public.loans: DELETE: copy[integer]:18
0/40|4|table public.loans: INSERT: copy[integer]:20 borrower[integer]:4
0/50|4|COMMIT 4
0/20|3|BEGIN 3
0/20|3|table public.loans: UPDATE: copy[integer]:17 borrower[integer]:32
0/50|3|table public.loans: UPDATE: old-key: copy[integer]:19 new-tuple: copy[integer]:21 borrower[integer]:2
0/60|3|COMMIT 3"""


class IncrementalTests(unittest.TestCase):
    def test_overlap_is_ordered_by_commit(self):
        batches = replay._transactions(LOG, "0/20", "0/70")
        self.assertEqual(
            batches,
            [
                ("0/50", (("delete", (18,)), ("insert", (20, 4)))),
                ("0/60", (("update", (17, 32)), ("move", (19, 21, 2)))),
            ],
        )

    def test_malformed_or_partial_history_stops_replay(self):
        for log in (
            "",
            LOG.rsplit("\n", 1)[0],
            LOG.split("COMMIT 4\n")[1],
            LOG.replace("0/60", "0/80"),
            LOG.replace("0/40", "0/21"),
            LOG.replace("0/60", "0/50"),
            LOG.replace("0/20", "0/10"),
            LOG.replace("0/20", "'"),
            LOG.replace("|3|table", "|4|table"),
            LOG.replace("public.loans", "public.other"),
            LOG.replace("]:4", "]:4;"),
            LOG.replace("DELETE:", "TRUNCATE:"),
            LOG + "\n" + LOG,
        ):
            with self.subTest(log=log), self.assertRaises(replay.Incomplete):
                replay._transactions(log, "0/20", "0/70")

    def test_unavailable_evidence(self):
        for catalog, state, reason in (
            ("changed", "0/20|t|t", "schema_drift"),
            ("original", "0/20|t|f", "unfenced_writer"),
            ("original", "0/20|f|t", "retention_limit"),
            ("original", "0/40|t|t", "history_gap"),
            ("original", "private detail|t|t", "invalid_boundary"),
            ("original", "", "history_gap"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(replay.Incomplete, reason):
                responses = {replay._CATALOG: catalog, replay._FENCE: state}
                replay._boundary(responses.get, "0/20", "original")

    def test_untrusted_settings_and_diagnostics(self):
        with patch.object(replay, "_docker", return_value="tcp://invalid") as docker:
            self.assertEqual(replay.run("clean")["reason"], "local_engine_required")
            docker.assert_called_once()
        with patch.object(replay, "_docker", side_effect=ConfigurationError("private detail")):
            report = replay.run("gap")
            self.assertNotIn("private", str(report))
            self.assertEqual(report["verdict"], "inconclusive")
        with self.assertRaises(ConfigurationError):
            replay.run("unsupported")


@unittest.skipUnless(
    os.getenv("BISIM_INCREMENTAL_E2E") == "1", "Requires local PostgreSQL 18 image"
)
class IncrementalLiveTests(unittest.TestCase):
    def test_restart_deduplicates_first_commit(self):
        report = replay.run("clean")
        self.assertEqual(report["verdict"], "pass", report)
        self.assertEqual(report["recommendation"], "hold")
        self.assertTrue(report["control_matched"])
        self.assertEqual(report["redeliveries"], 1)
        self.assertEqual(report["rows"], 3)
        self.assertEqual(report["acknowledged_lsn"], report["fence_lsn"])
        positions = [report["snapshot_lsn"], *report["commit_lsns"], report["fence_lsn"]]
        self.assertEqual(len(positions), 4)
        values = list(map(replay._position, positions))
        self.assertEqual(values, sorted(set(values)))

    def test_advanced_slot_cannot_resume(self):
        report = replay.run("gap")
        self.assertEqual(report["reason"], "history_gap", report)
        self.assertEqual(report["verdict"], "inconclusive")
        self.assertEqual(report["recommendation"], "hold")
        self.assertNotIn("acknowledged_lsn", report)
        self.assertLess(
            replay._position(report["requested_lsn"]), replay._position(report["slot_lsn"])
        )
