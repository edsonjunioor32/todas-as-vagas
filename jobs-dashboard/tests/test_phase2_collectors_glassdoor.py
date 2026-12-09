# -*- coding: utf-8 -*-
"""Testes TDD da Fase 2 para coletores (_rendered, workday, infojobs, quickin, linkedin, glassdoor)."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))
sys.path.insert(0, str(ROOT / "tools"))

import collect_linkedin  # noqa: E402
import glassdoor  # noqa: E402
import glassdoor_catalog  # noqa: E402
import glassdoor_common  # noqa: E402
import glassdoor_profiles  # noqa: E402
from sources import _rendered, infojobs, quickin, workday  # noqa: E402


class RenderedPaginationTests(unittest.TestCase):
    def test_empty_first_page_fails_within_initial_timeout(self):
        fake_driver = MagicMock()
        fake_driver.current_url = "https://board.example/jobs"
        clock = [0.0]

        def fake_monotonic():
            return clock[0]

        def fake_sleep(seconds):
            clock[0] += seconds

        with patch.object(_rendered, "_webdriver", return_value=fake_driver), \
             patch.object(_rendered, "_close_driver"), \
             patch.object(_rendered, "_visible_links", return_value=[]), \
             patch.object(_rendered.time, "monotonic", side_effect=fake_monotonic), \
             patch.object(_rendered.time, "sleep", side_effect=fake_sleep):
            with self.assertRaises(RuntimeError):
                _rendered.rendered_paginated_links(
                    "https://board.example/jobs",
                    r"/jobs/\d+",
                    timeout=120,
                    initial_timeout=5,
                )
        # Must stop around initial_timeout (5s), not wait full 120s.
        self.assertLessEqual(clock[0], 10.0)

    def test_noop_next_click_stops_within_page_change_timeout_and_keeps_page_one(self):
        fake_driver = MagicMock()
        fake_driver.current_url = "https://board.example/jobs"
        page1 = [("https://board.example/jobs/1", "Dev Python")]
        clock = [0.0]

        def fake_monotonic():
            return clock[0]

        def fake_sleep(seconds):
            clock[0] += seconds

        with patch.object(_rendered, "_webdriver", return_value=fake_driver), \
             patch.object(_rendered, "_close_driver"), \
             patch.object(_rendered, "_visible_links", return_value=page1), \
             patch.object(_rendered, "_next_pagination_control", return_value=object()), \
             patch.object(_rendered.time, "monotonic", side_effect=fake_monotonic), \
             patch.object(_rendered.time, "sleep", side_effect=fake_sleep):
            links = _rendered.rendered_paginated_links(
                "https://board.example/jobs",
                r"/jobs/\d+",
                timeout=120,
                page_change_timeout=4,
            )
        self.assertEqual(links, page1)
        self.assertLessEqual(clock[0], 8.0)

    def test_deadline_expiry_on_page_two_returns_collected_links(self):
        fake_driver = MagicMock()
        fake_driver.current_url = "https://board.example/jobs"
        page1 = [("https://board.example/jobs/1", "Dev Python")]
        calls = {"visible": 0}
        clock = [0.0]

        def fake_monotonic():
            return clock[0]

        def fake_sleep(seconds):
            clock[0] += seconds

        def fake_visible(_driver, _pattern):
            calls["visible"] += 1
            if calls["visible"] == 1:
                return page1
            # Simulate page transition changing URL while page 2 stays empty past deadline
            fake_driver.current_url = "https://board.example/jobs?page=2"
            clock[0] = 200.0
            return []

        with patch.object(_rendered, "_webdriver", return_value=fake_driver), \
             patch.object(_rendered, "_close_driver"), \
             patch.object(_rendered, "_visible_links", side_effect=fake_visible), \
             patch.object(_rendered, "_next_pagination_control", return_value=object()), \
             patch.object(_rendered.time, "monotonic", side_effect=fake_monotonic), \
             patch.object(_rendered.time, "sleep", side_effect=fake_sleep):
            links = _rendered.rendered_paginated_links(
                "https://board.example/jobs",
                r"/jobs/\d+",
                timeout=120,
                page_change_timeout=4,
            )
        self.assertEqual(links, page1)


class WorkdayThrottlingTests(unittest.TestCase):
    def test_workday_serializes_same_cluster_and_uses_polite_backoff(self):
        active_wd3 = 0
        max_concurrent_wd3 = 0
        guard = threading.Lock()
        captured_kwargs = []

        def fake_post_json(url, data, **kwargs):
            nonlocal active_wd3, max_concurrent_wd3
            captured_kwargs.append(kwargs)
            with guard:
                active_wd3 += 1
                max_concurrent_wd3 = max(max_concurrent_wd3, active_wd3)
            time.sleep(0.05)
            with guard:
                active_wd3 -= 1
            return {
                "total": 1,
                "jobPostings": [{
                    "title": "Dev",
                    "locationsText": "São Paulo, Brasil",
                    "externalPath": "/job/1",
                    "bulletFields": ["R-1"],
                }],
            }

        with patch.object(workday, "post_json", side_effect=fake_post_json):
            t1 = threading.Thread(target=workday.fetch_tenant, args=("santander",))
            t2 = threading.Thread(target=workday.fetch_tenant, args=("mdlz",))
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(max_concurrent_wd3, 1)
        self.assertTrue(all(kw.get("retries", 0) >= 4 for kw in captured_kwargs))
        self.assertTrue(all(kw.get("backoff", 0) >= 3.0 for kw in captured_kwargs))


class InfoJobsAndQuickinSanitizationTests(unittest.TestCase):
    def test_infojobs_never_leaks_distance_or_modality_into_company_title_or_description(self):
        raw = {
            "href": "https://www.infojobs.com.br/vaga-de-analista-em-sao-paulo__123456.aspx",
            "title": "a 12 Km de você\nAnalista de Dados",
            "text": "\n".join([
                "Hoje",
                "Híbrido",
                "Presencial",
                "a 12 Km de você",
                "São Paulo - SP, a 5 Km de você",
                "Acme Tecnologia",
                "CLT",
                "Trabalhar com Python e SQL",
            ]),
        }
        row = infojobs._normalize(raw, today=datetime(2026, 12, 8).date())
        self.assertIsNotNone(row)
        self.assertEqual(row["title"], "Analista de Dados")
        self.assertEqual(row["company"], "Acme Tecnologia")
        self.assertEqual(row["city"], "São Paulo")
        self.assertEqual(row["state"], "SP")
        self.assertNotIn("Km de você", row["description"])

    def test_quickin_company_board_categories_company_fallback_and_header_location(self):
        prose = (
            "Estamos buscando uma pessoa engenheira de software para atuar em projetos "
            "estratégicos com Python, Cloud, SQL e microsserviços em ambiente colaborativo "
            "com foco em qualidade e escalabilidade contínua."
        )
        markup = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"JobPosting","title":"Engenheiro Backend",'
            '"jobLocation":{"address":{"addressLocality":"","addressRegion":"SP","addressCountry":"BR"}},'
            '"description":"' + prose + '"}'
            "</script></head><body><h1>Engenheiro Backend</h1><p>" + prose + "</p></body></html>"
        )
        row = quickin._normalize(
            "https://jobs.quickin.io/finayatech/jobs/abcdef123456",
            markup,
            source="finayatech",
            detail_re=quickin._detail_pattern("finayatech"),
            company_override="FinayaTech",
        )
        self.assertIsNotNone(row)
        self.assertEqual(row["company"], "FinayaTech")
        self.assertEqual(row["categories"], [])
        self.assertEqual(row["state"], "SP")
        self.assertLessEqual(len(row["city"]), 100)
        self.assertNotIn("projetos estratégicos", row["city"])

    def test_quickin_non_infovagas_without_override_never_defaults_company_to_infovagas(self):
        markup = "<html><body><h1>Dev</h1><h5>CLT, Curitiba - PR</h5></body></html>"
        row = quickin._normalize(
            "https://jobs.quickin.io/finayatech/jobs/abcdef123456",
            markup,
            source="finayatech",
            detail_re=quickin._detail_pattern("finayatech"),
        )
        self.assertIsNotNone(row)
        self.assertNotEqual(row["company"], "InfoVagas")


class LinkedInCollectorFixesTests(unittest.TestCase):
    def test_search_params_derive_f_tpr_from_hours_old_and_do_not_force_f_e(self):
        params_48 = collect_linkedin.build_linkedin_search_params(
            location="Brazil", hours_old=48
        )
        self.assertEqual(params_48["f_TPR"], "r172800")
        self.assertNotIn("f_E", params_48)

        params_1440 = collect_linkedin._inject_linkedin_search_params(
            {"location": "Brazil"},
            scraper_input=SimpleNamespace(location="Brazil", hours_old=1440, easy_apply=False),
        )
        self.assertEqual(params_1440["f_TPR"], "r5184000")
        self.assertNotIn("f_E", params_1440)

    def test_retry_after_is_capped_at_30_seconds(self):
        resp = SimpleNamespace(headers={"Retry-After": "900"})
        self.assertEqual(collect_linkedin._linkedin_retry_wait(resp, attempt=0), 30.0)
        resp_empty = SimpleNamespace(headers={})
        self.assertEqual(collect_linkedin._linkedin_retry_wait(resp_empty, attempt=3), 30.0)

    def test_deadline_is_reset_even_when_collect_linkedin_raises(self):
        collect_linkedin._DEADLINE = None
        with patch.object(collect_linkedin, "scrape_jobs", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                collect_linkedin.collect_linkedin(
                    terms=["Python"],
                    results_limit=5,
                    out_path="/tmp/unused_linkedin.json",
                )
        self.assertIsNone(collect_linkedin._DEADLINE)

    def test_merge_previous_snapshot_preserves_richer_workplace_and_application_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            prev_path = Path(tmp) / "linkedin.json"
            prev_path.write_text(json.dumps({
                "jobs": [{
                    "native_id": "li-100",
                    "url": "https://www.linkedin.com/jobs/view/100",
                    "title": "Dev",
                    "company": "Acme",
                    "publishedAt": "2026-12-07T00:00:00Z",
                    "workplaceType": "remote",
                    "workplaceVerified": True,
                    "workplaceEvidence": "linkedin_badge",
                    "applicationType": "easy_apply",
                    "applicationVerified": True,
                    "applicationEvidence": "easy_apply_badge",
                }]
            }), encoding="utf-8")
            fresh = [{
                "native_id": "li-100",
                "url": "https://www.linkedin.com/jobs/view/100",
                "title": "Dev",
                "company": "Acme",
                "publishedAt": "2026-12-08T00:00:00Z",
                "workplaceType": "",
                "workplaceVerified": False,
                "workplaceEvidence": "",
                "applicationType": "unknown",
                "applicationVerified": False,
                "applicationEvidence": "no_public_evidence",
            }]
            merged, kept = collect_linkedin.merge_previous_snapshot(
                fresh,
                str(prev_path),
                keep_days=14,
                now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(kept, 0)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["workplaceType"], "remote")
        self.assertTrue(merged[0]["workplaceVerified"])
        self.assertEqual(merged[0]["applicationType"], "easy_apply")
        self.assertTrue(merged[0]["applicationVerified"])


class GlassdoorFixesTests(unittest.TestCase):
    def test_catalog_prioritizes_omkar_by_name_when_omkar_and_browserless_both_enabled(self):
        snapshot = {
            "count": 1,
            "dict": {"company": ["Empresa Local"]},
            "jobs": {"cmp": [0]},
        }
        fetched = []

        def fake_fetch(profile, **kwargs):
            fetched.append(profile)
            return {
                "rating": 4.5,
                "review_count": 320,
                "source": "omkar",
            }

        with patch.dict(
            "os.environ",
            {
                "OMKAR_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
            clear=False,
        ):
            updated, summary = glassdoor_catalog.update_catalog_cache(
                snapshot,
                {"schema_version": 1, "profiles": {}, "catalog_profiles": {}},
                now=datetime(2026, 12, 8, 8, 0),
                batch_size=5,
                fetcher=fake_fetch,
                sleeper=lambda _s: None,
                profile_delay=0,
                catalog_browserless_max_calls=0,
            )

        self.assertEqual(len(fetched), 1)
        self.assertEqual(summary["succeeded"], 1)
        self.assertEqual(summary["resolution_disabled"], 0)
        entry = updated["catalog_profiles"][glassdoor_common.company_key("Empresa Local")]
        self.assertEqual(entry["rating"], 4.5)

    def test_align_cache_preserves_metrics_when_alias_is_added_with_same_url(self):
        url = "https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Acme-Avalia%C3%A7%C3%B5es-E1.htm"
        manifest = {
            "profiles": {
                "acme": {
                    "id": "acme",
                    "url": url,
                    "company_names": ["Acme", "Acme Brasil"],
                    "company_keys": [
                        glassdoor_common.company_key("Acme"),
                        glassdoor_common.company_key("Acme Brasil"),
                    ],
                }
            }
        }
        raw_cache = {
            "schema_version": 1,
            "profiles": {
                "acme": {
                    "url": url,
                    "company_names": ["Acme"],
                    "rating": 4.4,
                    "review_count": 210,
                    "checked_at": "2026-12-01",
                    "status": "ok",
                    "source": "omkar",
                }
            },
        }
        aligned = glassdoor.align_cache(manifest, raw_cache)
        entry = aligned["profiles"]["acme"]
        self.assertEqual(entry["rating"], 4.4)
        self.assertEqual(entry["review_count"], 210)
        self.assertEqual(entry["checked_at"], "2026-12-01")

    def test_search_link_parser_handles_void_tags_inside_anchor(self):
        html_doc = (
            '<html><body>'
            '<a href="https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Acme-Avalia%C3%A7%C3%B5es-E42.htm">'
            '<img src="logo.png"><br><span>Acme</span></a>'
            '</body></html>'
        ).encode("utf-8")
        with patch.object(glassdoor_profiles, "browserless_enabled", return_value=True), \
             patch.object(glassdoor_profiles, "_browserless_endpoint", return_value="http://127.0.0.1:3000/content"), \
             patch.object(glassdoor_profiles, "_browserless_token", return_value="tok"), \
             patch.object(glassdoor_profiles, "_robots_allowed", return_value=True), \
             patch.object(glassdoor_profiles, "_post_json", return_value=html_doc):
            result = glassdoor_profiles.resolve_catalog_profile_via_browserless("Acme")
        self.assertEqual(result["status"], "matched")
        self.assertIn("E42.htm", result["url"])

    def test_rating_and_review_count_reject_invalid_numbers_and_preserve_valid_ones(self):
        self.assertIsNone(glassdoor_common._rating(0))
        self.assertIsNone(glassdoor_common._rating("0.0"))
        self.assertIsNone(glassdoor_common._rating("-3.5"))
        self.assertIsNone(glassdoor_common._rating("123.4"))
        self.assertIsNone(glassdoor_common._rating("2026-04-01"))
        self.assertEqual(glassdoor_common._rating("4,7 ★"), 4.7)
        self.assertEqual(glassdoor_common._rating(4.0), 4.0)

        self.assertEqual(glassdoor_common._review_count(12.0), 12)
        self.assertEqual(glassdoor_common._review_count("12.0"), 12)
        self.assertIsNone(glassdoor_common._review_count("1.23"))
        self.assertEqual(glassdoor_common._review_count("1.234"), 1234)
        self.assertEqual(glassdoor_common._review_count("1,087"), 1087)


if __name__ == "__main__":
    unittest.main()
