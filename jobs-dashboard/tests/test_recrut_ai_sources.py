import os
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sources import recrut_ai, requested_portals_27082026 as requested, solides, taggui
from storage import ACTIVE_PUBLIC_FEED_SOURCES


class RecrutAiSourceTests(unittest.TestCase):
    def test_registry_has_all_tenants_and_savegnago_combines_boards(self):
        names = {name for name, _ in recrut_ai.TARGETS}
        self.assertEqual(
            names,
            {
                "petlove",
                "economart",
                "savegnago",
                "grupoluck",
                "grupokoch",
                "atakarejo",
                "bravante",
                "supermercadosvianense",
                "recibom",
                "vagasdiaadia",
                "grupovanguarda",
                "tirol",
                "novomateus",
                "insi",
                "datum",
            },
        )
        savegnago = next(
            config for config in recrut_ai.TENANTS if config["source"] == "savegnago"
        )
        self.assertEqual(len(savegnago["urls"]), 2)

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

