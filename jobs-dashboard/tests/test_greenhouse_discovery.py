# -*- coding: utf-8 -*-
"""Contract tests for Greenhouse discovery: partial merge, guard, allowlist."""
import json
import sys
import tempfile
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

    def test_truncation_is_incomplete_not_a_hard_refusal(self):
        # 927/8331 = 11.1% failures (2026-12-30 run): incomplete, but the
        # validated found boards must still be written via partial merge.
        reasons = discovery.incomplete_reasons(8331, 927)
        self.assertTrue(any("truncada" in reason for reason in reasons))
        self.assertEqual(discovery.incomplete_reasons(8331, 100), [])
        self.assertEqual(
            discovery.guard_reasons(8331, 166, 185, {"failed": 927}), []
        )

    def test_guard_refuses_complete_shrink_and_empty_seed(self):
        reasons = discovery.guard_reasons(8331, 166, 46, {"failed": 0})
        self.assertTrue(any("cairia" in reason for reason in reasons))
        self.assertEqual(
            discovery.guard_reasons(8331, 166, 170, {"failed": 10}), []
        )
        self.assertTrue(discovery.guard_reasons(8331, 166, 0, {"failed": 0}))
        self.assertTrue(discovery.guard_reasons(8331, 166, 0, {"failed": 927}))

    def test_partial_merge_is_monotonic_and_defers_removals(self):
        previous = {
            "keep": {"board": "keep", "company": "Keep", "brazil_jobs": 2},
            "gone": {"board": "gone", "company": "Gone", "brazil_jobs": 3},
            "empty": {"board": "empty", "company": "Empty", "brazil_jobs": 1},
        }
        results = [
            {"board": "keep", "status": "failed", "error_class": "bloqueio",
             "http_code": 403},
            {"board": "gone", "status": "not_found", "http_code": 404},
            {"board": "empty", "status": "no_brazil"},
            {"board": "newco", "status": "found", "company": "NewCo",
             "brazil_jobs": 5},
            {"board": "blocked", "status": "failed", "error_class": "bloqueio",
             "http_code": 429},
        ]
        companies, stats = discovery.merge_seed(previous, results, complete=False)
        boards = [c["board"] for c in companies]
        self.assertEqual(boards, ["empty", "gone", "keep", "newco"])
        self.assertGreaterEqual(len(companies), len(previous))
        self.assertEqual(stats["new_found"], 1)
        self.assertEqual(stats["removed_confirmed"], 2)
        self.assertEqual(stats["removed_deferred"], 2)
        self.assertEqual(stats["failure_codes"], {"403": 1, "429": 1})

    def test_complete_merge_counts_removals_without_deferring(self):
        previous = {"gone": {"board": "gone", "company": "Gone"}}
        results = [{"board": "gone", "status": "not_found", "http_code": 404}]
        companies, stats = discovery.merge_seed(previous, results, complete=True)
        self.assertEqual(companies, [])
        self.assertEqual(stats["removed_confirmed"], 1)
        self.assertEqual(stats["removed_deferred"], 0)

    def test_allowlist_unioned_and_deduplicated(self):
        payload = {
            "boards": [{"board": "Kunumi"}, {"board": "kunumi"},
                       {"board": "stone"}],
            "excluded": [{"board": "c6bank", "reason": "required board"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "allowlist.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            allowlist = discovery.load_allowlist(path)
        self.assertEqual(allowlist, {"kunumi"})
        candidates = discovery.candidate_union(
            ["kunumi", "capco"], {"capco": {}}, allowlist | {"mobiauto"})
        self.assertEqual(candidates, ["capco", "kunumi", "mobiauto"])

    def test_versioned_allowlist_excludes_already_collected_boards(self):
        allowlist = discovery.load_allowlist()
        self.assertIn("kunumi", allowlist)
        for board in ("c6bank", "xpinc", "inter", "gympass", "getnet",
                      "enforce", "infojobstone"):
            self.assertNotIn(board, allowlist)

    def test_validate_board_403_retry_only_in_second_pass(self):
        blocked = urllib.error.HTTPError(
            "https://example.invalid", 403, "forbidden", None, None)
        with patch.object(discovery, "http_get_json",
                          side_effect=blocked) as mocked:
            result = discovery.validate_board("capco", 12)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["http_code"], 403)
        self.assertNotIn(403, mocked.call_args.kwargs["retry_http_codes"])
        with patch.object(discovery, "http_get_json",
                          side_effect=blocked) as mocked:
            discovery.validate_board("capco", 12, retry_blocked=True)
        self.assertIn(403, mocked.call_args.kwargs["retry_http_codes"])
        self.assertGreaterEqual(
            mocked.call_args.kwargs["backoff"], 10.0)

    def test_retry_failed_second_pass_recovers_and_keeps_failures(self):
        results = [
            {"board": "a", "status": "failed", "error_class": "bloqueio",
             "http_code": 403},
            {"board": "b", "status": "failed", "error_class": "bloqueio",
             "http_code": 403},
            {"board": "c", "status": "found", "company": "C", "brazil_jobs": 1},
        ]
        retried = {
            "a": {"board": "a", "status": "found", "company": "A",
                  "brazil_jobs": 2},
            "b": {"board": "b", "status": "failed",
                  "error_class": "bloqueio", "http_code": 403},
        }
        with patch.object(
            discovery, "validate_board",
            side_effect=lambda board, timeout, limiter=None,
            retry_blocked=False: retried[board],
        ):
            merged, retry_stats = discovery.retry_failed(
                results, 12, pause_seconds=0, max_rps=1000, workers=1)
        self.assertEqual(retry_stats, {"attempted": 2, "recovered": 1})
        self.assertEqual([r["status"] for r in merged],
                         ["found", "failed", "found"])

    def test_rate_limiter_paces_request_starts(self):
        now = [0.0]
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        limiter = discovery.RateLimiter(
            2.0, clock=lambda: now[0], sleep=fake_sleep)
        limiter.wait()
        limiter.wait()
        limiter.wait()
        self.assertEqual(sleeps, [0.5, 0.5])
        discovery.RateLimiter(0).wait()  # disabled pacing never sleeps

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
