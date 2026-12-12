"""Do not publish new/unvalidated fields, including after a storage fault."""

import copy
import unittest
from pathlib import Path

from bisim.comparison import compare
from bisim.disclosure import check_payload, public_report
from bisim.project import make_plan, resolve
from bisim.source import ConfigurationError


class DisclosureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sources = resolve(
            Path.cwd(), {"folder": "examples/store", "reference": "4968138", "candidate": "1c9ef49"}
        )
        plan = make_plan(
            sources,
            "private-marker",
            "compare",
            ["wholesale"],
            [],
            {
                "image": "sha256:" + "1" * 64,
                "node": "v24.0.1",
                "chromium": "154.0.2.3",
                "reader": "sqlite",
                "network": "loopback",
                "privileged": False,
            },
        )
        sample = {
            "review": 9000,
            "confirmation": 9000,
            "orders": [{"amount": 9000, "quantity": 1, "sku": "SKU-01", "currency": "USD"}],
        }
        case = compare("wholesale", sample, sample, sample)
        cls.record = {
            "plan": plan,
            "id": "a" * 32,
            "state": "finished",
            "stage": "finished",
            "result": {"cases": [case], "verdict": "pass"},
        }

    def test_only_declared_fields_leave_the_project(self):
        self.assertNotIn("private-marker", str(public_report(self.record)))
        for field in ("notes", "reason", "first_difference", "evidence", "coverage"):
            row = copy.deepcopy(self.record)
            row["result"]["cases"][0][field] = "private-marker"
            with self.subTest(field=field), self.assertRaisesRegex(ConfigurationError, "withheld"):
                public_report(row)

    def test_reader_and_private_metadata_fail_closed(self):
        for key in ("issue", "trace", "orders", "screenshot"):
            row = copy.deepcopy(self.record)
            row["result"]["cases"][0]["evidence"]["reference"][key] = (
                "invalid_evidence" if key == "issue" else [{"private-marker": 1}]
            )
            with self.assertRaises(ConfigurationError):
                public_report(row)
        for payload in [
            {"events": [{"sequence": 1, "stage": "private-marker"}]},
            {"verdict": "private-marker"},
            {"first_difference": {"actual": "private-marker"}},
            {"review": "private-marker"},
        ]:
            with self.assertRaises(ConfigurationError):
                check_payload(payload)
