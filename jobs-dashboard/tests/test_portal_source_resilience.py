# -*- coding: utf-8 -*-
"""Regression checks for portal-level failures that must not poison collection."""

import json
import os
import sys
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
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

    def test_remote_http_and_zero_time_budget_never_open(self):
        for changes, reason in (({"BROWSERLESS_ENDPOINT": "http://browserless.io/content"}, "misconfigured"),
                                ({"BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS": "0"}, "time_budget_exhausted"),
                                ({"BROWSERLESS_SOURCES_MAX_CALLS": "0"}, "budget_exhausted")):
            _rendered.reset_browserless_budget()
            with self.subTest(changes=changes), patch.dict(os.environ, dict(_BROWSERLESS_ENV, **changes)), patch.object(
                _rendered, "_open_browserless"
            ) as opener:
                with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                    _rendered.browserless_content("https://example.org/", source="btg")
                self.assertEqual(caught.exception.reason, reason)
                opener.assert_not_called()

    def test_redirect_is_refused_without_following_location(self):
        request = urllib.request.Request('https://browserless.io/content?token=fake', method='POST')
        handler = _rendered._NoBrowserlessRedirect()
        with self.assertRaises(urllib.error.HTTPError):
            handler.redirect_request(request, None, 302, 'Found', {}, 'http://evil.invalid/')

    def test_https_remote_and_loopback_are_allowed(self):
        for endpoint in ("https://production.browserless.io/chromium/content", "http://127.0.0.1:3000/content"):
            with self.subTest(endpoint=endpoint), patch.dict(
                os.environ, dict(_BROWSERLESS_ENV, BROWSERLESS_ENDPOINT=endpoint)
            ), patch.object(_rendered, "_open_browserless", return_value=_FakeBrowserlessResponse("ok")) as opener:
                _rendered.reset_browserless_budget()
                content, _ = _rendered.browserless_content("https://example.org/", source="btg")
                self.assertEqual(content, "ok")
                opener.assert_called_once()

    def test_default_disabled_does_not_open(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(_rendered, "_open_browserless") as opener:
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content("https://example.org/", source="btg")
            self.assertEqual(caught.exception.reason, "disabled")
            opener.assert_not_called()

    def test_budget_is_atomic_across_concurrent_sources(self):
        env = dict(_BROWSERLESS_ENV, BROWSERLESS_SOURCES_MAX_CALLS="1")
        with patch.dict(os.environ, env), patch.object(
            _rendered, "_open_browserless", return_value=_FakeBrowserlessResponse("ok")
        ) as opener:
            def collect(source):
                try:
                    _rendered.browserless_content("https://example.org/", source=source)
                    return "ok"
                except _rendered.BrowserlessUnavailable as error:
                    return error.reason
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(collect, ("btg", "themuse")))
        self.assertCountEqual(outcomes, ["ok", "budget_exhausted"])
        self.assertEqual(opener.call_count, 1)

    def test_expiring_budget_does_not_open(self):
        env = dict(_BROWSERLESS_ENV, BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS="5")
        with patch.dict(os.environ, env), patch.object(_rendered.time, "monotonic", return_value=100.0), patch.object(
            _rendered, "_open_browserless"
        ) as opener:
            _rendered._BROWSERLESS_STATE["started"] = 99.0
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content("https://example.org/", source="btg")
            self.assertEqual(caught.exception.reason, "time_budget_exhausted")
            self.assertEqual(caught.exception.health["calls"], 0)
            opener.assert_not_called()

    def test_timeout_does_not_exceed_remaining_budget(self):
        env = dict(_BROWSERLESS_ENV, BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS="12")
        with patch.dict(os.environ, env), patch.object(_rendered.time, "monotonic", return_value=107.0), patch.object(
            _rendered, "_open_browserless", return_value=_FakeBrowserlessResponse("ok")
        ) as opener:
            _rendered._BROWSERLESS_STATE["started"] = 100.0
            _rendered.browserless_content("https://example.org/", source="btg", timeout_seconds=60)
            self.assertEqual(opener.call_args.kwargs["timeout"], 5.0)

    def test_remote_waits_fit_within_remaining_http_timeout(self):
        env = dict(_BROWSERLESS_ENV, BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS="12")
        with patch.dict(os.environ, env), patch.object(_rendered.time, "monotonic", return_value=107.0), patch.object(
            _rendered, "_open_browserless", return_value=_FakeBrowserlessResponse("ok")
        ) as opener:
            _rendered._BROWSERLESS_STATE["started"] = 100.0
            _rendered.browserless_content("https://example.org/", source="btg", wait_selector=".card-job",
                                          wait_function="() => true", wait_function_timeout_ms=90000)
        request = opener.call_args.args[0]
        timeout_ms = opener.call_args.kwargs["timeout"] * 1000
        payload = json.loads(request.data.decode("utf-8"))
        self.assertLessEqual(payload["waitForFunction"]["timeout"], timeout_ms)
        self.assertLessEqual(payload["waitForSelector"]["timeout"], timeout_ms)
        self.assertLessEqual(payload["waitForTimeout"] + payload["waitForSelector"]["timeout"] +
                             payload["waitForFunction"]["timeout"] + payload["gotoOptions"]["timeout"], timeout_ms)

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


    def test_default_budget_covers_all_approved_sources(self):
        # Pior caso medido: The Muse 45 páginas + BTG 1 + ESIG 1 +
        # 21 tenants Rippling (1 página cada, pageSize=100) = 68
        # chamadas; o padrão precisa caber com folga, sem passar do
        # teto rígido de 100 chamadas / 900s.
        env = {
            key: value
            for key, value in _BROWSERLESS_ENV.items()
            if not key.startswith("BROWSERLESS_SOURCES_")
        }
        env["BROWSERLESS_SOURCES_ENABLED"] = "true"
        with patch.dict(os.environ, env, clear=True), patch.object(
            _rendered, "_open_browserless",
            return_value=_FakeBrowserlessResponse("ok"),
        ):
            _text, health = _rendered.browserless_content(
                "https://example.org/", source="onerpm"
            )
        self.assertEqual(health["max_calls"], 80)
        self.assertEqual(health["time_budget_seconds"], 600)
        self.assertGreaterEqual(health["max_calls"], 45 + 1 + 1 + 21)

    def test_budget_ceilings_cap_environment_overrides(self):
        env = dict(
            _BROWSERLESS_ENV,
            BROWSERLESS_SOURCES_MAX_CALLS="999",
            BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS="9999",
        )
        with patch.dict(os.environ, env), patch.object(
            _rendered, "_open_browserless",
            return_value=_FakeBrowserlessResponse("ok"),
        ):
            _text, health = _rendered.browserless_content(
                "https://example.org/", source="esig"
            )
        self.assertEqual(health["max_calls"], 100)
        self.assertEqual(health["time_budget_seconds"], 900)

    def test_blocked_error_classification(self):
        blocked = _rendered.browserless_blocked_error
        self.assertTrue(blocked(RuntimeError("HTTP Error 403: Forbidden")))
        self.assertTrue(blocked(RuntimeError("HTTP Error 429: Too Many")))
        self.assertTrue(blocked(RuntimeError(
            "get_json failed after 3 attempts: Expecting value: "
            "line 1 column 1 (char 0)"
        )))
        self.assertFalse(blocked(RuntimeError("HTTP Error 500: Server")))
        self.assertFalse(blocked(RuntimeError("HTTP Error 404: Not Found")))
        self.assertFalse(blocked(TimeoutError("timed out")))
        self.assertFalse(blocked(KeyError("processosSeletivos")))

    def test_challenge_markup_and_rendered_json_payload(self):
        self.assertTrue(_rendered.browserless_challenge_markup(
            "<html><title>Just a moment...</title></html>"
        ))
        self.assertFalse(_rendered.browserless_challenge_markup(
            "<html><body>vagas</body></html>"
        ))
        self.assertEqual(
            _rendered.rendered_json_payload(
                '<html><body><pre>{"a": 1}</pre></body></html>'
            ),
            {"a": 1},
        )
        self.assertEqual(
            _rendered.rendered_json_payload("<pre>[1, 2]</pre>"), [1, 2]
        )
        with self.assertRaises(ValueError):
            _rendered.rendered_json_payload("<html><body>ok</body></html>")


    def test_cleared_challenge_with_403_first_response_is_accepted(self):
        # X-Response-Code é a primeira resposta (o desafio); se o
        # navegador atravessou e entregou a página real sem marcadores,
        # o conteúdo segue para o parser da fonte.
        body = "<html><body>" + ("vagas reais " * 200) + "</body></html>"
        with patch.dict(os.environ, _BROWSERLESS_ENV), patch.object(
            _rendered, "_open_browserless",
            return_value=_FakeBrowserlessResponse(
                body, headers={"X-Response-Code": "403"}
            ),
        ):
            text, health = _rendered.browserless_content(
                "https://ats.rippling.com/onerpm/jobs?country=BR",
                source="onerpm",
            )
        self.assertIn("vagas reais", text)
        self.assertEqual(health["status"], "ok")

    def test_blocked_status_with_tiny_body_stays_blocked(self):
        with patch.dict(os.environ, _BROWSERLESS_ENV), patch.object(
            _rendered, "_open_browserless",
            return_value=_FakeBrowserlessResponse(
                "<html><body>Forbidden</body></html>",
                headers={"X-Response-Code": "403"},
            ),
        ):
            with self.assertRaises(_rendered.BrowserlessUnavailable) as caught:
                _rendered.browserless_content(
                    "https://example.org/", source="esig"
                )
        self.assertEqual(caught.exception.reason, "blocked")


if __name__ == "__main__":
    unittest.main()
