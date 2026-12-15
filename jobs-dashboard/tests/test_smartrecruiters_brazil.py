# -*- coding: utf-8 -*-
"""Contract tests for the global SmartRecruiters Brazil collector."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

from sources import smartrecruiters_brazil  # noqa: E402


class SmartRecruitersBrazilTests(unittest.TestCase):
    def test_discovery_extracts_unique_companies_from_job_links(self):
        markup = """
        <a href="https://jobs.smartrecruiters.com/RedBull/744000150145852-head-de-execucao-e-merchandising-">
          Head de Execução
        </a>
        <a href="/RedBull/744000150145852-head-de-execucao-e-merchandising-">
          duplicate
        </a>
        <a href="/OtherCompany/123456789-analista-de-dados">
          Analista
        </a>
        <a href="/careers">careers</a>
        """
        self.assertEqual(
            smartrecruiters_brazil.discover_companies(markup),
            ["RedBull", "OtherCompany"],
        )

    def test_catalog_paginates_filters_brazil_and_builds_canonical_url(self):
        pages = [
            {
                "content": [
                    {
                        "id": "br-1",
                        "name": "Head de Execução",
                        "location": {
                            "city": "São Paulo",
                            "region": "SP",
                            "country": "Brazil",
                        },
                    },
                    {
                        "id": "de-1",
                        "name": "Software Engineer",
                        "location": {
                            "city": "Stuttgart",
                            "region": "BW",
                            "country": "Germany",
                        },
                    },
                ],
                "totalFound": 3,
            },
            {
                "content": [
                    {
                        "id": "br-2",
                        "name": "Analista de Dados",
                        "location": {
                            "city": "Campinas",
                            "region": "SP",
                            "countryCode": "BR",
                        },
                    },
                ],
                "totalFound": 3,
            },
        ]
        with patch.object(smartrecruiters_brazil, "SMARTRECRUITERS_PAGE_SIZE", 2), \
             patch.object(smartrecruiters_brazil, "get_json", side_effect=pages) as request:
            scan = smartrecruiters_brazil._company_scan("RedBull")
            rows = scan["rows"]
        self.assertEqual(scan["status"], "complete")

        self.assertEqual([row["native_id"] for row in rows], ["br-1", "br-2"])
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(
            rows[0]["url"],
            "https://jobs.smartrecruiters.com/RedBull/br-1-head-de-execucao",
        )
        self.assertEqual(request.call_count, 2)
        self.assertIn("country=br", request.call_args_list[0].args[0])
        self.assertIn("limit=2&offset=0", request.call_args_list[0].args[0])
        self.assertIn("limit=2&offset=2", request.call_args_list[1].args[0])

    def test_fetch_isolates_company_failure_and_reports_partial(self):
        good = {
            "source": "smartrecruiters_brazil",
            "native_id": "br-1",
            "title": "Head de Execução",
            "company": "RedBull",
            "url": "https://jobs.smartrecruiters.com/RedBull/br-1-head-de-execucao",
        }

        def scan(company, budget=None):
            if company == "BrokenCompany":
                return {
                    "company": company, "rows": [], "status": "incomplete",
                    "reasons": ["fetch_failed: upstream unavailable"],
                    "invalid": 0, "attempts": 1,
                }
            return {
                "company": company, "rows": [good], "status": "complete",
                "reasons": [], "invalid": 0, "attempts": 1,
            }

        with patch.object(
            smartrecruiters_brazil,
            "discover_search_companies",
            return_value=["RedBull", "BrokenCompany", "RedBull"],
        ), patch.object(
            smartrecruiters_brazil, "load_seed_companies", return_value=[]
        ), patch.object(
            smartrecruiters_brazil, "_company_scan", side_effect=scan
        ):
            with self.assertRaises(
                smartrecruiters_brazil.SmartRecruitersPartialError
            ) as context:
                smartrecruiters_brazil.fetch()

        # Valid rows of the healthy company survive; the failed company is
        # isolated and the result is partial, never success.
        self.assertEqual(context.exception.rows, [good])
        health = context.exception.smartrecruiters_health
        self.assertFalse(health["complete"])
        self.assertEqual(health["incomplete_companies"], ["BrokenCompany"])
        self.assertEqual(health["seed_candidates"], [["RedBull", 1]])

    def test_multi_keyword_discovery_unions_and_deduplicates_companies(self):
        def payload(identifier, country="br"):
            return {"content": [{
                "id": "1",
                "company": {"identifier": identifier},
                "location": {"country": country},
            }]}

        pages = [
            payload("Accor"),
            payload("accor"),  # same company via another keyword
            payload("Eurofins"),
            payload("ForeignCo", country="de"),  # not Brazil: excluded
        ]
        with patch.object(
            smartrecruiters_brazil, "get_json", side_effect=pages
        ):
            companies = smartrecruiters_brazil.discover_search_companies(
                keywords=("brazil", "curitiba", "analista", "vaga")
            )
        self.assertEqual(companies, ["Accor", "Eurofins"])

    def test_seed_union_keeps_company_outside_window_and_excludes_bosch(self):
        merged = smartrecruiters_brazil.merge_companies(
            ["Accor", "BoschGroup", "SeedOnly"],
            ["accor", "NewCo", "boschgroup"],
        )
        self.assertEqual(merged, ["Accor", "SeedOnly", "NewCo"])

    def test_budget_exhausted_mid_company_keeps_rows_and_records_truncation(self):
        smartrecruiters_brazil.LAST_TRUNCATIONS.clear()
        page = {
            "content": [{
                "id": "br-1",
                "name": "Analista",
                "location": {"city": "São Paulo", "country": "br"},
            }],
            "totalFound": 500,
        }
        budget = [smartrecruiters_brazil.MAX_CATALOG_REQUESTS - 1]
        with patch.object(
            smartrecruiters_brazil, "get_json", return_value=page
        ):
            scan = smartrecruiters_brazil._company_scan("Accor", budget)
        self.assertEqual(scan["status"], "incomplete")
        self.assertIn("budget_exhausted", scan["reasons"])
        self.assertEqual(
            [row["native_id"] for row in scan["rows"]], ["br-1"]
        )

    @staticmethod
    def _entry(native_id, title="Analista", country="br"):
        return {
            "id": native_id,
            "name": title,
            "location": {"city": "São Paulo", "country": country},
        }

    def _scan_with_pages(self, pages, page_size=2, budget=None):
        with patch.object(
            smartrecruiters_brazil, "SMARTRECRUITERS_PAGE_SIZE", page_size
        ), patch.object(
            smartrecruiters_brazil, "get_json", side_effect=pages
        ) as request:
            scan = smartrecruiters_brazil._company_scan("Accor", budget)
        return scan, request

    def test_frontier_growth_rescans_from_zero_without_loop_or_mixing(self):
        pages = [
            # Attempt 1: total grows mid-scan; pages must not be combined.
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
            {"content": [self._entry("3")], "totalFound": 4},
            # Attempt 2: stable frontier, full rescan from offset 0.
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 4},
            {"content": [self._entry("3"), self._entry("4")], "totalFound": 4},
        ]
        scan, request = self._scan_with_pages(pages)
        self.assertEqual(scan["status"], "complete")
        self.assertEqual(scan["attempts"], 2)
        self.assertEqual(
            [row["native_id"] for row in scan["rows"]],
            ["1", "2", "3", "4"],
        )
        offsets = [
            call.args[0].rsplit("offset=", 1)[1]
            for call in request.call_args_list
        ]
        self.assertEqual(offsets, ["0", "2", "0", "2"])

    def test_total_shrink_is_incomplete_after_bounded_rescans(self):
        attempt = [
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
            {"content": [self._entry("3")], "totalFound": 2},
        ]
        scan, request = self._scan_with_pages(attempt * 2)
        self.assertEqual(scan["status"], "incomplete")
        self.assertEqual(
            scan["attempts"],
            smartrecruiters_brazil.CATALOG_SCAN_MAX_ATTEMPTS,
        )
        self.assertEqual(request.call_count, 4)
        self.assertTrue(
            any("total_changed" in reason for reason in scan["reasons"])
        )

    def test_same_total_swap_detectable_by_repeated_id(self):
        attempt = [
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
            # Same total, but id 2 repeats: an entry was swapped out.
            {"content": [self._entry("2")], "totalFound": 3},
        ]
        scan, _request = self._scan_with_pages(attempt * 2)
        self.assertEqual(scan["status"], "incomplete")
        self.assertTrue(
            any("duplicate_id" in reason for reason in scan["reasons"])
        )

    def test_same_total_swap_without_repeated_id_is_declared_limitation(self):
        # Entry 3 was swapped for 4 between requests: same total, no
        # repeated ID, so no offset scan can detect it.  The result is
        # "complete" only in the declared sense of SNAPSHOT_LIMITATION.
        pages = [
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
            {"content": [self._entry("4")], "totalFound": 3},
        ]
        scan, _request = self._scan_with_pages(pages)
        self.assertEqual(scan["status"], "complete")
        self.assertIn(
            "não garante conjunto coerente",
            smartrecruiters_brazil.SNAPSHOT_LIMITATION,
        )
        self.assertIn("indetectável", smartrecruiters_brazil.SNAPSHOT_LIMITATION)

    def test_invalid_entry_is_partial_and_does_not_block_pages(self):
        pages = [
            {
                "content": [self._entry("1"), self._entry("2", title="")],
                "totalFound": 3,
            },
            {"content": [self._entry("3")], "totalFound": 3},
        ]
        scan, request = self._scan_with_pages(pages)
        self.assertEqual(scan["status"], "partial")
        self.assertEqual(scan["invalid"], 1)
        self.assertEqual(
            [row["native_id"] for row in scan["rows"]], ["1", "3"]
        )
        # Both pages were read; no rescan for a deterministic invalid.
        self.assertEqual(request.call_count, 2)
        self.assertEqual(scan["attempts"], 1)

    def test_fetch_failure_mid_company_keeps_rows_and_marks_incomplete(self):
        pages = [
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
            RuntimeError("upstream unavailable"),
        ]
        scan, _request = self._scan_with_pages(pages)
        self.assertEqual(scan["status"], "incomplete")
        self.assertEqual(
            [row["native_id"] for row in scan["rows"]], ["1", "2"]
        )

    def test_fetch_writes_no_state_and_seed_candidates_ride_in_health(self):
        good = {
            "source": "smartrecruiters_brazil",
            "native_id": "br-1",
            "title": "Analista",
            "company": "Accor",
            "url": "https://jobs.smartrecruiters.com/Accor/br-1-analista",
        }
        scan = {
            "company": "Accor", "rows": [good], "status": "complete",
            "reasons": [], "invalid": 0, "attempts": 1,
        }
        with patch.object(
            smartrecruiters_brazil,
            "discover_search_companies",
            return_value=["Accor"],
        ), patch.object(
            smartrecruiters_brazil, "load_seed_companies", return_value=[]
        ), patch.object(
            smartrecruiters_brazil, "_company_scan", return_value=scan
        ), patch.object(
            smartrecruiters_brazil, "_persist_seed"
        ) as persist:
            rows = smartrecruiters_brazil.fetch()
        # Dry-run/validation safety: fetch itself never writes the seed.
        persist.assert_not_called()
        self.assertEqual(rows, [good])
        self.assertTrue(rows.smartrecruiters_health["complete"])
        self.assertEqual(
            rows.smartrecruiters_health["seed_candidates"], [["Accor", 1]]
        )

    def test_persist_seed_candidates_only_from_health(self):
        with tempfile.TemporaryDirectory() as temporary:
            seed = Path(temporary) / "seed.json"
            added = smartrecruiters_brazil.persist_seed_candidates(
                {"seed_candidates": [["Accor", 3], ["BoschGroup", 9]]},
                path=seed,
            )
            payload = json.loads(seed.read_text(encoding="utf-8"))
        self.assertEqual(added, 1)
        self.assertEqual(
            [entry["identifier"] for entry in payload["companies"]],
            ["Accor"],
        )

    def test_company_not_started_by_budget_is_incomplete_not_dropped(self):
        good = {
            "source": "smartrecruiters_brazil",
            "native_id": "br-1",
            "title": "Analista",
            "company": "Accor",
            "url": "https://jobs.smartrecruiters.com/Accor/br-1-analista",
        }

        def scan(company, budget):
            budget[0] = smartrecruiters_brazil.MAX_CATALOG_REQUESTS
            return {
                "company": company, "rows": [good], "status": "complete",
                "reasons": [], "invalid": 0, "attempts": 1,
            }

        with patch.object(
            smartrecruiters_brazil,
            "discover_search_companies",
            return_value=["Accor", "Eurofins"],
        ), patch.object(
            smartrecruiters_brazil, "load_seed_companies", return_value=[]
        ), patch.object(
            smartrecruiters_brazil, "_company_scan", side_effect=scan
        ):
            with self.assertRaises(
                smartrecruiters_brazil.SmartRecruitersPartialError
            ) as context:
                smartrecruiters_brazil.fetch()
        health = context.exception.smartrecruiters_health
        self.assertEqual(context.exception.rows, [good])
        self.assertEqual(len(health["incomplete_companies"]), 1)
        pending = health["incomplete_companies"][0]
        self.assertEqual(
            health["companies"][pending]["reasons"],
            ["not_started_budget"],
        )

    def test_rotation_advances_without_persistent_offset(self):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        companies = ["C", "A", "B"]
        starts = [smartrecruiters_brazil.rotate_companies(
            companies, now + timedelta(days=i))[0] for i in range(3)]
        self.assertEqual(set(starts), set(companies))
        self.assertEqual(companies, ["C", "A", "B"])

    def test_invalid_keyword_payload_is_recorded_as_failure(self):
        smartrecruiters_brazil.LAST_TRUNCATIONS.clear()
        with patch.object(smartrecruiters_brazil, "get_json", return_value={}):
            with self.assertRaises(RuntimeError):
                smartrecruiters_brazil.discover_search_companies(["brasil"])
        self.assertEqual(smartrecruiters_brazil.LAST_TRUNCATIONS[0]["kind"],
                         "discovery_keyword_failed")

    def test_discovery_keyword_failure_makes_result_partial(self):
        good = {
            "source": "smartrecruiters_brazil",
            "native_id": "br-1",
            "title": "Analista",
            "company": "Accor",
            "url": "https://jobs.smartrecruiters.com/Accor/br-1-analista",
        }
        scan = {
            "company": "Accor", "rows": [good], "status": "complete",
            "reasons": [], "invalid": 0, "attempts": 1,
        }

        def discover():
            smartrecruiters_brazil._record_truncation(
                "discovery_keyword_failed", "'vaga': timeout"
            )
            return ["Accor"]

        with patch.object(
            smartrecruiters_brazil,
            "discover_search_companies",
            side_effect=discover,
        ), patch.object(
            smartrecruiters_brazil, "load_seed_companies", return_value=[]
        ), patch.object(
            smartrecruiters_brazil, "_company_scan", return_value=scan
        ):
            with self.assertRaises(
                smartrecruiters_brazil.SmartRecruitersPartialError
            ) as context:
                smartrecruiters_brazil.fetch()
        self.assertEqual(context.exception.rows, [good])
        self.assertFalse(
            context.exception.smartrecruiters_health["complete"]
        )
        self.assertEqual(
            context.exception.smartrecruiters_health[
                "incomplete_companies"
            ],
            [],
        )

    def test_invalid_discovery_items_mark_fetch_partial_and_keep_valid_company(self):
        good = self._entry("1")
        payload = {"content": [
            {"location": {"country": "br"}, "company": {"identifier": "Accor"}},
            {"location": {"country": "de"}, "company": {"identifier": "Foreign"}},
            None,
            {"company": {"identifier": "MissingLocation"}},
            {"location": {"country": "br"}, "company": {}},
        ]}
        discover = smartrecruiters_brazil.discover_search_companies
        with patch.object(smartrecruiters_brazil, "get_json", return_value=payload), \
             patch.object(smartrecruiters_brazil, "load_seed_companies", return_value=[]), \
             patch.object(smartrecruiters_brazil, "_company_scan", return_value={
                 "company": "Accor", "rows": [smartrecruiters_brazil._row("Accor", good)],
                 "status": "complete", "reasons": [], "invalid": 0, "attempts": 1,
             }) as scan:
            with self.assertRaises(smartrecruiters_brazil.SmartRecruitersPartialError) as ctx:
                # Default keyword arguments are bound at definition time.
                with patch.object(smartrecruiters_brazil, "discover_search_companies",
                    side_effect=lambda: discover(("brazil",))):
                    smartrecruiters_brazil.fetch()
        self.assertEqual(len(ctx.exception.rows), 1)
        self.assertFalse(ctx.exception.smartrecruiters_health["complete"])
        scan.assert_called_once()
        self.assertEqual(scan.call_args.args[0], "Accor")

    def test_foreign_discovery_item_is_filtered_without_partial_warning(self):
        smartrecruiters_brazil.LAST_TRUNCATIONS.clear()
        payload = {"content": [{"location": {"country": "de"},
                                 "company": {"identifier": "Foreign"}}]}
        with patch.object(smartrecruiters_brazil, "get_json", return_value=payload):
            self.assertEqual(smartrecruiters_brazil.discover_search_companies(("vaga",)), [])
        self.assertEqual(smartrecruiters_brazil.LAST_TRUNCATIONS, [])

    def test_page_cap_is_incomplete_not_silent_truncation(self):
        pages = [
            {"content": [self._entry("1"), self._entry("2")], "totalFound": 3},
        ]
        with patch.object(
            smartrecruiters_brazil, "MAX_PAGES_PER_COMPANY", 1
        ):
            scan, request = self._scan_with_pages(pages)
        self.assertEqual(scan["status"], "incomplete")
        self.assertIn("page_cap_exceeded", scan["reasons"])
        self.assertEqual(request.call_count, 1)

    def test_accumulated_seed_has_at_least_baseline_without_boschgroup(self):
        companies = smartrecruiters_brazil.load_seed_companies()
        self.assertGreaterEqual(len(companies), 59)
        self.assertNotIn(
            "boschgroup", {company.casefold() for company in companies}
        )
        self.assertIn("Accor", companies)


if __name__ == "__main__":
    unittest.main()
