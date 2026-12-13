# -*- coding: utf-8 -*-
"""Regression checks for portal-level failures that must not poison collection."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

from sources import _rendered, geekhunter, wellfound  # noqa: E402
import pipeline  # noqa: E402


class PortalSourceResilienceTests(unittest.TestCase):
    def test_ntt_data_skips_a_malformed_nested_row_and_keeps_valid_jobs(self):
        malformed = {"id": "broken", "atsJob": "unexpected string"}
        valid = {
            "id": "ntt-1",
            "atsJob": {
                "id": "ntt-1",
                "jobSlug": "analista-qa",
                "company": {"slug": "ntt-data"},
                "atsJobDetail": {
                    "title": "Analista QA",
                    "workModality": "Remote",
                    "description": "Qualidade de software.",
                },
            },
        }
        with patch.object(
            geekhunter,
            "_page",
            return_value=([malformed, valid], {"lastPage": 1}),
        ):
            rows = geekhunter._catalog(
                geekhunter.NTT_DATA_BASE,
                "nttdata",
                company_filter="nttdata",
                company_override="NTT DATA",
            )

        self.assertEqual([row["native_id"] for row in rows], ["ntt-1"])

    def test_wellfound_detail_404_does_not_discard_other_listed_jobs(self):
        location_url = "https://wellfound.com/location/brazil"
        listing = """
        <a href="/jobs/101-expired-role">Expired role</a>
        <a href="/jobs/202-active-role">Active role</a>
        """
        posting = {
            "@type": "JobPosting",
            "title": "Active role",
            "identifier": {"value": "202"},
            "hiringOrganization": {"name": "Example Brasil"},
            "description": "<p>Public role description.</p>",
            "jobLocation": [{"address": {"addressCountry": "Brazil"}}],
        }
        detail = (
            "<h1>Active role</h1><script type='application/ld+json'>"
            + json.dumps(posting)
            + "</script>"
        )

        def fake_get_text(url, **_kwargs):
            if url == location_url:
                return listing
            if url.endswith("/jobs/101"):
                raise RuntimeError("HTTP Error 404: Not Found")
            if url.endswith("/jobs/202"):
                return detail
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(wellfound, "LOCATION_URLS", (location_url,)):
            with patch.object(wellfound, "get_text", side_effect=fake_get_text):
                rows = wellfound.fetch()

        self.assertEqual([row["native_id"] for row in rows], ["202"])
        self.assertEqual(rows[0]["title"], "Active role")

    def test_ngcash_is_active_while_other_blocked_source_remains_paused(self):
        selected = {name for name, _fetch in pipeline.selected_registry("")}
        explicit = {name for name, _fetch in pipeline.selected_registry("ngcash")}

        self.assertNotIn("ngcash", pipeline.PAUSED_SOURCES)
        self.assertIn("ngcash", pipeline.NONEMPTY_SOURCES)
        self.assertIn("ngcash", selected)
        self.assertEqual(explicit, {"ngcash"})

        self.assertIn("atitude", pipeline.PAUSED_SOURCES)
        self.assertNotIn("atitude", selected)
        self.assertIn("atitude", set(pipeline.sources_to_preserve([])))
        with self.assertRaises(SystemExit):
            pipeline.selected_registry("atitude")


class _FakeBrowserlessResponse:
    def __init__(self, body, headers=None):
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit=-1):
        return self._body


_BROWSERLESS_ENV = {
    "BROWSERLESS_SOURCES_ENABLED": "true",
    "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
    "BROWSERLESS_TOKEN": "test-token",
    "BROWSERLESS_SOURCES_MAX_CALLS": "50",
    "BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS": "300",
}


class BrowserlessContentTests(unittest.TestCase):
    """Fallback Browserless sem rede: orçamento, bloqueio e degradação."""

    def setUp(self):
        _rendered.reset_browserless_budget()

    def tearDown(self):
        _rendered.reset_browserless_budget()

    def test_disabled_never_calls_browserless(self):
        with patch.dict(
            os.environ, {"BROWSERLESS_SOURCES_ENABLED": "false"}
        ), patch.object(_rendered, "_open_browserless") as opener:
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://carreiras.btgpactual.com/vagas", source="btg"
                )
        self.assertEqual(caught.exception.reason, "disabled")
        self.assertEqual(caught.exception.health["calls"], 0)
        opener.assert_not_called()

    def test_misconfigured_endpoint_host_is_rejected_without_call(self):
        env = dict(
            _BROWSERLESS_ENV,
            BROWSERLESS_ENDPOINT="https://evil.example.com/chromium/content",
        )
        with patch.dict(os.environ, env), patch.object(
            _rendered, "_open_browserless"
        ) as opener:
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://www.themuse.com/api/public/jobs?page=0",
                    source="themuse",
                )
        self.assertEqual(caught.exception.reason, "misconfigured")
        opener.assert_not_called()

    def test_budget_is_shared_and_caps_calls_per_run(self):
        env = dict(_BROWSERLESS_ENV, BROWSERLESS_SOURCES_MAX_CALLS="1")
        requests = []

        def fake_open(request, timeout):
            requests.append((request, timeout))
            return _FakeBrowserlessResponse("<html><body>ok</body></html>")

        with patch.dict(os.environ, env), patch.object(
            _rendered, "_open_browserless", side_effect=fake_open
        ):
            text, health = _rendered.browserless_content(
                "https://carreiras.btgpactual.com/vagas",
                source="btg",
                wait_selector=".card-job",
            )
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://www.themuse.com/api/public/jobs?page=0",
                    source="themuse",
                )
        self.assertIn("ok", text)
        self.assertEqual(health["calls"], 1)
        self.assertEqual(health["max_calls"], 1)
        self.assertEqual(caught.exception.reason, "budget_exhausted")
        self.assertEqual(len(requests), 1)
        payload = json.loads(requests[0][0].data.decode("utf-8"))
        self.assertEqual(payload["url"], "https://carreiras.btgpactual.com/vagas")
        self.assertEqual(payload["waitForSelector"]["selector"], ".card-job")
        self.assertNotIn("test-token", json.dumps(health))

    def test_blocked_site_status_is_isolated_failure_without_retry(self):
        calls = []

        def fake_open(request, timeout):
            calls.append(request)
            return _FakeBrowserlessResponse(
                "<html><title>Access Denied</title></html>",
                headers={"X-Response-Code": "403"},
            )

        with patch.dict(os.environ, _BROWSERLESS_ENV), patch.object(
            _rendered, "_open_browserless", side_effect=fake_open
        ):
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://carreiras.btgpactual.com/vagas", source="btg"
                )
        self.assertEqual(caught.exception.reason, "blocked")
        self.assertEqual(caught.exception.health["status"], "blocked")
        self.assertEqual(len(calls), 1)

    def test_cloudflare_challenge_body_is_blocked(self):
        def fake_open(request, timeout):
            return _FakeBrowserlessResponse(
                "<html><title>Just a moment...</title>"
                "<script src='https://challenges.cloudflare.com/x'></script></html>"
            )

        with patch.dict(os.environ, _BROWSERLESS_ENV), patch.object(
            _rendered, "_open_browserless", side_effect=fake_open
        ):
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://www.themuse.com/api/public/jobs?page=0",
                    source="themuse",
                )
        self.assertEqual(caught.exception.reason, "blocked")


if __name__ == "__main__":
    unittest.main()
