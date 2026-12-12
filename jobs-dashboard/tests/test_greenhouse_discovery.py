# -*- coding: utf-8 -*-
"""Contract tests for the Greenhouse Brazil discovery guard and seed union."""
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import discover_greenhouse_br as discovery  # noqa: E402


class GreenhouseDiscoveryTests(unittest.TestCase):
    def test_union_keeps_previous_board_that_only_failed_on_network(self):
        previous = {
            "capco": {"board": "capco", "company": "Capco", "brazil_jobs": 162},
            "gone": {"board": "gone", "company": "Gone", "brazil_jobs": 3},
            "empty": {"board": "empty", "company": "Empty", "brazil_jobs": 1},
        }
        results = [
            {"board": "capco", "status": "failed", "error_class": "bloqueio"},
            {"board": "gone", "status": "not_found"},
            {"board": "empty", "status": "no_brazil"},
            {"board": "newco", "status": "found", "company": "NewCo",
             "brazil_jobs": 5},
        ]
        companies, stats = discovery.merge_seed(previous, results)
        self.assertEqual([c["board"] for c in companies], ["capco", "newco"])
        self.assertEqual(stats["kept_after_failure"], 1)
        self.assertEqual(stats["failure_classes"], {"bloqueio": 1})

    def test_guard_refuses_truncated_discovery_and_seed_shrink(self):
        stats = {"failed": 500}
        reasons = discovery.guard_reasons(8331, 166, 166, stats)
        self.assertTrue(any("truncada" in reason for reason in reasons))
        reasons = discovery.guard_reasons(8331, 166, 46, {"failed": 0})
        self.assertTrue(any("cairia" in reason for reason in reasons))
        self.assertEqual(
            discovery.guard_reasons(8331, 166, 170, {"failed": 10}), []
        )
        self.assertTrue(discovery.guard_reasons(8331, 166, 0, {"failed": 0}))

    def test_validate_board_classifies_404_and_network_failure(self):
        not_found = urllib.error.HTTPError(
            "https://example.invalid", 404, "not found", None, None
        )
        with patch.object(discovery, "http_get_json", side_effect=not_found):
            self.assertEqual(
                discovery.validate_board("gone", 12)["status"], "not_found"
            )
        with patch.object(
            discovery, "http_get_json", side_effect=TimeoutError("slow")
        ):
            result = discovery.validate_board("capco", 12)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_class"], "timeout")

    def test_invalid_payload_preserves_previous_seed(self):
        for payload in (None, {}, {"jobs": None}, {"jobs": [None]},
                        {"jobs": [{"location": None}]}):
            with self.subTest(payload=payload), patch.object(
                discovery, "http_get_json", return_value=payload
            ):
                result = discovery.validate_board("capco", 12)
                self.assertEqual(result["status"], "failed")
                companies, _ = discovery.merge_seed(
                    {"capco": {"board": "capco"}}, [result])
                self.assertEqual([c["board"] for c in companies], ["capco"])

    def test_validate_board_found_and_no_brazil(self):
        payload = {"jobs": [
            {"company_name": "Capco",
             "location": {"name": "São Paulo, Brazil"}},
            {"company_name": "Capco",
             "location": {"name": "London, UK"}},
        ]}
        with patch.object(discovery, "http_get_json", return_value=payload):
            result = discovery.validate_board("capco", 12)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["brazil_jobs"], 1)
        with patch.object(
            discovery, "http_get_json",
            return_value={"jobs": [
                {"company_name": "X", "location": {"name": "London, UK"}}
            ]},
        ):
            self.assertEqual(
                discovery.validate_board("x", 12)["status"], "no_brazil"
            )


if __name__ == "__main__":
    unittest.main()
