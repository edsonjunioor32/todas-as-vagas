"""Tests for the public Eightfold career-site collector."""
import sys
import urllib.error
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

from sources import eightfold  # noqa: E402
from pipeline import REGISTRY  # noqa: E402


def position(identifier, **overrides):
    row = {
        "id": identifier,
        "name": f"Analista {identifier}",
        "locations": ["Brazil", "Belo Horizonte, Minas Gerais, Brazil"],
        "work_location_option": "onsite",
        "t_create": 1790181153,
        "department": "Tecnologia",
        "business_unit": "Soluções",
        "job_description": "<p>Atuar com Python e dados.</p>",
        "canonicalPositionUrl": f"/careers/job/{identifier}",
    }
    row.update(overrides)
    return row


class EightfoldTests(unittest.TestCase):
    def test_vale_catalog_paginates_and_normalizes_public_positions(self):
        pages = [
            {"count": 3, "positions": [position(101), position(102)]},
            {"count": 3, "positions": [position(103)]},
        ]
        with patch.object(eightfold, "PAGE_SIZE", 2), patch.object(
            eightfold, "get_json", side_effect=pages
        ) as request:
            rows = eightfold.fetch_vale()

        self.assertEqual([row["native_id"] for row in rows], ["101", "102", "103"])
        self.assertEqual(request.call_count, 2)
        self.assertIn("start=0&limit=2", request.call_args_list[0].args[0])
        self.assertIn("start=2&limit=2", request.call_args_list[1].args[0])
        self.assertEqual(rows[0]["source"], "vale")
        self.assertEqual(rows[0]["company"], "Vale")
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(rows[0]["city"], "Belo Horizonte")
        self.assertEqual(rows[0]["state"], "Minas Gerais")
        self.assertEqual(rows[0]["work_model"], "on-site")
        self.assertTrue(rows[0]["published_date"].startswith("2026-09-23T"))
        self.assertEqual(rows[0]["categories"], ["Tecnologia", "Soluções"])
        self.assertEqual(rows[0]["description"], "Atuar com Python e dados.")
        self.assertEqual(rows[0]["url"], "https://vale.eightfold.ai/careers/job/101")

    def test_location_normalization_removes_country_and_region_prefixes(self):
        row = eightfold._normalize_position(position(
            104,
            locations=[
                "Minas Gerais, Brazil",
                "Nova Lima, State of Minas Gerais, Brazil",
            ],
        ))
        self.assertEqual(row["city"], "Nova Lima")
        self.assertEqual(row["state"], "Minas Gerais")

    def test_vale_rejects_a_truncated_page_when_count_says_more_exist(self):
        response = {"count": 5, "positions": [position(101)]}
        with patch.object(eightfold, "PAGE_SIZE", 2), patch.object(
            eightfold, "get_json", return_value=response
        ), self.assertRaisesRegex(RuntimeError, "incomplete pagination"):
            eightfold.fetch_vale()

    def test_vale_rejects_repeated_pages_instead_of_looping_or_truncating(self):
        response = {"count": 5, "positions": [position(101), position(102)]}
        with patch.object(eightfold, "PAGE_SIZE", 2), patch.object(
            eightfold, "get_json", side_effect=[response, response]
        ), self.assertRaisesRegex(RuntimeError, "no new positions"):
            eightfold.fetch_vale()

    def test_vale_uses_safe_canonical_fallback_for_untrusted_position_url(self):
        row = eightfold._normalize_position(
            position(123, canonicalPositionUrl="https://example.org/job/123")
        )
        self.assertEqual(row["url"], "https://vale.eightfold.ai/careers/job/123")


    def test_pcsx_catalog_paginates_dedupes_and_normalizes(self):
        def pcsx_position(identifier, **overrides):
            row = {
                "id": identifier,
                "name": f"Analista {identifier}",
                "locations": ["Brazil", "Sao Paulo, Sao Paulo, Brazil"],
                "standardizedLocations": ["BR", "São Paulo, SP, BR"],
                "workLocationOption": "hybrid",
                "locationFlexibility": None,
                "postedTs": 1790181153,
                "department": "Tecnologia",
                "positionUrl": f"/careers/job/{identifier}",
            }
            row.update(overrides)
            return row

        config = {
            "tenant": "arcadis", "domain": "arcadis.com", "api": "pcsx",
            "company": "Arcadis", "allow_empty": False,
        }
        pages = [
            {"data": {"count": 3, "positions": [
                pcsx_position(201), pcsx_position(202),
            ]}},
            # Repeated id on the next page is deduplicated, not doubled.
            {"data": {"count": 3, "positions": [
                pcsx_position(202), pcsx_position(203),
            ]}},
        ]
        with patch.dict(eightfold.TENANTS, {"arcadis": config}), \
                patch.object(eightfold, "PAGE_SIZE", 2), \
                patch.object(eightfold, "get_json", side_effect=pages) as request:
            rows = eightfold.fetch_tenant("arcadis")

        self.assertEqual([row["native_id"] for row in rows], ["201", "202", "203"])
        self.assertIn("/api/pcsx/search?", request.call_args_list[0].args[0])
        self.assertIn("location=Brazil", request.call_args_list[0].args[0])
        self.assertIn("start=2&num=2", request.call_args_list[1].args[0])
        self.assertEqual(rows[0]["source"], "arcadis")
        self.assertEqual(rows[0]["company"], "Arcadis")
        self.assertEqual(rows[0]["city"], "São Paulo")
        self.assertEqual(rows[0]["state"], "SP")
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["work_model"], "hybrid")
        self.assertEqual(rows[0]["categories"], ["Tecnologia"])
        self.assertEqual(
            rows[0]["url"], "https://arcadis.eightfold.ai/careers/job/201"
        )

    def test_secondary_brazil_check_drops_explicitly_foreign_position(self):
        config = {
            "tenant": "arcadis", "domain": "arcadis.com", "api": "pcsx",
            "company": "Arcadis", "allow_empty": False,
        }
        page = {"data": {"count": 2, "positions": [
            {
                "id": 301, "name": "Vaga BR",
                "locations": ["São Paulo"],
                "standardizedLocations": ["São Paulo, SP, BR"],
                "positionUrl": "/careers/job/301",
            },
            {
                "id": 302, "name": "US Job",
                "locations": ["Austin, Texas, United States"],
                "standardizedLocations": ["Austin, TX, US"],
                "positionUrl": "/careers/job/302",
            },
        ]}}
        with patch.dict(eightfold.TENANTS, {"arcadis": config}), \
                patch.object(eightfold, "get_json", return_value=page):
            rows = eightfold.fetch_tenant("arcadis")
        self.assertEqual([row["native_id"] for row in rows], ["301"])
        # The foreign discard is counted and registered, never silent.
        self.assertEqual(
            eightfold.LAST_LOCATION_STATS["arcadis"],
            {"unrecognized_location": 0,
             "discarded_foreign_location": 1},
        )

    def test_unrecognized_location_format_is_kept_and_counted(self):
        # The server-side location=Brazil filter is the primary
        # evidence: a location format the collector does not recognize
        # (site name, region, no location text) must be kept and
        # counted, never silently dropped behind a successful
        # collection. A Brazilian city without "Brazil" in the text
        # is recognized as Brazilian, not counted as unrecognized.
        config = {
            "tenant": "arcadis", "domain": "arcadis.com", "api": "pcsx",
            "company": "Arcadis", "allow_empty": False,
        }
        page = {"data": {"count": 4, "positions": [
            {
                "id": 311, "name": "Vaga formato desconhecido",
                "locations": ["Unidade Industrial 4 - Planta Sul"],
                "positionUrl": "/careers/job/311",
            },
            {
                "id": 312, "name": "Vaga sem localizacao",
                "locations": [],
                "positionUrl": "/careers/job/312",
            },
            {
                "id": 313, "name": "Vaga cidade brasileira",
                "locations": ["São Paulo"],
                "positionUrl": "/careers/job/313",
            },
            {
                "id": 314, "name": "Foreign job",
                "locations": ["Toronto, Ontario, Canada"],
                "standardizedLocations": ["Toronto, ON, CA"],
                "positionUrl": "/careers/job/314",
            },
        ]}}
        with patch.dict(eightfold.TENANTS, {"arcadis": config}), \
                patch.object(eightfold, "get_json", return_value=page):
            rows = eightfold.fetch_tenant("arcadis")
        self.assertEqual(
            [row["native_id"] for row in rows], ["311", "312", "313"]
        )
        self.assertEqual(
            eightfold.LAST_LOCATION_STATS["arcadis"],
            {"unrecognized_location": 2,
             "discarded_foreign_location": 1},
        )

    def test_api_403_falls_back_to_the_other_api_once_and_records_it(self):
        config = {
            "tenant": "arcadis", "domain": "arcadis.com", "api": "apply",
            "company": "Arcadis", "allow_empty": False,
        }
        forbidden = urllib.error.HTTPError(
            "https://arcadis.eightfold.ai/api/apply/v2/jobs",
            403, "Forbidden", None, None,
        )
        page = {"data": {"count": 1, "positions": [{
            "id": 401, "name": "Analista",
            "locations": ["Sao Paulo, Sao Paulo, Brazil"],
            "standardizedLocations": ["São Paulo, SP, BR"],
            "positionUrl": "/careers/job/401",
        }]}}
        eightfold.LAST_API_FALLBACKS.clear()
        with patch.dict(eightfold.TENANTS, {"arcadis": config}), \
                patch.object(
                    eightfold, "get_json", side_effect=[forbidden, page]
                ) as request:
            rows = eightfold.fetch_tenant("arcadis")
        self.assertEqual([row["native_id"] for row in rows], ["401"])
        self.assertIn("/api/apply/v2/jobs?", request.call_args_list[0].args[0])
        self.assertIn("/api/pcsx/search?", request.call_args_list[1].args[0])
        self.assertEqual(
            eightfold.LAST_API_FALLBACKS,
            [{"board": "arcadis", "from_api": "apply", "to_api": "pcsx"}],
        )

    def test_allow_empty_tenant_returns_no_rows_instead_of_raising(self):
        config = {
            "tenant": "nvidia", "domain": "nvidia.com", "api": "pcsx",
            "company": "NVIDIA", "allow_empty": True,
        }
        page = {"data": {"count": 0, "positions": []}}
        with patch.dict(eightfold.TENANTS, {"nvidia": config}), \
                patch.object(eightfold, "get_json", return_value=page):
            self.assertEqual(eightfold.fetch_tenant("nvidia"), [])

    def test_catalogs_are_parallel_and_failures_are_isolated(self):
        def fake_fetch_tenant(name):
            if name == "badboard":
                raise RuntimeError("boom")
            if name == "emptyboard":
                return []
            return [{"source": name, "native_id": "ok:1"}]

        tenants = {"okboard": {}, "badboard": {}, "emptyboard": {}}
        with patch.object(
            eightfold, "fetch_tenant", side_effect=fake_fetch_tenant
        ):
            rows = eightfold.fetch_all_tenants(tenants)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in eightfold.LAST_CATALOG_FAILURES], ["badboard"]
        )
        self.assertEqual(eightfold.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(eightfold.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(eightfold.LAST_CATALOG_STATS["boards_total"], 3)

    def test_seed_registers_every_tenant_api_and_exclusions(self):
        self.assertEqual(len(eightfold.TENANTS), 23)
        self.assertEqual(len(eightfold.FALLBACK_TENANTS), 1)
        self.assertEqual(len(eightfold.TARGETS), 23)
        self.assertEqual(
            sum(1 for c in eightfold.TENANTS.values() if c["api"] == "apply"), 5
        )
        self.assertEqual(
            sum(1 for c in eightfold.TENANTS.values() if c["api"] == "pcsx"), 18
        )
        self.assertNotIn("mercadolibre", eightfold.TENANTS)
        # Citi já é coletado pelo Workday com as mesmas 8 vagas BR
        # (mesmos atsJobId); coletar via Eightfold duplicaria.
        self.assertNotIn("eightfold-citi", eightfold.TENANTS)
        self.assertNotIn("citi", eightfold.TENANTS)
        self.assertEqual(
            {name for name, c in eightfold.TENANTS.items() if c["allow_empty"]},
            {"ericsson", "morganstanley", "paypal", "amdocs",
             "britishcouncil", "infineon", "nvidia"},
        )

    def test_vale_is_registered_as_a_required_catalog_source(self):
        registry = dict(REGISTRY)
        self.assertIs(registry["vale"], eightfold.fetch_vale)


if __name__ == "__main__":
    unittest.main()
