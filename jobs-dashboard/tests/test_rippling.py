"""Tests for the public Rippling ATS career-board collector (no network)."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import dynamic_portals  # noqa: E402
import pipeline  # noqa: E402
from sources import _rendered as rendered_source  # noqa: E402
from sources import rippling  # noqa: E402
from pipeline import REGISTRY  # noqa: E402


def uuid(number):
    return f"00000000-0000-4000-8000-{number:012d}"


def position(number, tenant="onerpm", **overrides):
    row = {
        "id": uuid(number),
        "name": f"Analista {number}",
        "url": f"https://ats.rippling.com/{tenant}/jobs/{uuid(number)}",
        "department": {"name": "Tecnologia", "displayName": "Tecnologia"},
        "locations": [{
            "name": "São Paulo, Brazil",
            "country": "Brazil",
            "countryCode": "BR",
            "state": "São Paulo",
            "stateCode": "SP",
            "city": "São Paulo",
            "workplaceType": "HYBRID",
        }],
        "language": "pt-BR",
    }
    row.update(overrides)
    return row


def board_html(tenant, items, total, page=0, page_size=100):
    """Embedded Next.js payload with decoy locations/departments queries."""
    payload = {
        "props": {"pageProps": {
            "apiData": {"jobBoard": {"slug": tenant, "title": "Board"}},
            "dehydratedState": {"queries": [
                {
                    "queryKey": ["board", tenant, "job-posts", True,
                                 {"country": "BR", "page": page,
                                  "pageSize": page_size}, "en-US"],
                    "state": {"data": {
                        "items": items, "page": page,
                        "pageSize": page_size, "totalItems": total,
                        "totalPages": max(1, -(-total // page_size)),
                    }},
                },
                {
                    "queryKey": ["board", tenant, "locations"],
                    "state": {"data": {
                        "items": [{"name": "Austin, United States",
                                   "countryCode": "US"}],
                        "page": 0, "pageSize": 1, "totalItems": 1,
                        "totalPages": 1,
                    }},
                },
                {
                    "queryKey": ["board", tenant, "departments", "en-US"],
                    "state": {"data": {
                        "items": [{"name": "Tecnologia"}],
                        "page": 0, "pageSize": 1, "totalItems": 1,
                        "totalPages": 1,
                    }},
                },
            ]},
        }},
    }
    return (
        '<script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload)
        + "</script>"
    )


class RipplingTests(unittest.TestCase):
    def setUp(self):
        rippling.LAST_TRUNCATIONS.clear()
        rippling.LAST_LOCATION_STATS.clear()

    def test_selects_only_requested_filtered_query(self):
        markup = board_html("onerpm", [position(1)], 1)
        prefix, suffix = markup.split('>', 1)
        data = json.loads(suffix.rsplit('</script>', 1)[0])
        queries = data['props']['pageProps']['dehydratedState']['queries']
        decoy = copy.deepcopy(queries[0])
        decoy['queryKey'][4]['country'] = 'US'
        decoy['state']['data']['items'] = [position(2)]
        queries.insert(0, decoy)
        with patch.object(rippling, 'get_text', return_value=prefix + '>' + json.dumps(data) + '</script>'):
            rows = rippling.fetch_onerpm()
        self.assertEqual([row['native_id'] for row in rows], [uuid(1)])

    def test_rejects_unverified_or_ambiguous_queries(self):
        markup = board_html('sunco-lighting', [], 0)
        prefix, suffix = markup.split('>', 1)
        original = json.loads(suffix.rsplit('</script>', 1)[0])
        for mutation in ('country', 'tenant', 'page', 'pageSize', 'duplicate', 'missing'):
            with self.subTest(mutation=mutation):
                data = copy.deepcopy(original)
                queries = data['props']['pageProps']['dehydratedState']['queries']
                key = queries[0]['queryKey']
                if mutation == 'country': key[4]['country'] = 'US'
                elif mutation == 'tenant': key[1] = 'other'
                elif mutation == 'page': key[4]['page'] = 1
                elif mutation == 'pageSize': key[4]['pageSize'] = 1
                elif mutation == 'duplicate': queries.insert(0, copy.deepcopy(queries[0]))
                else: del key[4]['country']
                with patch.object(rippling, 'get_text', return_value=prefix + '>' + json.dumps(data) + '</script>'):
                    with self.assertRaises(RuntimeError):
                        rippling.fetch_sunco_lighting()

    def test_invalid_foreign_item_fails_even_for_allow_empty(self):
        foreign = [{'countryCode': 'US', 'country': 'United States'}]
        for overrides in ({'id': 'invalid'}, {'name': ''}):
            with self.subTest(overrides=overrides):
                item = position(1, tenant='sunco-lighting', locations=foreign, **overrides)
                with patch.object(rippling, 'get_text', return_value=board_html('sunco-lighting', [item], 1)):
                    with self.assertRaisesRegex(RuntimeError, 'valid UUID or title'):
                        rippling.fetch_sunco_lighting()

    def test_catalog_paginates_dedupes_and_normalizes(self):
        pages = [
            board_html("onerpm", [position(1), position(2)], 3,
                       page=0, page_size=2),
            # Repeated id on the next page is deduplicated, not doubled.
            board_html("onerpm", [position(2), position(3)], 3,
                       page=1, page_size=2),
        ]
        with patch.object(rippling, "PAGE_SIZE", 2), patch.object(
            rippling, "get_text", side_effect=pages
        ) as request:
            rows = rippling.fetch_onerpm()

        self.assertEqual(
            [row["native_id"] for row in rows], [uuid(1), uuid(2), uuid(3)]
        )
        self.assertEqual(request.call_count, 2)
        self.assertIn(
            "https://ats.rippling.com/onerpm/jobs?country=BR&page=0&pageSize=2",
            request.call_args_list[0].args[0],
        )
        self.assertIn("page=1", request.call_args_list[1].args[0])
        self.assertEqual(rows[0]["source"], "onerpm")
        self.assertEqual(rows[0]["company"], "ONErpm")
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(rows[0]["city"], "São Paulo")
        self.assertEqual(rows[0]["state"], "SP")
        self.assertEqual(rows[0]["work_model"], "hybrid")
        self.assertEqual(rows[0]["categories"], ["Tecnologia"])
        self.assertEqual(
            rows[0]["url"],
            f"https://ats.rippling.com/onerpm/jobs/{uuid(1)}",
        )

    def test_foreign_discarded_unknown_kept_both_counted(self):
        # The server-side country=BR filter is the primary evidence:
        # an unknown location format (generic Remote, no locations)
        # must be kept and counted, never silently dropped; only an
        # explicitly foreign location is discarded, also counted.
        items = [
            position(11),
            position(12, locations=[{
                "name": "Austin, United States", "country": "United States",
                "countryCode": "US", "state": "Texas", "stateCode": "TX",
                "city": "Austin", "workplaceType": "ON_SITE",
            }]),
            position(13, locations=[{
                "name": "Remote", "country": "", "countryCode": "",
                "state": "", "stateCode": "", "city": "",
                "workplaceType": "REMOTE",
            }]),
            position(14, locations=[]),
        ]
        page = board_html("onerpm", items, 4)
        with patch.object(rippling, "get_text", return_value=page):
            rows = rippling.fetch_onerpm()
        self.assertEqual(
            [row["native_id"] for row in rows],
            [uuid(11), uuid(13), uuid(14)],
        )
        self.assertEqual(rows[1]["work_model"], "remote")
        self.assertEqual(rows[1]["city"], "Brasil")
        self.assertEqual(rows[1]["country"], "BR")
        self.assertEqual(
            rippling.LAST_LOCATION_STATS["onerpm"],
            {"unrecognized_location": 2,
             "discarded_foreign_location": 1},
        )

    def test_allow_empty_tenant_returns_no_rows_instead_of_raising(self):
        page = board_html("sunco-lighting", [], 0)
        with patch.object(rippling, "get_text", return_value=page):
            self.assertEqual(rippling.fetch_sunco_lighting(), [])

    def test_required_tenant_with_zero_vacancies_fails_loudly(self):
        page = board_html("onerpm", [], 0)
        with patch.object(rippling, "get_text", return_value=page), \
                self.assertRaisesRegex(RuntimeError, "no public Brazil"):
            rippling.fetch_onerpm()

    def test_truncated_short_page_is_recorded_and_raises(self):
        page = board_html("onerpm", [position(21)], 5,
                          page=0, page_size=2)
        with patch.object(rippling, "PAGE_SIZE", 2), patch.object(
            rippling, "get_text", return_value=page
        ), self.assertRaisesRegex(RuntimeError, "incomplete pagination"):
            rippling.fetch_onerpm()
        self.assertEqual(
            [entry["kind"] for entry in rippling.LAST_TRUNCATIONS],
            ["short_page"],
        )
        self.assertIn("onerpm", rippling.LAST_TRUNCATIONS[0]["detail"])

    def test_repeated_page_is_recorded_and_raises(self):
        page = board_html("onerpm", [position(31), position(32)], 5,
                          page=0, page_size=2)
        second = board_html("onerpm", [position(31), position(32)], 5,
                            page=1, page_size=2)
        with patch.object(rippling, "PAGE_SIZE", 2), patch.object(
            rippling, "get_text", side_effect=[page, second]
        ), self.assertRaisesRegex(RuntimeError, "no new positions"):
            rippling.fetch_onerpm()
        self.assertEqual(
            [entry["kind"] for entry in rippling.LAST_TRUNCATIONS],
            ["repeated_page"],
        )

    def test_total_above_safety_cap_is_recorded_and_raises(self):
        page = board_html("onerpm", [position(41)], 9999)
        with patch.object(rippling, "MAX_POSITIONS", 100), patch.object(
            rippling, "get_text", return_value=page
        ), self.assertRaisesRegex(RuntimeError, "safe limit"):
            rippling.fetch_onerpm()
        self.assertEqual(
            [entry["kind"] for entry in rippling.LAST_TRUNCATIONS],
            ["max_positions"],
        )

    def test_missing_embedded_data_fails_loudly(self):
        with patch.object(rippling, "get_text", return_value="<html></html>"), \
                self.assertRaisesRegex(RuntimeError, "no embedded job data"):
            rippling.fetch_onerpm()

    def test_untrusted_position_url_falls_back_to_canonical(self):
        row = rippling._normalize_position(
            position(51, url="https://example.org/job/51"),
            source="onerpm",
            config=rippling.TENANTS["onerpm"],
        )
        self.assertEqual(
            row["url"], f"https://ats.rippling.com/onerpm/jobs/{uuid(51)}"
        )

    def test_catalogs_are_parallel_and_failures_are_isolated(self):
        def fake_fetch_tenant(name):
            if name == "badboard":
                raise RuntimeError("boom")
            if name == "emptyboard":
                return []
            return [{"source": name, "native_id": "ok:1"}]

        tenants = {"okboard": {}, "badboard": {}, "emptyboard": {}}
        with patch.object(
            rippling, "fetch_tenant", side_effect=fake_fetch_tenant
        ):
            rows = rippling.fetch_all_tenants(tenants)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in rippling.LAST_CATALOG_FAILURES],
            ["badboard"],
        )
        self.assertEqual(rippling.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(rippling.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(rippling.LAST_CATALOG_STATS["boards_total"], 3)

    def test_seed_registers_every_tenant_and_exclusions(self):
        self.assertEqual(len(rippling.TENANTS), 21)
        self.assertEqual(len(rippling.FALLBACK_TENANTS), 21)
        self.assertEqual(len(rippling.TARGETS), 21)
        self.assertEqual(
            [name for name, _ in rippling.TARGETS], list(rippling.TENANTS)
        )
        self.assertEqual(
            set(rippling.TENANTS), set(rippling.FALLBACK_TENANTS)
        )
        # Skeelo já tem fonte própria; a seed genérica não duplica.
        self.assertNotIn("skeelo", rippling.TENANTS)
        self.assertEqual(
            rippling.TENANTS["g-mining-services"]["tenant"],
            "g-mining-services_pt",
        )
        self.assertEqual(
            rippling.TENANTS["quartile"]["tenant"], "careers-quartile"
        )
        self.assertEqual(
            rippling.TENANTS["latitudesh"]["tenant"], "latitudesh-jobs"
        )
        self.assertEqual(
            {name for name, c in rippling.TENANTS.items()
             if c["allow_empty"]},
            {"sunco-lighting", "caliza", "wingz", "argyle", "rallyware",
             "well-done-chemical", "ip-house"},
        )
        self.assertIs(
            rippling.fetch_g_mining_services,
            rippling.FETCHERS["g-mining-services"],
        )

    def test_tenants_are_registered_everywhere_the_pattern_requires(self):
        registry = dict(REGISTRY)
        for name, fetch in rippling.TARGETS:
            with self.subTest(source=name):
                self.assertIs(registry[name], fetch)
        validation = dict(dynamic_portals.VALIDATION_SOURCES)
        for name, fetch in rippling.TARGETS:
            with self.subTest(validation=name):
                self.assertIs(validation[name], fetch)
        self.assertEqual(
            dynamic_portals.VALIDATION_ALLOW_EMPTY_SOURCES & set(rippling.TENANTS),
            {name for name, c in rippling.TENANTS.items()
             if c["allow_empty"]},
        )
        self.assertTrue(
            dynamic_portals.VALIDATION_ALLOW_EMPTY_SOURCES
            <= pipeline.ALLOW_EMPTY_SOURCES
        )


class RipplingBrowserlessTests(unittest.TestCase):
    """Fallback Browserless dos tenants: só bloqueio, sem rede."""

    _HEALTH = {
        "source": "onerpm",
        "status": "ok",
        "reason": "",
        "calls": 1,
        "total_calls": 1,
        "max_calls": 80,
        "seconds": 1.0,
        "time_budget_seconds": 600,
    }

    def setUp(self):
        rippling.LAST_TRUNCATIONS.clear()
        rippling.LAST_LOCATION_STATS.clear()
        enabled = patch.dict(
            os.environ, {"BROWSERLESS_SOURCES_ENABLED": "true"}
        )
        enabled.start()
        self.addCleanup(enabled.stop)

    def test_blocked_direct_page_falls_back_to_same_public_url(self):
        markup = board_html("onerpm", [position(1)], 1)
        with patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(
            rippling, "browserless_content",
            return_value=(markup, dict(self._HEALTH)),
        ) as browserless:
            rows = rippling.fetch_onerpm()
        self.assertEqual([row["native_id"] for row in rows], [uuid(1)])
        self.assertEqual(rows.browserless_health["browserless"]["calls"], 1)
        browserless.assert_called_once_with(
            "https://ats.rippling.com/onerpm/jobs"
            "?country=BR&page=0&pageSize=100",
            source="onerpm",
        )

    def test_challenge_markup_without_embedded_data_falls_back(self):
        markup = board_html("onerpm", [position(2)], 1)
        challenge = (
            "<html><title>Just a moment...</title>"
            "<script src='https://challenges.cloudflare.com/x'></script>"
            "</html>"
        )
        with patch.object(
            rippling, "get_text", return_value=challenge
        ), patch.object(
            rippling, "browserless_content",
            return_value=(markup, dict(self._HEALTH)),
        ) as browserless:
            rows = rippling.fetch_onerpm()
        self.assertEqual([row["native_id"] for row in rows], [uuid(2)])
        browserless.assert_called_once()

    def test_direct_success_never_calls_browserless(self):
        markup = board_html("onerpm", [position(3)], 1)
        with patch.object(
            rippling, "get_text", return_value=markup
        ), patch.object(rippling, "browserless_content") as browserless:
            rows = rippling.fetch_onerpm()
        self.assertEqual(len(rows), 1)
        self.assertFalse(hasattr(rows, "browserless_health"))
        browserless.assert_not_called()

    def test_non_blocked_direct_failure_never_calls_browserless(self):
        with patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 500: Server Error"),
        ), patch.object(rippling, "browserless_content") as browserless:
            with self.assertRaisesRegex(RuntimeError, "500"):
                rippling.fetch_onerpm()
        browserless.assert_not_called()

    def test_disabled_fallback_keeps_direct_failure(self):
        with patch.dict(
            os.environ, {"BROWSERLESS_SOURCES_ENABLED": "false"}
        ), patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(rippling, "browserless_content") as browserless:
            with self.assertRaisesRegex(RuntimeError, "403"):
                rippling.fetch_onerpm()
        browserless.assert_not_called()

    def test_blocked_even_rendered_is_isolated_failure_with_health(self):
        unavailable = rendered_source.BrowserlessUnavailable(
            "portal respondeu HTTP 403 mesmo renderizado via Browserless",
            reason="blocked",
            health=dict(
                self._HEALTH, status="blocked", reason="blocked"
            ),
        )
        with patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(
            rippling, "browserless_content", side_effect=unavailable
        ) as browserless:
            with self.assertRaises(RuntimeError) as caught:
                rippling.fetch_onerpm()
        # Uma tentativa só, sem retry; falha registrada com o uso.
        browserless.assert_called_once()
        self.assertEqual(caught.exception.rows, [])
        self.assertEqual(
            caught.exception.browserless_health["browserless"]["reason"],
            "blocked",
        )
        self.assertIn("403", str(caught.exception))

    def test_budget_exhausted_mid_pagination_fails_tenant_not_partial(self):
        first = board_html(
            "onerpm", [position(1), position(2)], 3,
            page=0, page_size=2,
        )
        unavailable = rendered_source.BrowserlessUnavailable(
            "orçamento de chamadas Browserless esgotado nesta execução",
            reason="budget_exhausted",
            health=dict(
                self._HEALTH,
                status="budget_exhausted",
                reason="budget_exhausted",
                total_calls=80,
            ),
        )
        with patch.object(rippling, "PAGE_SIZE", 2), patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(
            rippling, "browserless_content",
            side_effect=[(first, dict(self._HEALTH)), unavailable],
        ) as browserless:
            with self.assertRaises(RuntimeError) as caught:
                rippling.fetch_onerpm()
        self.assertEqual(browserless.call_count, 2)
        self.assertIn("page=1", browserless.call_args_list[1].args[0])
        # Linhas lidas ficam como parciais de fonte falhada, nunca
        # sucesso parcial; truncamento registrado e visível.
        self.assertEqual(len(caught.exception.rows), 2)
        self.assertEqual(
            caught.exception.browserless_health["browserless"]["reason"],
            "budget_exhausted",
        )
        self.assertEqual(
            [entry["kind"] for entry in rippling.LAST_TRUNCATIONS],
            ["browserless_budget"],
        )

    def test_rendered_pagination_completes_brazil_filter(self):
        pages = [
            (board_html("onerpm", [position(1), position(2)], 3,
                        page=0, page_size=2), dict(self._HEALTH)),
            (board_html("onerpm", [position(3)], 3,
                        page=1, page_size=2),
             dict(self._HEALTH, calls=2, total_calls=2)),
        ]
        with patch.object(rippling, "PAGE_SIZE", 2), patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(
            rippling, "browserless_content", side_effect=pages
        ) as browserless:
            rows = rippling.fetch_onerpm()
        self.assertEqual(
            [row["native_id"] for row in rows],
            [uuid(1), uuid(2), uuid(3)],
        )
        self.assertEqual(browserless.call_count, 2)
        self.assertEqual(
            rows.browserless_health["browserless"]["calls"], 2
        )

    def test_rendered_without_embedded_data_fails_with_health(self):
        with patch.object(
            rippling, "get_text",
            side_effect=RuntimeError("HTTP Error 403: Forbidden"),
        ), patch.object(
            rippling, "browserless_content",
            return_value=("<html><body>ok</body></html>",
                          dict(self._HEALTH)),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "no embedded job data"
            ) as caught:
                rippling.fetch_onerpm()
        self.assertIn("browserless", caught.exception.browserless_health)


if __name__ == "__main__":
    unittest.main()
