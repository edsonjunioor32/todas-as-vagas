import os
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sources import recrut_ai, requested_portals_27082026 as requested, solides, taggui
from storage import ACTIVE_PUBLIC_FEED_SOURCES


class RecrutAiSourceTests(unittest.TestCase):
    def test_registry_has_all_tenants_and_savegnago_combines_boards(self):
        names = {name for name, _ in recrut_ai.TARGETS}
        # Seed externa: 15 tenants originais + 50 novos validados da
        # enumeração de 2026-12-11 (2 boards de teste/internos ficam fora;
        # 5 vivos sem vagas são allow_empty).
        self.assertEqual(len(recrut_ai.TENANTS), 65)
        self.assertEqual(len(recrut_ai.FALLBACK_TENANTS), 15)
        self.assertEqual(len(names), 65)
        self.assertTrue({
            "petlove", "economart", "savegnago", "grupoluck", "grupokoch",
            "atakarejo", "bravante", "supermercadosvianense", "recibom",
            "vagasdiaadia", "grupovanguarda", "tirol", "novomateus", "insi",
            "datum", "shibata", "ebdgrupo", "muffato",
        } <= names)
        for test_slug in ("talentfaster", "vempra"):
            self.assertNotIn(test_slug, names)
        self.assertEqual(
            {config["source"] for config in recrut_ai.TENANTS
             if config.get("allow_empty")},
            {"carreirassolareviva", "clin", "commcenter", "gcb",
             "mdcnossostalentos"},
        )
        savegnago = next(
            config for config in recrut_ai.TENANTS if config["source"] == "savegnago"
        )
        self.assertEqual(len(savegnago["urls"]), 2)

    def test_empty_allow_empty_board_returns_no_rows(self):
        config = next(
            config for config in recrut_ai.TENANTS if config["source"] == "clin"
        )
        with patch.object(recrut_ai, "_listing_links", return_value=[]):
            self.assertEqual(recrut_ai._fetch_tenant(config), [])

    def test_board_404_fails_fast_without_browser(self):
        error = urllib.error.HTTPError(
            "https://bravante.jobs.recrut.ai/", 404, "Not Found", {}, None
        )
        with (
            patch.object(recrut_ai, "get_text", side_effect=error),
            patch.object(recrut_ai, "rendered_paginated_links") as browser,
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                recrut_ai._fetch_tenant({
                    "source": "bravante", "company": "Grupo Bravante",
                    "urls": ("https://bravante.jobs.recrut.ai/",),
                })
            # 404 não é vazio legítimo nem para board allow_empty.
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                recrut_ai._fetch_tenant({
                    "source": "clin", "company": "Clin",
                    "allow_empty": True,
                    "urls": ("https://clin.jobs.recrut.ai/",),
                })
        browser.assert_not_called()

    def test_tenant_with_second_url_survives_first_404(self):
        from sources._errors import SourceFormatError

        config = {
            "source": "savegnago", "company": "Grupo Savegnago",
            "urls": (
                "https://example.jobs.recrut.ai/",
                "https://example.jobs.recrut.ai/loja/",
            ),
        }
        with (
            patch.object(
                recrut_ai, "_listing_links",
                side_effect=[
                    SourceFormatError("HTTP 404"),
                    [("https://example.jobs.recrut.ai/job/ABC123", "")],
                ],
            ),
            patch.object(
                recrut_ai, "_parse_detail",
                return_value={"native_id": "ABC123", "title": "Vaga"},
            ),
        ):
            rows = recrut_ai._fetch_tenant(config)
        self.assertEqual([row["native_id"] for row in rows], ["ABC123"])

    def test_catalogs_are_parallel_and_failures_are_isolated(self):
        tenants = (
            {"source": "okboard", "company": "OK",
             "urls": ("https://okboard.jobs.recrut.ai/",)},
            {"source": "badboard", "company": "Bad",
             "urls": ("https://badboard.jobs.recrut.ai/",)},
            {"source": "emptyboard", "company": "Empty", "allow_empty": True,
             "urls": ("https://emptyboard.jobs.recrut.ai/",)},
        )

        def fake_fetch_tenant(config):
            if config["source"] == "badboard":
                raise RuntimeError("boom")
            if config["source"] == "emptyboard":
                return []
            return [{"source": "okboard", "company": "OK",
                     "native_id": "ABC123"}]

        with patch.object(
            recrut_ai, "_fetch_tenant", side_effect=fake_fetch_tenant
        ):
            rows = recrut_ai.fetch_all_tenants(tenants)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in recrut_ai.LAST_CATALOG_FAILURES], ["badboard"]
        )
        self.assertEqual(recrut_ai.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(recrut_ai.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(recrut_ai.LAST_CATALOG_STATS["boards_total"], 3)

    def test_insi_uses_its_public_recrut_ai_board(self):
        insi = next(
            config for config in recrut_ai.TENANTS if config["source"] == "insi"
        )
        self.assertEqual(insi["company"], "Insi")
        self.assertEqual(insi["urls"], ("https://insi.jobs.recrut.ai/vagas",))
        self.assertIn("insi", ACTIVE_PUBLIC_FEED_SOURCES)

    def test_datum_uses_its_public_recrut_ai_board(self):
        datum = next(
            config for config in recrut_ai.TENANTS if config["source"] == "datum"
        )
        self.assertEqual(datum["company"], "Datum")
        self.assertEqual(datum["urls"], ("https://datum.jobs.recrut.ai/",))
        self.assertIn("datum", ACTIVE_PUBLIC_FEED_SOURCES)

    def test_recrut_urls_canonicalize_and_ignore_invalid(self):
        self.assertEqual(
            recrut_ai._canonical_url(
                "https://petlove.jobs.recrut.ai/job/da2214?utm_source=x"
            ),
            "https://petlove.jobs.recrut.ai/job/DA2214",
        )
        self.assertEqual(
            recrut_ai._canonical_url("https://petlove.jobs.recrut.ai/job/"),
            "",
        )

    def test_recrut_apply_urls_canonicalize_to_job_with_stable_id(self):
        # Board só-/apply/ (ex.: clin, com prefixo de marca) e board
        # /job/ carregam o mesmo CODE: a URL canônica e o native_id
        # são os mesmos nos dois padrões.
        self.assertEqual(
            recrut_ai._canonical_url(
                "https://clin.jobs.recrut.ai/agisales/apply/hhsj8k?utm_source=x"
            ),
            "https://clin.jobs.recrut.ai/job/HHSJ8K",
        )
        self.assertEqual(
            recrut_ai._canonical_url(
                "https://clin.jobs.recrut.ai/apply/HHSJ8K/"
            ),
            "https://clin.jobs.recrut.ai/job/HHSJ8K",
        )
        self.assertEqual(
            recrut_ai._job_id("https://clin.jobs.recrut.ai/agisales/apply/HHSJ8K"),
            recrut_ai._job_id("https://clin.jobs.recrut.ai/job/HHSJ8K"),
        )
        self.assertEqual(
            recrut_ai._canonical_url("https://clin.jobs.recrut.ai/apply/"),
            "",
        )
        self.assertEqual(
            recrut_ai._canonical_url(
                "https://clin.jobs.recrut.ai/apply/HHSJ8KX"
            ),
            "",
        )

    def test_recrut_static_links_dedupe_job_and_apply_patterns(self):
        markup = """
        <a href="/agisales/apply/HHSJ8K">AGISALES</a>
        <a href="https://clin.jobs.recrut.ai/job/HHSJ8K">AGISALES</a>
        <a href="/apply/ABC123">Outra vaga</a>
        <a href="https://outro.jobs.recrut.ai/apply/ZZZ999">Outro board</a>
        """
        links = recrut_ai._static_links(
            "https://clin.jobs.recrut.ai/", markup
        )
        self.assertEqual(
            [url for url, _label in links],
            [
                "https://clin.jobs.recrut.ai/agisales/apply/HHSJ8K",
                "https://clin.jobs.recrut.ai/apply/ABC123",
            ],
        )

    def test_recrut_apply_only_allow_empty_board_returns_the_vacancy(self):
        # Regressão: board allow_empty com 1 vaga só em /apply/ era lido
        # como vazio legítimo e a fonte era limpa. Agora a vaga entra,
        # uma única vez mesmo se os dois padrões aparecerem.
        config = {
            "source": "clin", "company": "Clin", "allow_empty": True,
            "urls": ("https://clin.jobs.recrut.ai/",),
        }
        detail_calls = []

        def fake_detail(source, company, url, label=""):
            detail_calls.append(url)
            return {"native_id": recrut_ai._job_id(url), "title": "AGISALES"}

        with (
            patch.object(
                recrut_ai, "_listing_links",
                return_value=[
                    ("https://clin.jobs.recrut.ai/agisales/apply/HHSJ8K", ""),
                    ("https://clin.jobs.recrut.ai/job/HHSJ8K", ""),
                ],
            ),
            patch.object(recrut_ai, "_parse_detail", side_effect=fake_detail),
        ):
            rows = recrut_ai._fetch_tenant(config)
        self.assertEqual([row["native_id"] for row in rows], ["HHSJ8K"])
        self.assertEqual(
            detail_calls, ["https://clin.jobs.recrut.ai/agisales/apply/HHSJ8K"]
        )

    def test_apply_only_failed_detail_is_not_an_empty_board(self):
        config = dict(source="clin", company="Clin", allow_empty=True,
                      urls=("https://clin.jobs.recrut.ai/",))
        with patch.object(recrut_ai, "get_text", return_value='<a href="/agisales/apply/HHSJ8K">'), \
             patch.object(recrut_ai, "_parse_detail", side_effect=TimeoutError):
            with self.assertRaises(RuntimeError):
                recrut_ai._fetch_tenant(config)

    def test_recrut_rendered_listing_pattern_accepts_apply_and_job(self):
        import re

        with (
            patch.object(recrut_ai, "get_text", return_value="<html></html>"),
            patch.object(
                recrut_ai, "rendered_paginated_links", return_value=[]
            ) as rendered,
        ):
            self.assertEqual(
                recrut_ai._listing_links("https://clin.jobs.recrut.ai/"), []
            )
        pattern = rendered.call_args.args[1]
        self.assertIsNotNone(
            re.search(pattern, "https://clin.jobs.recrut.ai/agisales/apply/HHSJ8K", re.I)
        )
        self.assertIsNotNone(
            re.search(pattern, "https://petlove.jobs.recrut.ai/job/H9K556", re.I)
        )
        self.assertIsNone(
            re.search(pattern, "https://clin.jobs.recrut.ai/apply/HHSJ8", re.I)
        )

    def test_recrut_ai_uses_header_title_and_modality(self):
        markup = """
        <h1>Descrição da Vaga</h1>
        <h2>Analista de Suporte Sênior (Sustentação de Aplicações) 620Q8L</h2>
        <div>Híbrido · São Leopoldo-RS</div>
        <div>O que buscamos?</div>
        <p>Modelo predominantemente remoto, com atividades presenciais quando necessário.</p>
        """
        with patch.object(recrut_ai, "get_text", return_value=markup):
            row = recrut_ai._parse_detail(
                "insi",
                "Insi",
                "https://insi.jobs.recrut.ai/job/620Q8L",
            )
        self.assertEqual(
            row["title"],
            "Analista de Suporte Sênior (Sustentação de Aplicações) 620Q8L",
        )
        self.assertEqual(row["work_model"], "hybrid")
        self.assertEqual(row["city"], "São Leopoldo")
        self.assertEqual(row["state"], "RS")

    def test_huntit_detail_uses_jsonld_date_location_and_modality(self):
        markup = """
        <script type="application/ld+json">
        {"@type":"JobPosting","title":"Analista de Redes Nível 2",
         "datePosted":"2026-07-02T00:00:00-03:00",
         "description":"Atuação em formato híbrido.",
         "jobLocation":{"address":{"addressLocality":"São Paulo",
         "addressRegion":"SP","addressCountry":"BR"}}}
        </script>
        """
        with patch.object(requested, "get_text", return_value=markup):
            rows = requested._jsonld_rows(
                "huntit",
                "https://huntit.com.br/vaga/analista-de-redes-n-vel-2-uy00878q/",
                "Hunt IT",
            )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["published_date"], "2026-07-02T00:00:00-03:00")
        self.assertEqual(rows[0]["city"], "São Paulo, SP")
        self.assertEqual(rows[0]["work_model"], "hybrid")

    def test_huntit_detail_accepts_brazilian_uf_and_visible_presencial_badge(self):
        markup = """
        <div>location_on Blumenau, SC (Presencial) schedule</div>
        <script type="application/ld+json">
        {"@type":"JobPosting","title":"Analista de Suporte",
         "identifier":{"value":"huntit-blumenau-1"},
         "description":"Atendimento ao cliente e suporte técnico.",
         "jobLocation":{"address":{"addressLocality":"Blumenau",
         "addressRegion":"SC","addressCountry":"BR"}}}
        </script>
        """
        rows = requested._jsonld_rows_from_page(
            "huntit",
            "https://huntit.com.br/vaga/analista-de-suporte/",
            "Hunt IT",
            markup,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["city"], "Blumenau, SC")
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["work_model"], "on-site")

    def test_huntit_detail_reads_modality_after_description_prefix(self):
        description = "Requisitos e responsabilidades. " * 80
        description += " Local: Presencial em Blumenau - SC."
        markup = f"""
        <script type="application/ld+json">
        {{"@type":"JobPosting","title":"Analista de Operações",
         "description":{json.dumps(description)},
         "jobLocation":{{"address":{{"addressLocality":"Blumenau",
         "addressRegion":"SC","addressCountry":"BR"}}}}}}
        </script>
        """
        rows = requested._jsonld_rows_from_page(
            "huntit",
            "https://huntit.com.br/vaga/analista-de-operacoes/",
            "Hunt IT",
            markup,
        )
        self.assertEqual(len(rows), 1)
        self.assertGreater(len(description), 1800)
        self.assertEqual(rows[0]["work_model"], "on-site")

    def test_huntit_detail_failure_preserves_fallback_without_inventing_modality(self):
        fallback = {
            "native_id": "huntit-fallback-1",
            "title": "Analista de Suporte",
            "url": "https://huntit.com.br/vaga/analista-de-suporte/",
            "work_model": "",
            "city": "",
            "country": "BR",
            "market": "BR",
        }
        with patch.object(requested, "_jsonld_rows", side_effect=RuntimeError("timeout")):
            rows = requested._enrich_huntit_rows([fallback])
        self.assertEqual(rows, [fallback])
        self.assertEqual(rows[0]["work_model"], "")

    def test_taggui_identity_canonicalization(self):
        url = taggui._canonical_url(
            "https://rs.tagguirh.com.br/visualizar-vaga/valemat/2181?x=1"
        )
        self.assertEqual(
            url,
            "https://rs.tagguirh.com.br/visualizar-vaga/valemat/2181",
        )
        self.assertEqual(taggui._native_id(url), "valemat:2181")

    def test_solides_default_cap(self):
        self.assertEqual(solides.DEFAULT_MAX_PAGES, 600)

    def test_solides_respects_configured_cap(self):
        calls = []

        def fake_page(page, cache_stats=None):
            calls.append(page)
            return {"totalPages": 1000}, []

        with patch.dict(
            os.environ,
            {"SOLIDES_MAX_PAGES": "600", "SOLIDES_WORKERS": "1"},
            clear=False,
        ), patch.object(solides, "_page", side_effect=fake_page):
            solides.fetch()

        self.assertEqual(len(calls), 600)


if __name__ == "__main__":
    unittest.main()

