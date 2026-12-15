# -*- coding: utf-8 -*-
"""Testes sem rede do coletor genérico Pandapé (fatia 1)."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sources import pandape  # noqa: E402


def card(detail_id, title, location, model="Presencial", contract="Efetivo – CLT",
         date="26 nov"):
    return (
        f'<a class="card card-vacancy" href="/Detail/{detail_id}">'
        f'<h3 title="{title}">{title}</h3>'
        f'<div><i class="icon-location-pin-1"></i></div> {location}'
        f'<div><i class="icon-buildings"></i></div> {model}'
        f'<div><i class="icon-sheet"></i></div> {contract}'
        f'<span class="vacancy-date">{date}</span></a>')


def page(total, cards):
    return f"<html><script>{{\"subTotal\": {total}}}</script>" + "".join(cards)


BOARD = {"slug": "empresa", "company": "Empresa X", "jobs_at_discovery": 3,
         "allow_empty": False, "alias_of": "", "legacy_source": ""}


class PandapeParseTest(unittest.TestCase):
    def test_parse_card_and_brazil_location(self):
        rows, total, stats = pandape.parse_page(
            page(1, [card(10, "Analista", "São Paulo - SP")]), BOARD)
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["source"], "pandape")
        self.assertEqual(rows[0]["native_id"], "empresa:10")
        self.assertEqual((rows[0]["city"], rows[0]["state"]), ("São Paulo", "SP"))
        self.assertEqual(stats["brazil"], 1)

    def test_location_three_cases(self):
        rows, _total, stats = pandape.parse_page(page(3, [
            card(1, "A", "Recife - PE"),
            card(2, "B", ""),
            card(3, "C", "Buenos Aires - Argentina"),
        ]), BOARD)
        self.assertEqual([r["native_id"] for r in rows], ["empresa:1", "empresa:2"])
        self.assertEqual(stats, {"brazil": 1, "unknown": 1, "foreign_discarded": 1})

    def test_legacy_board_preserves_source_and_native_id(self):
        board = dict(BOARD, slug="minsaitbrasil", legacy_source="minsait")
        rows, _t, _s = pandape.parse_page(
            page(1, [card(3680944, "Técnico", "São Mateus - ES")]), board)
        self.assertEqual(rows[0]["source"], "minsait")
        self.assertEqual(rows[0]["native_id"], "3680944")


class PandapeSeedTest(unittest.TestCase):
    def test_seed_counts_and_slice(self):
        self.assertEqual(len(pandape.BOARDS), 3687)
        self.assertEqual(len(pandape.active_boards(50)), 2903)
        self.assertEqual(len(pandape.pending_boards(50)), 697)
        for slug in pandape.REFUSED_SLUGS:
            self.assertNotIn(slug, pandape.BOARDS)
        aliases = [b for b in pandape.BOARDS.values() if b["alias_of"]]
        self.assertEqual(len(aliases), 87)
        for slug, source in pandape.LEGACY_SOURCES.items():
            self.assertEqual(pandape.BOARDS[slug]["legacy_source"], source)
            self.assertIn(slug, pandape.active_boards(50))  # legado ignora teto

    def test_alias_and_demo_refused(self):
        alias = next(s for s, b in pandape.BOARDS.items() if b["alias_of"])
        with self.assertRaises(ValueError):
            pandape.fetch_board(alias)


class PandapeFetchBoardTest(unittest.TestCase):
    def setUp(self):
        self.boards = patch.dict(pandape.BOARDS, {"empresa": BOARD}, clear=True)
        self.boards.start()
        self.addCleanup(self.boards.stop)

    def test_pagination_and_subtotal(self):
        pages = [page(21, [card(i, f"Vaga {i}", "Curitiba - PR")
                           for i in range(20)]),
                 page(21, [card(99, "Vaga 99", "Curitiba - PR")])]
        with patch.object(pandape, "get_text", side_effect=pages) as get:
            rows, _stats = pandape.fetch_board("empresa")
        self.assertEqual(len(rows), 21)
        self.assertIn("PageNumber=2", get.call_args_list[1].args[0])

    def test_truncation_fails_board(self):
        with patch.object(pandape, "get_text",
                          return_value=page(30, [card(1, "A", "Natal - RN")])):
            with self.assertRaises(RuntimeError):
                pandape.fetch_board("empresa")

    def test_board_above_slice_cap_is_pending_not_partial(self):
        with patch.object(pandape, "get_text", return_value=page(5000, [])):
            with self.assertRaises(RuntimeError):
                pandape.fetch_board("empresa", cap=50)

    def test_allow_empty_board(self):
        board = dict(BOARD, allow_empty=True, jobs_at_discovery=0)
        with patch.dict(pandape.BOARDS, {"empresa": board}):
            with patch.object(pandape, "get_text", return_value=page(0, [])):
                rows, _stats = pandape.fetch_board("empresa")
        self.assertEqual(rows, [])

    def test_failure_is_isolated_in_fetch(self):
        good = dict(BOARD, slug="boa")
        bad = dict(BOARD, slug="ruim")
        boards = {"boa": good, "ruim": bad}
        many = {f"b{i}": dict(BOARD, slug=f"b{i}") for i in range(20)}
        boards.update(many)

        def fake_get(url, **_kw):
            if "ruim." in url:
                raise RuntimeError("boom")
            return page(1, [card(1, "A", "Natal - RN")])

        with patch.dict(pandape.BOARDS, boards, clear=True):
            with patch.object(pandape, "get_text", side_effect=fake_get):
                rows = pandape.fetch()
        self.assertEqual(len(rows), 21)
        self.assertEqual(pandape.LAST_RUN_STATS["failed_boards"], 1)


if __name__ == "__main__":
    unittest.main()
