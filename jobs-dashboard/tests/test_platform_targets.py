# -*- coding: utf-8 -*-
"""Fontes geradas a partir das configurações por plataforma (sem rede)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

from sources import (  # noqa: E402
    REGISTRY,
    abler,
    ats_boards,
    compleo,
    quickin,
    requested_portals_03092026,
    requested_portals_27082026,
    requested_portals_29082026,
    requested_portals_aug2026,
    sankhya_senior,
    totvs,
    workday,
)

WORKDAY_SOURCES = ["avanade", "santander", "iberdrola", "iqvia", "mdlz", "edenred", "acciona"]
ABLER_SOURCES = ["talentodovalesc", "precisionrh"]
LEVER_SOURCES = ["flash", "neon", "zippi", "bv"]


class PlatformTargetTests(unittest.TestCase):
    def test_targets_are_generated_from_each_platform_config(self):
        self.assertEqual([name for name, _ in workday.TARGETS], list(workday.TENANTS))
        self.assertEqual([name for name, _ in abler.BOARD_TARGETS],
                         [source for source, _sub, _company in abler.BOARDS])
        self.assertEqual([name for name, _ in ats_boards.LEVER_BOARD_TARGETS],
                         [source for source, _board, _company in ats_boards.LEVER_BOARDS])
        self.assertEqual([name for name, _ in quickin.COMPANY_TARGETS], list(quickin.QUICKIN_TENANTS))
        self.assertEqual(len(quickin.COMPANY_TARGETS), 155)
        self.assertEqual(
            [name for name, _ in sankhya_senior.MINDSIGHT_TARGETS],
            [slug for slug, _company in sankhya_senior.MINDSIGHT_BOARDS],
        )
        self.assertEqual(len(sankhya_senior.MINDSIGHT_BOARDS), 19)
        # TOTVS: seed externa com os 22 originais + 619 válidos da enumeração
        # de 2026-12-11 (5 boards aparentemente de teste ficam fora).
        self.assertEqual(len(totvs.BOARDS), 641)
        self.assertEqual(len(totvs.FALLBACK_BOARDS), 22)
        self.assertTrue(totvs.BOARDS["vempratotvs"]["required"])
        for test_slug in ("agabriellateste", "oportunidadesconfidenciais",
                          "admissaodigital", "inglesteste", "pagtestesenacpi"):
            self.assertNotIn(test_slug, totvs.BOARDS)

    def test_totvs_catalogs_are_parallel_and_failures_are_isolated(self):
        boards = {
            "vempratotvs": {"company": "TOTVS", "catalog": "extended", "required": True},
            "okboard": {"company": "OK", "catalog": "extended"},
            "badboard": {"company": "Bad", "catalog": "extended"},
        }
        primary = [{"company": "TOTVS", "native_id": f"vempratotvs:{i}"} for i in range(20)]

        def fake_fetch_board(board, _config):
            if board == "badboard":
                raise RuntimeError("boom")
            return primary if board == "vempratotvs" else [
                {"company": "OK", "native_id": "okboard:1"}
            ]

        with patch.object(totvs, "_load_boards", return_value=boards), \
                patch.object(totvs, "_fetch_board", side_effect=fake_fetch_board), \
                patch.object(totvs, "_enrich", side_effect=lambda row: (row, True)):
            rows = totvs.fetch()
        self.assertEqual(len(rows), 21)
        self.assertEqual([f["board"] for f in totvs.LAST_CATALOG_FAILURES], ["badboard"])
        self.assertEqual(totvs.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(totvs.LAST_CATALOG_STATS["boards_total"], 3)

    def test_registry_keeps_every_source_name_once_and_uses_platform_fetchers(self):
        names = [name for name, _ in REGISTRY]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(REGISTRY), 319)
        registry = dict(REGISTRY)
        expectations = (
            (WORKDAY_SOURCES, workday.FETCHERS),
            (ABLER_SOURCES, abler.BOARD_FETCHERS),
            (LEVER_SOURCES, ats_boards.LEVER_BOARD_FETCHERS),
            (["providerit", "beq", "emphasys"], compleo.BOARD_FETCHERS),
            (["pontotel", "grupolev", "true"], sankhya_senior.MINDSIGHT_FETCHERS),
        )
        for sources, fetchers in expectations:
            for name in sources:
                with self.subTest(source=name):
                    self.assertEqual(names.count(name), 1)
                    self.assertIs(registry[name], fetchers[name])

    def test_legacy_module_keeps_aliases_and_dynamic_portal_targets(self):
        legacy = requested_portals_27082026
        self.assertIs(legacy.WORKDAY, workday.TENANTS)
        self.assertIs(legacy._workday_rows, workday.fetch_tenant)
        self.assertIs(legacy._abler_rows, abler.fetch_board)
        self.assertIs(legacy.fetch_lever_board, ats_boards.fetch_lever_board)
        self.assertIs(legacy.fetch_abler_talentodovalesc, abler.BOARD_FETCHERS["talentodovalesc"])
        self.assertIs(legacy.fetch_beq, compleo.BOARD_FETCHERS["beq"])
        self.assertIs(requested_portals_aug2026.fetch_providerit, compleo.BOARD_FETCHERS["providerit"])
        self.assertIs(requested_portals_03092026.fetch_emphasys, compleo.BOARD_FETCHERS["emphasys"])
        self.assertIs(requested_portals_03092026.COMPANY_LABELS, quickin.COMPANY_LABELS)
        self.assertIs(requested_portals_03092026.QUICKIN_TENANTS, quickin.QUICKIN_TENANTS)
        self.assertIs(requested_portals_03092026.QUICKIN_TARGETS, quickin.COMPANY_TARGETS)
        self.assertIn("cprocco", quickin.COMPANY_LABELS)
        self.assertFalse(hasattr(legacy, "NEXT_DATA_RE"))
        self.assertFalse(hasattr(legacy, "_next_data"))
        for name in WORKDAY_SOURCES:
            self.assertIs(getattr(legacy, f"fetch_{name}"), workday.FETCHERS[name])
        for name in LEVER_SOURCES:
            self.assertIs(getattr(legacy, f"fetch_{name}"), ats_boards.LEVER_BOARD_FETCHERS[name])
        for slug, _company in sankhya_senior.MINDSIGHT_BOARDS:
            self.assertIs(
                getattr(sankhya_senior, f"fetch_{slug}"),
                sankhya_senior.MINDSIGHT_FETCHERS[slug],
            )
        # Validador e mesclador de portais dinâmicos dependem desta lista.
        self.assertEqual(
            [name for name, _ in legacy.TARGETS],
            ["avanade", "huntit", "talentodovalesc", "precisionrh", "beq", "forza",
             "saleco", "elis", "flash", "neon", "zippi", "bv", "santander",
             "iberdrola", "iqvia", "mdlz", "edenred"],
        )
        self.assertEqual(
            [name for name, _ in requested_portals_29082026.TARGETS],
            ["esig", "pontotel", "grupolev", "fiotec", "pessoaepessoa", "grupokothe",
             "jb3investimentos", "osklen", "finayatech", "yellowipe", "somosglobal",
             "revemar", "insper", "guaranamineiro", "tivit", "overlabs", "sicoobcocred",
             "liquidz", "btcreditos", "glcapital", "grupoamigao", "true"],
        )

    def test_fetchers_have_descriptive_names(self):
        self.assertEqual(workday.FETCHERS["mdlz"].__name__, "fetch_mdlz")
        self.assertEqual(abler.BOARD_FETCHERS["precisionrh"].__name__, "fetch_precisionrh")
        self.assertEqual(ats_boards.LEVER_BOARD_FETCHERS["bv"].__name__, "fetch_bv")
        self.assertEqual(compleo.BOARD_FETCHERS["emphasys"].__name__, "fetch_emphasys")
        self.assertEqual(sankhya_senior.MINDSIGHT_FETCHERS["azify"].__name__, "fetch_azify")

    def test_lever_board_rows_keep_source_company_and_market(self):
        payload = [{
            "id": "abc",
            "text": "Pessoa Desenvolvedora",
            "hostedUrl": "https://jobs.lever.co/flashapp/abc",
            "createdAt": 1762300800000,
            "categories": {"location": "São Paulo", "commitment": "Remoto",
                           "department": "Engenharia"},
        }]
        with patch.object(ats_boards, "get_json", return_value=payload) as request:
            rows = ats_boards.LEVER_BOARD_FETCHERS["flash"]()
        self.assertIn("api.lever.co/v0/postings/flashapp", request.call_args.args[0])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "flash")
        self.assertEqual(rows[0]["company"], "Flash")
        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(rows[0]["categories"], ["Engenharia"])

    def test_empty_lever_board_fails_loudly(self):
        with patch.object(ats_boards, "get_json", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "Lever/neon returned no vacancies"):
                ats_boards.LEVER_BOARD_FETCHERS["neon"]()


if __name__ == "__main__":
    unittest.main()
