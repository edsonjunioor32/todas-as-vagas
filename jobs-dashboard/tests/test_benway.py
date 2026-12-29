# -*- coding: utf-8 -*-
"""Testes sem rede do coletor genérico Benway (sitemap + JobPosting)."""
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
ROOT = DASHBOARD.parent
sys.path.insert(0, str(DASHBOARD))

from sources import benway  # noqa: E402
import dynamic_portals  # noqa: E402
import pipeline  # noqa: E402


TODAY = date(2026, 12, 29)  # corte de frescor: 2026-10-29


def sitemap(entries):
    urls = "".join(
        f"<url><loc>{url}</loc><lastmod>{lastmod}</lastmod></url>"
        for url, lastmod in entries
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>"
    )


def detail(**overrides):
    posting = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": "Analista de Customer Success (Remoto)",
        "description": "<p>Atendimento a clientes.</p>",
        "identifier": {
            "@type": "PropertyValue",
            "name": "Grupo Fazolli LTDA",
            "value": "4wxzs8",
        },
        "datePosted": "2026-12-20",
        "hiringOrganization": {
            "@type": "Organization",
            "name": "Grupo Fazolli LTDA",
        },
        "jobLocationType": "TELECOMMUTE",
        "applicantLocationRequirements": {
            "@type": "Country",
            "name": "Brazil",
        },
        "url": (
            "https://benway.com.br/vaga/grupo-fazolli-ltda/4wxzs8/"
            "analista-de-customer-success-remoto"
        ),
        "employmentType": "FULL_TIME",
        "qualifications": "Ensino Superior; Analista Júnior",
    }
    posting.update(overrides)
    return (
        '<html><head><script type="application/ld+json">'
        + json.dumps(posting)
        + "</script></head><body>vaga</body></html>"
    )


FAZOLLI = (
    "https://benway.com.br/vaga/grupo-fazolli-ltda/4wxzs8/"
    "analista-de-customer-success-remoto"
)


def run_fetch(entries, details):
    def fake_get_text(url, **_kwargs):
        if url == benway.SITEMAP_URL:
            return sitemap(entries)
        result = details[url]
        if isinstance(result, Exception):
            raise result
        return result

    with patch.object(benway, "get_text", side_effect=fake_get_text):
        return benway.fetch(today=TODAY)


class BenwaySitemapTests(unittest.TestCase):
    def test_pipeline_cutoff_and_local_date(self):
        monday = date(2026, 12, 28)
        with patch.object(pipeline.storage, "local_today", return_value=monday):
            self.assertEqual(benway.freshness_cutoff(), date(2026, 10, 26))
        with patch.object(benway, "get_text", side_effect=[
            sitemap([(FAZOLLI, "2026-10-26")]), detail(datePosted="2026-10-26")
        ]):
            self.assertEqual(len(benway.fetch(today=monday)), 1)
        with patch.dict("os.environ", {"JOBS_MAX_AGE_MONTHS": "1"}):
            self.assertEqual(benway.freshness_cutoff(TODAY), date(2026, 11, 29))

    def test_invalid_lastmod_does_not_discard_a_valid_posting(self):
        rows = run_fetch([(FAZOLLI, "2026-11-31")], {FAZOLLI: detail()})
        self.assertEqual(len(rows), 1)
        self.assertEqual(benway.LAST_STATS["unknown_lastmod"], 1)

    def test_parse_ignores_careers_and_dedupes_by_tenant_id(self):
        vagas, invalid, carreiras = benway.parse_sitemap(sitemap([
            (FAZOLLI, "2026-12-09T18:38:33.273Z"),
            (FAZOLLI, "2026-12-09T18:38:33.273Z"),
            ("https://benway.com.br/carreiras/046/jclrh-consultoria",
             "2026-12-01T00:00:00Z"),
        ]))
        self.assertEqual(len(vagas), 1)
        self.assertEqual(vagas[0]["tenant"], "grupo-fazolli-ltda")
        self.assertEqual(vagas[0]["id"], "4wxzs8")
        self.assertEqual(invalid, [])
        self.assertEqual(carreiras, 1)

    def test_truncated_or_empty_sitemap_fails_source(self):
        with self.assertRaises(RuntimeError):
            benway.parse_sitemap("<urlset><url><loc>https://benway")
        with self.assertRaises(RuntimeError):
            benway.parse_sitemap(sitemap([
                ("https://benway.com.br/carreiras/046/jclrh",
                 "2026-12-01T00:00:00Z"),
            ]))
        self.assertTrue(benway.LAST_TRUNCATIONS)

    def test_safety_cap_records_truncation_and_fails(self):
        entries = [
            (f"https://benway.com.br/vaga/tenant-{i}/id{i}/vaga",
             "2026-12-20T00:00:00Z")
            for i in range(benway.MAX_SITEMAP_VAGAS + 1)
        ]
        with self.assertRaises(RuntimeError):
            benway.parse_sitemap(sitemap(entries))
        self.assertEqual(
            benway.LAST_TRUNCATIONS[-1]["kind"], "safety_cap"
        )


class BenwayFetchTests(unittest.TestCase):
    def test_remote_brazil_job_normalizes_confirmed_fields(self):
        rows = run_fetch(
            [(FAZOLLI, "2026-12-09T18:38:33.273Z")],
            {FAZOLLI: detail()},
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["source"], "benway")
        self.assertEqual(row["native_id"], "grupo-fazolli-ltda:4wxzs8")
        self.assertEqual(row["company"], "Grupo Fazolli LTDA")
        self.assertEqual(row["work_model"], "remote")
        self.assertEqual(row["city"], "Brasil")
        self.assertEqual(row["country"], "BR")
        self.assertEqual(row["market"], "BR")
        self.assertEqual(row["published_date"], "2026-12-20")
        self.assertEqual(row["contract_types"], ["FULL_TIME"])
        self.assertEqual(row["levels"], ["Analista Júnior"])
        self.assertIsNone(row["salary_min"])
        self.assertEqual(benway.LAST_STATS["rows"], 1)
        self.assertEqual(benway.LAST_FAILURES, [])

    def test_onsite_salary_and_location(self):
        url = "https://benway.com.br/vaga/drogarias-freire/hb1wgk/caixa"
        rows = run_fetch(
            [(url, "2026-12-29T21:11:40.977Z")],
            {url: detail(
                title="Operador(a) de Caixa",
                identifier={"@type": "PropertyValue",
                            "name": "Drogarias Freire", "value": "hb1wgk"},
                hiringOrganization={"@type": "Organization",
                                    "name": "Drogarias Freire"},
                datePosted="2026-12-29",
                jobLocationType=None,
                applicantLocationRequirements=None,
                jobLocation={
                    "@type": "Place",
                    "address": {
                        "@type": "PostalAddress",
                        "addressLocality": "Campo Grande",
                        "addressRegion": "MS",
                        "addressCountry": "BR",
                    },
                },
                baseSalary={
                    "@type": "MonetaryAmount",
                    "currency": "BRL",
                    "value": {
                        "@type": "QuantitativeValue",
                        "unitText": "MONTH",
                        "minValue": 2072,
                        "maxValue": 2400,
                    },
                },
                qualifications="Ensino médio completo; Auxiliar",
            )},
        )
        row = rows[0]
        self.assertEqual(row["work_model"], "on-site")
        self.assertEqual((row["city"], row["state"]), ("Campo Grande", "MS"))
        self.assertEqual(row["salary_min"], 2072.0)
        self.assertEqual(row["salary_max"], 2400.0)
        self.assertEqual(row["salary_currency"], "BRL")
        self.assertEqual(row["levels"], ["Auxiliar"])

    def test_old_job_discarded_by_age_even_if_edited_recently(self):
        # Caso real Fazolli: datePosted 2026-07-24, lastmod em dezembro.
        rows = run_fetch(
            [(FAZOLLI, "2026-12-09T18:38:33.273Z")],
            {FAZOLLI: detail(datePosted="2026-07-24")},
        )
        self.assertEqual(rows, [])
        self.assertEqual(benway.LAST_STATS["discarded_by_age"], 1)

    def test_stale_lastmod_prefilter_skips_detail_fetch(self):
        rows = run_fetch(
            [(FAZOLLI, "2026-10-02T18:13:55.583Z")],
            {},  # detalhe não pode ser buscado
        )
        self.assertEqual(rows, [])
        self.assertEqual(
            benway.LAST_STATS["discarded_by_age_prefilter"], 1
        )

    def test_test_tenant_excluded_and_counted(self):
        url = "https://benway.com.br/vaga/simone-teste/upj26x/auxiliar"
        rows = run_fetch([(url, "2026-11-24T18:35:14.402Z")], {})
        self.assertEqual(rows, [])
        self.assertEqual(benway.LAST_STATS["excluded_test_tenant"], 1)

    def test_foreign_explicit_discarded_unknown_location_kept(self):
        foreign = "https://benway.com.br/vaga/empresa-x/aaa111/vaga"
        unknown = "https://benway.com.br/vaga/empresa-y/bbb222/vaga"
        rows = run_fetch(
            [(foreign, "2026-12-20T00:00:00Z"),
             (unknown, "2026-12-20T00:00:00Z")],
            {
                foreign: detail(
                    identifier={"value": "aaa111", "name": "Empresa X"},
                    hiringOrganization={"name": "Empresa X"},
                    jobLocationType=None,
                    applicantLocationRequirements=None,
                    jobLocation={"address": {
                        "addressLocality": "Lisboa",
                        "addressCountry": "PT",
                    }},
                ),
                unknown: detail(
                    identifier={"value": "bbb222", "name": "Empresa Y"},
                    hiringOrganization={"name": "Empresa Y"},
                    jobLocationType=None,
                    applicantLocationRequirements=None,
                ),
            },
        )
        self.assertEqual([row["native_id"] for row in rows],
                         ["empresa-y:bbb222"])
        self.assertEqual(rows[0]["country"], "")
        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(
            benway.LAST_STATS["discarded_foreign_location"], 1
        )
        self.assertEqual(benway.LAST_STATS["unrecognized_location"], 1)

    def test_detail_failure_isolated_and_signals_partial(self):
        broken = "https://benway.com.br/vaga/empresa-z/ccc333/vaga"
        with self.assertRaises(benway.BenwayPartialError) as caught:
            run_fetch(
                [(FAZOLLI, "2026-12-09T18:38:33.273Z"),
                 (broken, "2026-12-20T00:00:00Z")],
                {FAZOLLI: detail(),
                 broken: RuntimeError("HTTP Error 503")},
            )
        self.assertEqual(len(caught.exception.rows), 1)
        self.assertEqual(len(benway.LAST_FAILURES), 1)
        self.assertEqual(benway.LAST_FAILURES[0]["tenant"], "empresa-z")
        self.assertEqual(benway.LAST_STATS["detail_failures"], 1)

    def test_invalid_sitemap_url_signals_partial(self):
        with self.assertRaises(benway.BenwayPartialError):
            run_fetch(
                [(FAZOLLI, "2026-12-09T18:38:33.273Z"),
                 ("https://benway.com.br/vaga/sem-slug/abc123",
                  "2026-12-20T00:00:00Z")],
                {FAZOLLI: detail()},
            )
        self.assertEqual(benway.LAST_STATS["sitemap_invalidas"], 1)

    def test_missing_jobposting_is_isolated_failure(self):
        with self.assertRaises(benway.BenwayPartialError) as caught:
            run_fetch(
                [(FAZOLLI, "2026-12-09T18:38:33.273Z")],
                {FAZOLLI: "<html><body>sem dados</body></html>"},
            )
        self.assertEqual(caught.exception.rows, [])


class BenwayRegistryTests(unittest.TestCase):
    def test_registered_allow_empty_and_validation_only(self):
        names = [name for name, _fetch in pipeline.REGISTRY]
        self.assertEqual(names.count("benway"), 1)
        self.assertIn("benway", pipeline.ALLOW_EMPTY_SOURCES)
        self.assertNotIn("benway", pipeline.NONEMPTY_SOURCES)
        validation = {
            name for name, _fetch in dynamic_portals.VALIDATION_SOURCES
        }
        self.assertIn("benway", validation)
        self.assertIn(
            "benway", dynamic_portals.VALIDATION_ALLOW_EMPTY_SOURCES
        )

    def test_labels_present_in_app_worker_and_telegram(self):
        app = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
        worker = (ROOT / "docs" / "jobs-worker.js").read_text(
            encoding="utf-8"
        )
        telegram = (DASHBOARD / "notify_telegram.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("benway: 'Benway'", app)
        self.assertIn("benway: 'Benway'", worker)
        self.assertIn('"benway": "Benway"', telegram)


class BenwayLocationTests(unittest.TestCase):
    portugal = {"@type": "Country", "name": "Portugal"}
    brasil = {"@type": "Country", "name": "Brasil"}
    lisboa = {"address": {"addressCountry": "PT", "addressLocality": "Lisboa"}}
    recife = {"address": {"addressCountry": brasil, "addressLocality": "Recife",
                          "addressRegion": "PE"}}

    def collect(self, places, requirements=None, remote=False):
        html = detail(
            title="Analista", jobLocation=places,
            applicantLocationRequirements=requirements,
            jobLocationType="TELECOMMUTE" if remote else None,
        )
        return run_fetch([(FAZOLLI, "2026-12-20")], {FAZOLLI: html})

    def test_country_object_and_brazilian_address_win_in_either_order(self):
        for places in (self.recife, [self.lisboa, self.recife],
                       [self.recife, self.lisboa]):
            with self.subTest(places=places):
                row, = self.collect(places)
                self.assertEqual((row["city"], row["state"], row["country"]),
                                 ("Recife", "PE", "BR"))
                self.assertEqual(row["work_model"], "on-site")

    def test_foreign_only_lists_are_filtered(self):
        self.assertEqual(self.collect([self.lisboa]), [])
        self.assertEqual(benway.LAST_STATS["discarded_foreign_location"], 1)
        self.assertEqual(self.collect(None, [self.portugal], remote=True), [])
        self.assertEqual(benway.LAST_STATS["discarded_foreign_location"], 1)

    def test_remote_eligibility_does_not_copy_foreign_office(self):
        for countries in ([self.portugal, self.brasil], [self.brasil, self.portugal]):
            row, = self.collect(self.lisboa, countries, remote=True)
            self.assertEqual((row["city"], row["country"], row["work_model"]),
                             ("Brasil", "BR", "remote"))

    def test_telecommute_with_address_stays_remote(self):
        row, = self.collect(self.recife, self.brasil, remote=True)
        self.assertEqual((row["city"], row["work_model"]), ("Recife", "remote"))
        self.assertEqual(self.collect(self.recife, [self.portugal], remote=True), [])

    def test_remote_region_is_not_excluded_by_foreign_office(self):
        region = {"@type": "AdministrativeArea", "name": "Sudeste"}
        row, = self.collect(self.lisboa, [self.portugal, region], remote=True)
        self.assertEqual((row["city"], row["country"]), ("", ""))
        self.assertEqual(benway.LAST_STATS["unrecognized_location"], 1)

    def test_region_names_are_not_foreign_countries(self):
        for region in ({"@type": "State", "name": "São Paulo"},
                       {"name": "SP"}, {"@type": "AdministrativeArea", "name": "Sul"}):
            with self.subTest(region=region):
                row, = self.collect(None, region, remote=True)
                self.assertEqual(row["work_model"], "remote")
                self.assertEqual(benway.LAST_STATS["discarded_foreign_location"], 0)


if __name__ == "__main__":
    unittest.main()
