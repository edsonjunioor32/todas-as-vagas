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
    convagas,
    eightfold,
    oracle_careers,
    quickin,
    recrut_ai,
    rippling,
    requested_portals_03092026,
    requested_portals_27082026,
    requested_portals_29082026,
    requested_portals_aug2026,
    sankhya_senior,
    totvs,
    trakstar,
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
        # Quickin: seed externa com os 155 originais + 210 novos válidos da
        # enumeração de 2026-12-11 (219 confirmados - 9 aliases
        # deduplicados; 2 boards de teste ficam fora). assefaz/stone têm
        # nome de fonte namespacado por colisão com fonte existente/pausada.
        self.assertEqual(len(quickin.QUICKIN_BOARDS), 365)
        self.assertEqual(len(quickin.FALLBACK_TENANTS), 155)
        self.assertEqual(len(quickin.COMPANY_TARGETS), 365)
        self.assertEqual(
            [name for name, _ in quickin.COMPANY_TARGETS],
            [config["source"] for config in quickin.QUICKIN_BOARDS.values()],
        )
        for test_slug in ("demo2", "demonstracao1", "wetalentgestaodepessoas",
                          "dunorte", "aknor-rh", "aknor-services", "lexdus"):
            self.assertNotIn(test_slug, quickin.QUICKIN_BOARDS)
        self.assertEqual(quickin.QUICKIN_BOARDS["assefaz"]["source"], "quickin-assefaz")
        self.assertEqual(quickin.QUICKIN_BOARDS["stone"]["source"], "quickin-stone")
        self.assertEqual(quickin.QUICKIN_BOARDS["mperfetto"]["source"], "quickin-mperfetto")
        # Mindsight: seed externa com os 19 originais + 150 novos validados
        # da enumeração de 2026-12-11 (3 boards de teste ficam fora);
        # azify continua pausado e fora dos alvos ativos.
        self.assertEqual(
            [name for name, _ in sankhya_senior.MINDSIGHT_TARGETS],
            [slug for slug, _company in sankhya_senior.MINDSIGHT_BOARDS],
        )
        self.assertEqual(len(sankhya_senior.MINDSIGHT_BOARDS), 169)
        self.assertEqual(len(sankhya_senior.FALLBACK_BOARDS), 19)
        self.assertEqual(len(sankhya_senior.MINDSIGHT_ACTIVE_TARGETS), 168)
        self.assertNotIn(
            "azify", [name for name, _ in sankhya_senior.MINDSIGHT_ACTIVE_TARGETS]
        )
        self.assertTrue(sankhya_senior.MINDSIGHT_BOARD_CONFIGS["azify"]["paused"])
        self.assertTrue(sankhya_senior.MINDSIGHT_BOARD_CONFIGS["fiotec"]["allow_empty"])
        self.assertTrue(sankhya_senior.MINDSIGHT_BOARD_CONFIGS["overlabs"]["allow_empty"])
        for board in ("indiq", "rhville", "voerh"):
            self.assertTrue(quickin.QUICKIN_BOARDS[board]["allow_empty"])
        self.assertIn("entera", convagas.ALLOW_EMPTY_SOURCES)
        for test_slug in ("demoprodutos", "pilotomindsight", "sankhyateste"):
            self.assertNotIn(test_slug, sankhya_senior.MINDSIGHT_BOARD_CONFIGS)
        # TOTVS: seed externa com os 22 originais + 619 válidos da enumeração
        # de 2026-12-11 (5 boards aparentemente de teste ficam fora).
        self.assertEqual(len(totvs.BOARDS), 641)
        self.assertEqual(len(totvs.FALLBACK_BOARDS), 22)
        self.assertTrue(totvs.BOARDS["vempratotvs"]["required"])
        for test_slug in ("agabriellateste", "oportunidadesconfidenciais",
                          "admissaodigital", "inglesteste", "pagtestesenacpi"):
            self.assertNotIn(test_slug, totvs.BOARDS)

        # Recrut.AI: seed externa com os 15 originais + 50 novos validados
        # da enumeração de 2026-12-11 (2 boards de teste/internos fora;
        # 5 vivos sem vagas são allow_empty).
        self.assertEqual(len(recrut_ai.TENANTS), 65)
        self.assertEqual(len(recrut_ai.FALLBACK_TENANTS), 15)
        self.assertEqual(len(recrut_ai.TARGETS), 65)
        for test_slug in ("talentfaster", "vempra"):
            self.assertNotIn(test_slug, [name for name, _ in recrut_ai.TARGETS])
        # Compleo atual: seed externa com os 20 boards originais + 34 novos
        # validados da enumeração de 2026-12-11, agrupados por fonte
        # (sub-boards no pai, deduplicados por native_id); providerit/beq/
        # emphasys seguem registrados fora de compleo.TARGETS.
        # Compleo legado mesclado em 2026-12-12: +20 tenants
        # {tenant}.compleo.com.br (pattern legacy, allow_empty) na mesma
        # seed/fluxo; lince/stautrh legados fora por duplicidade com os
        # boards atuais homônimos e ntconsult sem duplicar.
        self.assertEqual(len(compleo.BOARDS), 74)
        self.assertEqual(len(compleo.FALLBACK_BOARDS), 20)
        self.assertEqual(len(compleo.BOARD_GROUPS), 58)
        self.assertEqual(len(compleo.TARGETS), 55)
        legacy_boards = {
            key: config for key, config in compleo.BOARDS.items()
            if config.get("pattern") == "legacy"
        }
        self.assertEqual(len(legacy_boards), 20)
        self.assertTrue(all(
            config.get("allow_empty") for config in legacy_boards.values()
        ))
        self.assertEqual(
            compleo.BOARDS["grupoultra@legacy"]["board"], "grupoultra"
        )
        self.assertIn("grupoultra", compleo.BOARD_GROUPS)
        self.assertIn(
            "grupoultra", [name for name, _ in compleo.TARGETS]
        )
        for duplicate in ("lince@legacy", "stautrh@legacy"):
            self.assertNotIn(duplicate, compleo.BOARDS)
        self.assertEqual(compleo.BOARDS["lince"]["pattern"], "jobs")
        self.assertEqual(compleo.BOARDS["stautrh"]["pattern"], "jobs")
        self.assertNotIn("ntconsult@legacy", compleo.BOARDS)
        self.assertNotIn(
            "ntconsult", [name for name, _ in compleo.TARGETS]
        )
        for test_slug in ("empresatst@legacy", "webp@legacy"):
            self.assertNotIn(test_slug, compleo.BOARDS)
        self.assertEqual(
            compleo.BOARD_GROUPS["grandy"]["boards"],
            ["grandy", "grandy.supermercadogule", "grandy.sanrafael",
             "grandy.casanova", "grandy.cba", "grandy.gentilealves",
             "grandy.roo"],
        )
        self.assertEqual(
            compleo.BOARD_GROUPS["huntrh"]["boards"],
            ["huntrh", "huntrh.huntit"],
        )
        for external in ("providerit", "beq", "emphasys"):
            self.assertNotIn(external, [name for name, _ in compleo.TARGETS])
            self.assertIn(external, compleo.BOARD_FETCHERS)

        # Workday: seed externa com os 7 originais + 66 novos validados
        # da enumeração de 2026-12-12 (1.317 vagas BR) + Toyota/TLAC
        # validado ao vivo em 2026-12-29 (109 vagas, 101 BR coletáveis)
        # + 51 boards da reenumeração de 2026-12-29 (1.325 vagas BR na
        # foto; Compassion e NTT DATA segurados fora); os dois sites
        # Brookfield agrupam numa fonte só (124 fontes, 125 boards) e
        # accenture/fiserv são namespacados por colisão com fontes
        # existentes de outros coletores. PwC não é duplicada.
        self.assertEqual(len(workday.TENANTS), 124)
        self.assertEqual(len(workday.FALLBACK_TENANTS), 7)
        self.assertEqual(len(workday.TARGETS), 124)
        self.assertEqual(
            sum(len(c["sites"]) for c in workday.TENANTS.values()), 125
        )
        # Toyota/TLAC não expõe faceta de país: filtro no cliente com
        # location_tokens das plantas; board grande, sem allow_empty.
        self.assertIn("toyota", workday.TENANTS)
        self.assertFalse(workday.TENANTS["toyota"].get("brazil_facet"))
        self.assertFalse(workday.TENANTS["toyota"]["allow_empty"])
        self.assertIn(
            "Porto Feliz", workday.TENANTS["toyota"]["location_tokens"]
        )
        self.assertEqual(len(workday.TENANTS["brookfield"]["sites"]), 2)
        self.assertIn("workday-accenture", workday.TENANTS)
        self.assertIn("workday-fiserv", workday.TENANTS)
        self.assertNotIn("pwc", workday.TENANTS)
        self.assertTrue(workday.TENANTS["workday-accenture"]["brazil_facet"])
        self.assertTrue(workday.TENANTS["genesys"]["allow_empty"])
        self.assertTrue(workday.TENANTS["expanscience"]["allow_empty"])
        # Reenumeração 2026-12-29: facetas com parâmetro exato da tabela,
        # inclusive os casos mal nomeados/especiais; segurados fora.
        self.assertEqual(
            list(workday.TENANTS["qiagen"]["brazil_facet"]), ["startDate"])
        self.assertEqual(
            list(workday.TENANTS["exadel"]["brazil_facet"]), ["locations"])
        self.assertEqual(
            list(workday.TENANTS["sibelco"]["brazil_facet"]),
            ["locationHierarchy1"])
        self.assertEqual(
            list(workday.TENANTS["hitachi"]["brazil_facet"]),
            ["locationCountry"])
        self.assertNotIn("compassion", workday.TENANTS)
        self.assertEqual(sum(bool(site.get("strict_brazil_location"))
                             for cfg in workday.TENANTS.values() for site in cfg["sites"]), 17)
        self.assertNotIn("nttlimited", workday.TENANTS)
        self.assertNotIn("ntt-data", workday.TENANTS)
        for name in ("qiagen", "resmed", "tate-and-lyle", "dow",
                     "elementis", "arxada", "csg", "volaris-group",
                     "wri-brasil", "elekta", "expedia-group"):
            self.assertTrue(workday.TENANTS[name]["allow_empty"], name)
        self.assertFalse(workday.TENANTS["verisure"]["allow_empty"])
        self.assertEqual(
            workday.TENANTS["verisure"]["location_facet_prefixes"],
            ["BR -", "SP -", "DF -"])
        # Oracle: seed externa com os 10 originais + 12 novos nomeados
        # validados da enumeração de 2026-12-12; globais só com
        # brazil_only, hosts não identificados fora da coleta.
        self.assertEqual(len(oracle_careers.SITES), 22)
        self.assertEqual(len(oracle_careers.FALLBACK_SITES), 10)
        self.assertEqual(len(oracle_careers.TARGETS), 22)
        self.assertIn("magalu", oracle_careers.SITES)
        self.assertIn("bancobmg", oracle_careers.SITES)
        self.assertTrue(oracle_careers.SITES["elerarenovaveis"]["allow_empty"])
        self.assertTrue(oracle_careers.SITES["arcorbrasil"]["allow_empty"])
        self.assertTrue(oracle_careers.SITES["bancooriginal"]["allow_empty"])
        # Segundo site Braskem (CX_1001) agrupado na mesma fonte:
        # sobreposição medida em 2026-12-12, 54 Ids comuns e 3
        # exclusivos BR, deduplicados por Id na coleta.
        self.assertEqual(len(oracle_careers.SITES["braskem"]["sites"]), 2)
        self.assertTrue(oracle_careers.SITES["autozone"]["brazil_only"])
        self.assertTrue(oracle_careers.SITES["sherwinwilliams"]["brazil_only"])
        self.assertTrue(oracle_careers.SITES["ihg"]["brazil_only"])
        self.assertTrue(oracle_careers.SITES["ihg"]["allow_empty"])
        self.assertFalse(oracle_careers.SITES["magalu"].get("brazil_only"))
        for pending in ("vem-pra-globo", "manserv"):
            self.assertNotIn(pending, oracle_careers.SITES)
        self.assertIs(
            oracle_careers.fetch_picpay, oracle_careers.FETCHERS["picpay"]
        )
        # Eightfold: seed externa com a Vale original + 22 novos
        # coletáveis validados da enumeração de 2026-12-12 (585 vagas
        # BR), cada tenant com a API que responde (5 apply, 18 pcsx);
        # tenants de 1-2 vagas BR são allow_empty; mercadolibre e citi
        # ficam fora por já serem coletados (citi pelo Workday, com as
        # mesmas 8 vagas BR — coletar os dois lados duplicaria).
        self.assertEqual(len(eightfold.TENANTS), 23)
        self.assertEqual(len(eightfold.FALLBACK_TENANTS), 1)
        self.assertEqual(len(eightfold.TARGETS), 23)
        self.assertEqual(
            [name for name, _ in eightfold.TARGETS], list(eightfold.TENANTS)
        )
        self.assertEqual(
            sum(1 for c in eightfold.TENANTS.values() if c["api"] == "apply"), 5
        )
        self.assertEqual(
            sum(1 for c in eightfold.TENANTS.values() if c["api"] == "pcsx"), 18
        )
        self.assertEqual(eightfold.TENANTS["vale"]["api"], "apply")
        self.assertEqual(eightfold.TENANTS["coca-colafemsa"]["api"], "apply")
        self.assertEqual(eightfold.TENANTS["arcadis"]["api"], "pcsx")
        self.assertNotIn("eightfold-citi", eightfold.TENANTS)
        self.assertNotIn("citi", eightfold.TENANTS)
        self.assertNotIn("mercadolibre", eightfold.TENANTS)
        self.assertEqual(
            {name for name, c in eightfold.TENANTS.items() if c["allow_empty"]},
            {"ericsson", "morganstanley", "paypal", "amdocs",
             "britishcouncil", "infineon", "nvidia"},
        )
        self.assertIs(eightfold.fetch_vale, eightfold.FETCHERS["vale"])
        # Rippling: seed externa com 21 tenants novos validados da
        # enumeração de 2026-12-12 (77 vagas BR); tenants de 1 vaga BR
        # são allow_empty; skeelo fica fora por já ter fonte própria.
        self.assertEqual(len(rippling.TENANTS), 21)
        self.assertEqual(len(rippling.FALLBACK_TENANTS), 21)
        self.assertEqual(len(rippling.TARGETS), 21)
        self.assertEqual(
            [name for name, _ in rippling.TARGETS], list(rippling.TENANTS)
        )
        self.assertNotIn("skeelo", rippling.TENANTS)
        self.assertEqual(
            rippling.TENANTS["g-mining-services"]["tenant"],
            "g-mining-services_pt",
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

    def test_quickin_catalogs_are_parallel_and_failures_are_isolated(self):
        boards = {
            "okboard": {"company": "OK", "source": "okboard"},
            "badboard": {"company": "Bad", "source": "badboard"},
        }

        def fake_fetch_company(board, source=None, company="", allow_empty=False):
            if board == "badboard":
                raise RuntimeError("boom")
            return [{"source": source, "company": company, "native_id": "okboard:1"}]

        with patch.object(quickin, "fetch_company", side_effect=fake_fetch_company):
            rows = quickin.fetch_all_company_boards(boards)
        self.assertEqual(len(rows), 1)
        self.assertEqual([f["board"] for f in quickin.LAST_CATALOG_FAILURES], ["badboard"])
        self.assertEqual(quickin.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(quickin.LAST_CATALOG_STATS["boards_total"], 2)

    def test_mindsight_catalogs_are_parallel_and_failures_are_isolated(self):
        boards = {
            "okboard": {"company": "OK"},
            "badboard": {"company": "Bad"},
            "azify": {"company": "Azify", "paused": True},
            "fiotec": {"company": "Fiotec", "allow_empty": True},
        }

        def fake_fetch_board(slug, company, allow_empty=False):
            if slug == "badboard":
                raise RuntimeError("boom")
            if slug == "fiotec":
                # allow_empty válido retorna [] (não levanta mais).
                assert allow_empty
                return []
            if slug == "azify":
                raise AssertionError("paused board must not be fetched")
            return [{"source": slug, "company": company, "native_id": "okboard:1"}]

        with patch.object(
            sankhya_senior, "_fetch_mindsight_board", side_effect=fake_fetch_board
        ):
            rows = sankhya_senior.fetch_all_mindsight_boards(boards)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in sankhya_senior.LAST_CATALOG_FAILURES], ["badboard"]
        )
        self.assertEqual(sankhya_senior.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(sankhya_senior.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(sankhya_senior.LAST_CATALOG_STATS["boards_total"], 3)

    def test_compleo_catalogs_dedup_subboards_and_isolate_failures(self):
        boards = {
            "okboard": {"company": "OK", "source": "okboard"},
            "okboard.sub": {"company": "OK", "source": "okboard"},
            "badboard": {"company": "Bad", "source": "badboard"},
            "emptyboard": {"company": "Empty", "source": "emptyboard",
                           "allow_empty": True},
        }

        def fake_fetch_board(source, board, company):
            if board == "badboard":
                raise RuntimeError("boom")
            if board == "emptyboard":
                return []
            return [{"source": source, "company": company,
                     "native_id": "DUP1",
                     "url": f"https://jobs.compleo.app/{board}/jobdetail/DUP1"}]

        with patch.object(compleo, "fetch_board", side_effect=fake_fetch_board):
            rows = compleo.fetch_all_compleo_boards(boards)
        # Sub-board duplicando o pai não infla a contagem.
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in compleo.LAST_CATALOG_FAILURES], ["badboard"]
        )
        self.assertEqual(compleo.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(compleo.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(compleo.LAST_CATALOG_STATS["boards_total"], 4)
        self.assertEqual(compleo.LAST_CATALOG_STATS["sources_total"], 3)

    def test_compleo_legacy_pagination_parsing_and_brazil_filter(self):
        # Paginação completa sem teto silencioso: páginas até não vir URL
        # nova; tenant vazio retorna [] (allow-empty), não erro.
        pages = {
            1: '<a href="/Visualizar/1">a</a><a href="/Visualizar/2">b</a>',
            2: '<a href="/Visualizar/2">b</a><a href="/Visualizar/3">c</a>',
            3: "Esta pesquisa não retornou resultados.",
        }
        with patch.object(
            compleo, "_legacy_listing_markup",
            side_effect=lambda _tenant, page: pages[page],
        ):
            urls = compleo._legacy_all_detail_urls("grupoultra")
        self.assertEqual(
            urls,
            [f"https://grupoultra.compleo.com.br/Visualizar/{i}"
             for i in (1, 2, 3)],
        )
        with patch.object(
            compleo, "_legacy_listing_markup", return_value="sem vagas"
        ):
            self.assertEqual(compleo._legacy_all_detail_urls("vazio"), [])

        # Parsing do detalhe legado no formato do Compleo atual.
        markup = (
            '<meta property="og:title" '
            'content="Oportunidade de Analista de Dados">'
            '<meta property="og:description" content="Descrição da vaga">'
            "<h1>Analista de Dados</h1>"
            "<h3>Local: São Paulo/SP | Centro</h3>"
            "<h3>Tipo de Contratação CLT</h3>"
            "<h3>Publicada em: 10/12/2026</h3>"
        )
        row = compleo._parse_legacy_detail(
            "grupoultra", "Grupo Ultra",
            "https://grupoultra.compleo.com.br/Visualizar/42", markup,
        )
        self.assertEqual(row["source"], "grupoultra")
        self.assertEqual(row["native_id"], "42")
        self.assertEqual(row["title"], "Analista de Dados")
        self.assertEqual(row["city"], "São Paulo")
        self.assertEqual(row["state"], "SP")
        self.assertEqual(row["country"], "BR")
        self.assertEqual(row["published_date"], "2026-12-10")
        self.assertEqual(row["contract_types"], ["CLT"])

        # Filtro Brasil equivalente: localização explicitamente estrangeira
        # cai; sem localização (como país ausente no atual) é mantida.
        foreign = markup.replace("São Paulo/SP | Centro", "Lisboa, Portugal")
        self.assertIsNone(compleo._parse_legacy_detail(
            "grupoultra", "Grupo Ultra",
            "https://grupoultra.compleo.com.br/Visualizar/43", foreign,
        ))
        no_location = markup.replace(
            "<h3>Local: São Paulo/SP | Centro</h3>", ""
        )
        self.assertIsNotNone(compleo._parse_legacy_detail(
            "grupoultra", "Grupo Ultra",
            "https://grupoultra.compleo.com.br/Visualizar/44", no_location,
        ))

        # Falha de detalhe isolada e registrada: fonte marcada unhealthy
        # carregando as linhas que deram certo, como no padrão atual.
        def fake_detail_row(source, _tenant, company, url):
            if url.endswith("/2"):
                raise RuntimeError("boom")
            return {"source": source, "company": company,
                    "native_id": url.rsplit("/", 1)[-1], "url": url}

        with patch.object(
            compleo, "_legacy_all_detail_urls",
            return_value=[
                "https://grupoultra.compleo.com.br/Visualizar/1",
                "https://grupoultra.compleo.com.br/Visualizar/2",
            ],
        ), patch.object(
            compleo, "_legacy_detail_row", side_effect=fake_detail_row
        ):
            with self.assertRaises(RuntimeError) as raised:
                compleo.fetch_legacy_board(
                    "grupoultra", "grupoultra", "Grupo Ultra"
                )
        self.assertEqual(
            [row["native_id"] for row in raised.exception.rows], ["1"]
        )

    def test_workday_catalogs_are_parallel_and_failures_are_isolated(self):
        def fake_fetch_tenant(name):
            if name == "badboard":
                raise RuntimeError("boom")
            if name == "emptyboard":
                return []
            return [{"source": name, "native_id": "ok:1"}]

        tenants = {"okboard": {}, "badboard": {}, "emptyboard": {}}
        with patch.object(workday, "fetch_tenant", side_effect=fake_fetch_tenant):
            rows = workday.fetch_all_tenants(tenants)
        self.assertEqual(len(rows), 1)
        self.assertEqual([f["board"] for f in workday.LAST_CATALOG_FAILURES], ["badboard"])
        self.assertEqual(workday.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(workday.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(workday.LAST_CATALOG_STATS["boards_total"], 3)

    def test_workday_allow_empty_tenant_returns_no_rows_instead_of_raising(self):
        config = {
            "company": "Empty", "allow_empty": True,
            "sites": [{
                "host": "empty.wd1.myworkdayjobs.com", "tenant": "empty",
                "site": "External", "url": "https://empty.wd1.myworkdayjobs.com/External",
                "brazil_facet": {"locationCountry": ["br-id"]},
            }],
        }
        with patch.dict(workday.TENANTS, {"emptyboard": config}), \
                patch.object(workday, "post_json", return_value={"jobPostings": [], "total": 0}):
            self.assertEqual(workday.fetch_tenant("emptyboard"), [])

    def test_toyota_matches_whole_location_labels_only(self):
        locations = [
            "Centro de Distribuição", "Sorocaba", "Porto Feliz", "Vitória",
            "Recife, Brasil", "Centro de Distribuição - Zárate, Argentina",
            "Bahía Blanca, Argentina", "Vitoria-Gasteiz", "9 Locations", "",
        ]
        postings = [
            {"title": "Analista", "locationsText": location,
             "externalPath": f"/job/Cidade/Analista_{i}", "bulletFields": [str(i)]}
            for i, location in enumerate(locations)
        ]
        with patch.object(workday, "post_json", return_value={
            "jobPostings": postings, "total": len(postings),
        }):
            rows = workday.fetch_tenant("toyota")
        self.assertEqual([row["city"] for row in rows], locations[:5])
        for row in rows:
            self.assertEqual(row["company"], "Toyota do Brasil")
            self.assertEqual(row["market"], "BR")
            self.assertTrue(row["url"].startswith(
                "https://toyota.wd503.myworkdayjobs.com/pt-BR/TLAC/job/"))

    def test_workday_non_country_facets_have_site_specific_ids(self):
        self.assertEqual(workday.TENANTS["exadel"]["brazil_facet"],
                         {"locations": ["0f778dccbb08100146fe19d99bf80000"]})
        self.assertEqual(workday.TENANTS["sibelco"]["brazil_facet"],
                         {"locationHierarchy1": ["2c2680b1bb861000a9f9141d05e70000"]})

    @staticmethod
    def _workday_page(total, start, count, location="São Paulo, Brasil"):
        return {"total": total, "jobPostings": [
            {"title": "Analista", "locationsText": location,
             "externalPath": f"/job/Analista_{i}", "bulletFields": [f"R{i}"]}
            for i in range(start, start + count)
        ]}

    def test_workday_rejects_incomplete_or_repeated_pages(self):
        page = self._workday_page
        cases = {
            "empty first": [page(37, 0, 0)],
            "short first": [page(37, 0, 19)],
            "empty next": [page(491, 0, 20), page(0, 20, 0)],
            "short last": [page(23, 0, 20), page(0, 20, 2)],
            "overlap": [page(21, 0, 20), page(0, 19, 1)],
            "repeat": [page(40, 0, 20), page(0, 0, 20)],
            "over cap": [page(5001, 0, 20)],
            "changed total": [page(21, 0, 20), page(22, 20, 1)],
            "invalid zero": [page(0, 0, 1)],
        }
        for case, pages in cases.items():
            with self.subTest(case=case), patch.object(workday, "WORKDAY_PAGE_DELAY", 0), \
                    patch.object(workday, "post_json", side_effect=pages):
                with self.assertRaises(RuntimeError):
                    workday.fetch_tenant("elementis")

    def test_workday_invalid_payload_cannot_clear_allow_empty(self):
        posting = self._workday_page(1, 0, 1)["jobPostings"][0]
        for payload in (None, [], {}, {"total": 0}, {"jobPostings": []},
                        {"total": 0, "jobPostings": {}}, {"total": 1, "jobPostings": [None]},
                        {"total": 1, "jobPostings": [{}]},
                        {"total": 1, "jobPostings": [dict(posting, bulletFields=[{"id": 1}])]},
                        {"total": 1, "jobPostings": [dict(posting, locationsText=["London"])]},
                        *(self._workday_page(t, 0, 0) for t in (False, -1, 0.5, "bad"))):
            with self.subTest(payload=payload), patch.object(workday, "post_json", return_value=payload):
                with self.assertRaises(RuntimeError):
                    workday.fetch_tenant("elementis")

    def test_workday_counts_before_filter_and_keeps_initial_total(self):
        pages = [self._workday_page(41, 0, 20, "London"),
                 self._workday_page(0, 20, 20, "London"),
                 self._workday_page(0, 40, 1)]
        pages[-1]["jobPostings"][0].update(bulletFields=[], jobReqId="last")
        with patch.object(workday, "WORKDAY_PAGE_DELAY", 0), \
                patch.object(workday, "post_json", side_effect=pages) as post:
            rows = workday.fetch_tenant("elementis")
        self.assertEqual([call.args[1]["offset"] for call in post.call_args_list], [0, 20, 40])
        self.assertEqual([row["native_id"] for row in rows], ["last"])

    def test_workday_deduplicates_across_sites_without_reporting_truncation(self):
        with patch.object(workday, "post_json", return_value=self._workday_page(1, 0, 1)):
            self.assertEqual(len(workday.fetch_tenant("brookfield")), 1)

    def test_workday_accepts_complete_scan_at_cap_before_location_filter(self):
        pages = (self._workday_page(5000 if not start else 0, start, 20, "London")
                 for start in range(0, 5000, 20))
        with patch.object(workday, "WORKDAY_PAGE_DELAY", 0), \
                patch.object(workday, "post_json", side_effect=pages) as post:
            self.assertEqual(workday.fetch_tenant("elementis"), [])
        self.assertEqual(post.call_count, 250)

    def test_verisure_nested_locations(self):
        payload = {"facets": [{"facetParameter": "locationMainGroup", "values": [
            {"facetParameter": "locations", "values": [
                {"descriptor": "BR - São Paulo", "id": "br"},
                {"descriptor": "BR - Liège (Luik)", "id": "be"},
            ]}
        ]}]}
        self.assertEqual(workday._resolve_location_facet(workday.TENANTS["verisure"], payload),
                         {"locations": ["br"]})

    def test_verisure_resolves_br_location_facet_excluding_belgium(self):
        # Sem faceta de país: a primeira resposta CXS resolve os ids da
        # faceta locations com prefixos BR/SP/DF, excluindo Liège/Huy
        # (Bélgica, também "BR -"); a paginação recomeça filtrada e vaga
        # multilocalidade atribuída a localidade BR é coletada.
        calls = []

        def fake_post_json(url, payload, **kwargs):
            calls.append(payload)
            if not payload["appliedFacets"]:
                return {
                    "total": 3247,
                    "jobPostings": [{
                        "title": "Global", "locationsText": "BR - Liège",
                        "externalPath": "/job/BR---Liege/Global_1",
                        "bulletFields": ["global-1"],
                    }],
                    "facets": [{
                        "facetParameter": "locations",
                        "values": [
                            {"descriptor": "SP - Sao Paulo", "id": "sp-id"},
                            {"descriptor": "BR - Caxias do Sul", "id": "br-id"},
                            {"descriptor": "DF - Brasilia", "id": "df-id"},
                            {"descriptor": "BR - Liège", "id": "liege-id"},
                            {"descriptor": "BR - Huy", "id": "huy-id"},
                            {"descriptor": "ES - Madrid", "id": "es-id"},
                        ],
                    }],
                }
            return {
                "total": 2,
                "jobPostings": [
                    {"title": "Vendedor", "locationsText": "SP - Sao Paulo",
                     "externalPath": "/job/SP---Sao-Paulo/Vendedor_1",
                     "bulletFields": ["br-1"]},
                    {"title": "Consultor", "locationsText": "2 Locations",
                     "externalPath": "/job/2-Locations/Consultor_2",
                     "bulletFields": ["br-2"]},
                ],
            }

        with patch.object(workday, "post_json", side_effect=fake_post_json):
            rows = workday.fetch_tenant("verisure")
        self.assertEqual([row["native_id"] for row in rows], ["br-1", "br-2"])
        self.assertEqual(
            calls[1]["appliedFacets"],
            {"locations": ["sp-id", "br-id", "df-id"]})
        self.assertTrue(rows[0]["url"].startswith(
            "https://wd502.myworkdaysite.com/recruiting/verisure/eQuest/job/"))

    def test_verisure_without_br_location_facet_fails_loudly(self):
        with patch.object(workday, "post_json", return_value={
                "total": 10, "jobPostings": [], "facets": []}):
            with self.assertRaises(RuntimeError):
                workday.fetch_tenant("verisure")

    def test_workday_detail_url_keeps_site_segment(self):
        # Seed url sem barra final e sem locale (caso Accenture): o
        # urljoin cru trocava o segmento do site e gerava host/job/...
        # (404). A URL da vaga tem que manter /AccentureCareers/.
        external = "/job/Pernambuco---Recife/Consultores-SAP_R00335657"
        cases = [
            (
                {"url": "https://accenture.wd103.myworkdayjobs.com/AccentureCareers"},
                "https://accenture.wd103.myworkdayjobs.com"
                "/AccentureCareers/job/Pernambuco---Recife/Consultores-SAP_R00335657",
            ),
            # Tenant comum com locale e sem barra final: locale e site
            # sobrevivem os dois.
            (
                {"url": "https://santander.wd3.myworkdayjobs.com/pt-BR/SantanderCareers"},
                "https://santander.wd3.myworkdayjobs.com"
                "/pt-BR/SantanderCareers/job/Pernambuco---Recife/Consultores-SAP_R00335657",
            ),
            # Url já com barra final (Avanade) não muda.
            (
                {"url": "https://accenture.wd103.myworkdayjobs.com/pt-BR/AvanadeCareers/"},
                "https://accenture.wd103.myworkdayjobs.com"
                "/pt-BR/AvanadeCareers/job/Pernambuco---Recife/Consultores-SAP_R00335657",
            ),
            # detail_base continua mandando quando presente (Edenred).
            (
                {
                    "url": "https://wd3.myworkdaysite.com/recruiting/edenpeople/Edenred_Careers/1/refreshFacet/x",
                    "detail_base": "https://wd3.myworkdaysite.com/recruiting/edenpeople/Edenred_Careers/1/",
                },
                "https://wd3.myworkdaysite.com/recruiting/edenpeople/Edenred_Careers/1"
                "/job/Pernambuco---Recife/Consultores-SAP_R00335657",
            ),
        ]
        for site_config, expected in cases:
            with self.subTest(url=site_config["url"]):
                self.assertEqual(workday._detail_url(site_config, external), expected)

    def test_workday_fetch_tenant_publishes_url_with_site_segment(self):
        config = {
            "company": "Accenture",
            "sites": [{
                "host": "accenture.wd103.myworkdayjobs.com", "tenant": "accenture",
                "site": "AccentureCareers",
                "url": "https://accenture.wd103.myworkdayjobs.com/AccentureCareers",
                "brazil_facet": {"locationCountry": ["br-id"]},
            }],
        }
        payload = {
            "total": 1,
            "jobPostings": [{
                "title": "Gerente e Consultor (a) - FSCM",
                "locationsText": "Recife, Brasil",
                "externalPath": "/job/Pernambuco---Recife/Consultores-SAP_R00335657",
                "bulletFields": ["R00335657"],
            }],
        }
        with patch.dict(workday.TENANTS, {"workday-accenture-test": config}), \
                patch.object(workday, "post_json", return_value=payload):
            rows = workday.fetch_tenant("workday-accenture-test")
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["url"],
            "https://accenture.wd103.myworkdayjobs.com/AccentureCareers"
            "/job/Pernambuco---Recife/Consultores-SAP_R00335657",
        )

    def test_oracle_catalogs_are_parallel_and_failures_are_isolated(self):
        def fake_fetch(name):
            if name == "badboard":
                raise RuntimeError("boom")
            if name == "emptyboard":
                return []
            return [{"source": name, "native_id": "ok:1"}]

        sites = {"okboard": {}, "badboard": {}, "emptyboard": {}}
        with patch.object(oracle_careers, "_fetch", side_effect=fake_fetch):
            rows = oracle_careers.fetch_all_sites(sites)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [f["board"] for f in oracle_careers.LAST_CATALOG_FAILURES], ["badboard"]
        )
        self.assertEqual(oracle_careers.LAST_CATALOG_STATS["boards_failed"], 1)
        self.assertEqual(oracle_careers.LAST_CATALOG_STATS["boards_empty"], 1)
        self.assertEqual(oracle_careers.LAST_CATALOG_STATS["boards_total"], 3)

    def test_oracle_brazil_only_filters_global_board(self):
        config = {
            "company": "Global", "brazil_only": True, "allow_empty": True,
            "sites": [{
                "host": "https://example.fa.oraclecloud.com",
                "site_number": "CX_1", "site_slug": "CX_1", "locale": "pt-BR",
            }],
        }
        items = [
            {"Id": "1", "Title": "Vaga BR", "PrimaryLocationCountry": "BR",
             "PrimaryLocation": "Sao Paulo, SP, Brasil"},
            {"Id": "2", "Title": "US Job", "PrimaryLocationCountry": "US",
             "PrimaryLocation": "Austin, TX, United States"},
        ]
        with patch.dict(oracle_careers.SITES, {"globalboard": config}), \
                patch.object(
                    oracle_careers, "_fetch_site_items", return_value=items
                ):
            rows = oracle_careers._fetch("globalboard")
        self.assertEqual([row["native_id"] for row in rows], ["1"])
        self.assertEqual(rows[0]["country"], "BR")

    def test_registry_keeps_every_source_name_once_and_uses_platform_fetchers(self):
        names = [name for name, _ in REGISTRY]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(REGISTRY), 949)
        registry = dict(REGISTRY)
        expectations = (
            (WORKDAY_SOURCES, workday.FETCHERS),
            (ABLER_SOURCES, abler.BOARD_FETCHERS),
            (LEVER_SOURCES, ats_boards.LEVER_BOARD_FETCHERS),
            (["providerit", "beq", "emphasys"], compleo.BOARD_FETCHERS),
            (["pontotel", "grupolev", "true"], sankhya_senior.MINDSIGHT_FETCHERS),
            (["vale", "coca-colafemsa", "arcadis"], eightfold.FETCHERS),
            (["g-mining-services", "onerpm", "quartile"],
             rippling.FETCHERS),
            (["brcondos", "inevent", "cheesecakelabs"],
             trakstar.FETCHERS),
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
        # Mindsight deriva da seed (um só lugar de cadastro): esig + boards
        # ativos da seed + finayatech/yellowipe/tivit, sem o azify pausado.
        self.assertEqual(
            [name for name, _ in requested_portals_29082026.TARGETS],
            ["esig"]
            + [name for name, _ in sankhya_senior.MINDSIGHT_ACTIVE_TARGETS]
            + ["finayatech", "yellowipe", "tivit"],
        )
        self.assertEqual(len(requested_portals_29082026.TARGETS), 172)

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


    def test_workday_strict_location_tokens_and_country_codes(self):
        cases = {
            "factset": (["São Paulo", "Recife, BRA", "Miami / Brazil"],
                        ["Slovakia, Bratislava", "Braga", "São Paulo, Portugal"]),
            "mars": (["BRA-Guararema", "Guararema - SP", "BR - Recife"],
                     ["BRATISLAVA", "Algebra", "Bahía Blanca, Argentina"]),
            "arxada": (["BR - Salto", "Salto, Brasil", "Salto, SP"],
                       ["Salto, Uruguay", "UY - Salto", "Salto Grande",
                        "Bra, Italy", "Brazil, IN, United States", "BR - Salto, Uruguay"]),
            "mosaic": (["Paranaguá, PR", "Paranagua"], ["Puerto Paranagua"]),
        }
        for name, (accepted, rejected) in cases.items():
            config = dict(workday.TENANTS[name], strict_brazil_location=True)
            for location in accepted + rejected + ["San Salvador, El Salvador", "2 Locations"]:
                with self.subTest(name=name, location=location):
                    self.assertEqual(workday._matches_brazil(config, location),
                                     location in accepted)

    def test_workday_strict_location_is_opt_in(self):
        legacy = {"location_tokens": ["Palmital"]}
        self.assertTrue(workday._matches_brazil(legacy, "Unidade Palmital"))
        self.assertTrue(workday._matches_brazil(legacy, "Recife"))
        self.assertTrue(workday._matches_brazil({"brazil_facet": {"country": ["br"]}},
                                                "2 Locations"))

    def test_verisure_checks_filtered_rows(self):
        config = dict(workday.TENANTS["verisure"], _location_facet_applied=True)
        for location in ("BR - Liège", "BR - Huy", "ES - Madrid", "London, UK",
                         "San Salvador, El Salvador", "BR - Brussels, Belgium",
                         "BR - Brussels (Belgium)", "BR - Salto - Uruguay"):
            with self.subTest(location=location):
                self.assertFalse(workday._matches_brazil(config, location))
        for location in ("2 Locations", "12 Localizações", "SP - São Paulo",
                         "DF - Brasilia", "BR - Caxias do Sul", "BR - Joinville - SC"):
            with self.subTest(location=location):
                self.assertTrue(workday._matches_brazil(config, location))


class AllowEmptyBoardsTests(unittest.TestCase):
    """Vazios legítimos confirmados em 2026-12-12 (sem rede)."""

    def test_mindsight_allow_empty_board_returns_no_rows(self):
        markup = (
            '<script id="__NEXT_DATA__" type="application/json">'
            '{"props":{"pageProps":{"publicJobPostings":[]}}}'
            "</script>"
        )
        with patch.object(sankhya_senior, "get_text", return_value=markup):
            self.assertEqual(
                sankhya_senior._fetch_mindsight_board(
                    "overlabs", "Overlabs", allow_empty=True
                ),
                [],
            )
            with self.assertRaisesRegex(RuntimeError, "no active vacancy"):
                sankhya_senior._fetch_mindsight_board("overlabs", "Overlabs")

    def test_mindsight_missing_payload_is_not_empty(self):
        markup = (
            '<script id="__NEXT_DATA__" type="application/json">'
            '{"props":{"pageProps":{}}}'
            "</script>"
        )
        with patch.object(sankhya_senior, "get_text", return_value=markup):
            with self.assertRaisesRegex(RuntimeError, "no active vacancy"):
                sankhya_senior._fetch_mindsight_board(
                    "overlabs", "Overlabs", allow_empty=True
                )

    def test_convagas_entera_empty_payload_returns_no_rows(self):
        # Nuxt reference-array: root -> {company_name, job_positions: []}
        markup = (
            '<script id="__NUXT_DATA__" type="application/json">'
            '[{"company_name":1,"job_positions":2},"ENTERA",[]]'
            "</script>"
        )
        with patch.object(convagas, "get_text", return_value=markup):
            self.assertEqual(
                convagas._collect_board(
                    "entera", "https://carreirasentera.convagas.com.br/"
                ),
                [],
            )

    def test_convagas_broken_payload_is_not_empty(self):
        with patch.object(
            convagas, "get_text", return_value="<html>sem payload</html>"
        ):
            with self.assertRaisesRegex(RuntimeError, "no public vacancy"):
                convagas._collect_board(
                    "entera", "https://carreirasentera.convagas.com.br/"
                )

    def test_convagas_empty_payload_with_vacancy_evidence_fails(self):
        empty = '<script id="__NUXT_DATA__">[{"job_positions":1},[]]</script>'
        for suffix in ('<a href="/vaga/abcdefgh">vaga</a>',
                       '<script type="application/ld+json">{"@type":"JobPosting","title":"Vaga"}</script>'):
            with self.subTest(suffix=suffix), patch.object(convagas, "get_text", return_value=empty + suffix):
                with self.assertRaises(RuntimeError):
                    convagas._collect_board("entera", "https://carreirasentera.convagas.com.br/")
        mixed = '<script id="__NUXT_DATA__">[{"a":1,"b":2},{"job_positions":3},{"job_positions":4},[],[5],{}]</script>'
        with patch.object(convagas, "get_text", return_value=mixed):
            with self.assertRaises(RuntimeError):
                convagas._collect_board("entera", "https://carreirasentera.convagas.com.br/")



class BoardSloganNameTests(unittest.TestCase):
    def test_totvs_seed_has_no_slogan_only_company_for_fixed_boards(self):
        import json as _json
        seed = _json.loads(
            (DASHBOARD / "data" / "totvs_boards_seed.json").read_text(encoding="utf-8")
        )
        by_board = {b["board"]: b["company"] for b in seed["boards"]}
        expected = {
            "carreiracobrabrasil": "Grupo Cobra Brasil",
            "carreirasgr": "Grupo Riwa",
            "grupoclassicvagas": "Grupo Classic",
            "hiperidealvagas": "Hiperideal",
            "isqbrasilcarreiras": "ISQ Brasil",
            "nsk3vagas": "NSK3",
            "pollovagas": "POLLO",
            "portaldecarreirasgrupovenus": "Grupo Vênus",
            "redeverbitacarreiras": "Rede Verbita Educação",
            "vixbrasilvagas": "ViX Paula Hermanny",
            "vagasgge": "Colégio GGE",
            "vagasgrupopmz": "Grupo PMZ",
        }
        for board, company in expected.items():
            with self.subTest(board=board):
                self.assertEqual(by_board[board], company)

    def test_clean_board_company_only_cuts_closed_slogan(self):
        from sources._common import clean_board_company
        self.assertEqual(
            clean_board_company(
                "Atacadão Dia a Dia - Faça parte do nosso time",
                "Atacadão Dia a Dia"),
            "Atacadão Dia a Dia")
        self.assertEqual(
            clean_board_company("Grupo X: Unidade Y", "Grupo X"),
            "Grupo X: Unidade Y")
        self.assertEqual(
            clean_board_company("Outra Empresa - Faça parte do nosso time",
                                "Atacadão Dia a Dia"),
            "Outra Empresa - Faça parte do nosso time")
        self.assertEqual(clean_board_company("", "Grupo PMZ"), "Grupo PMZ")

    def test_quickin_efficace_boards_use_real_recruiter_name(self):
        import json as _json
        seed = _json.loads(
            (DASHBOARD / "data" / "quickin_boards_seed.json").read_text(encoding="utf-8")
        )
        by_board = {b["board"]: b["company"] for b in seed["boards"]}
        self.assertEqual(by_board["vagasconsultoria"],
                         "Efficace Pessoas & Negócios")
        self.assertEqual(by_board["efficacepessoasenegocios"],
                         "Efficace Pessoas & Negócios")
        self.assertEqual(quickin.company_label("vagasconsultoria"),
                         "Efficace Pessoas & Negócios")

if __name__ == "__main__":
    unittest.main()
