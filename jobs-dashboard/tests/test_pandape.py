# -*- coding: utf-8 -*-
"""Testes sem rede do coletor genérico Pandapé (fatia 1)."""
import os
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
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
    def test_date_does_not_infer_future_or_previous_year(self):
        cases = ((date(2026, 12, 15), "23 dez", ""),
                 (date(2026, 12, 15), "15 dez", "2026-12-15"),
                 (date(2026, 5, 15), "10 jun", ""),
                 (date(2027, 1, 1), "31 dez", ""),
                 (date(2027, 1, 1), "1 jan", "2027-01-01"),
                 (date(2026, 12, 15), "31 fev", ""))
        for today, value, expected in cases:
            with self.subTest(today=today, value=value), \
                    patch.object(pandape, "local_today", return_value=today):
                self.assertEqual(pandape._parse_date(value), expected)

    def test_observed_subtotal_element(self):
        _, total, _ = pandape.parse_page('<span id="subTotal">133</span>', BOARD)
        self.assertEqual(total, 133)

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
    def test_invalid_seed_fails(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "seed.json"
            with patch.object(pandape, "SEED_PATH", seed):
                for content in (None, "{", json.dumps({"boards": []})):
                    if content is not None:
                        seed.write_text(content, encoding="utf-8")
                    with self.subTest(content=content), self.assertRaises(RuntimeError):
                        pandape._load_boards()

    def test_seed_failure_is_reported_by_source(self):
        with patch.object(pandape, "_SEED_ERROR", RuntimeError("seed quebrada")):
            with self.assertRaisesRegex(RuntimeError, "seed quebrada"):
                pandape.fetch()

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

    def test_later_page_missing_or_changed_total_fails_board(self):
        first = page(21, [card(i, "A", "Natal - RN") for i in range(20)])
        last_card = card(99, "A", "Natal - RN")
        for later, message in ((page(40, [last_card]), "total mudou"),
                               (page(20, [last_card]), "total mudou"),
                               ("<html>" + last_card, "total não reconhecido")):
            with self.subTest(message=message, later=later), \
                    patch.object(pandape, "get_text", side_effect=[first, later]), \
                    self.assertRaisesRegex(RuntimeError, message):
                pandape.fetch_board("empresa")

    def test_truncation_fails_board(self):
        with patch.object(pandape, "get_text",
                          return_value=page(30, [card(1, "A", "Natal - RN")])):
            with self.assertRaises(RuntimeError):
                pandape.fetch_board("empresa")

    def test_duplicate_foreign_cards_do_not_hide_truncation(self):
        cards = [card(1, "A", "Natal - RN")] + [
            card(i, "B", "Buenos Aires - Argentina") for i in range(2, 12)]
        with patch.object(pandape, "get_text", return_value=page(21, cards)):
            with self.assertRaisesRegex(RuntimeError, "truncamento"):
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
                with self.assertRaisesRegex(pandape.PartialCollectionError, "incompletos") as caught:
                    pandape.fetch()
        self.assertEqual(len(caught.exception.rows), 21)
        self.assertEqual(pandape.LAST_RUN_STATS["failed_boards"], 1)

    def test_legacy_wrappers_are_independent_and_excluded_from_aggregate(self):
        boards = {slug: dict(BOARD, slug=slug, legacy_source=source)
                  for slug, source in pandape.LEGACY_SOURCES.items()}
        boards["empresa"] = BOARD
        wrappers = (pandape.fetch_minsait, pandape.fetch_positivosmais,
                    pandape.fetch_elis, pandape.fetch_metalfrio)
        def fake_get(url, **_kwargs):
            return page(1, [card(1, "A", "Natal - RN")])
        with patch.dict(pandape.BOARDS, boards, clear=True), \
                patch.object(pandape, "get_text", side_effect=fake_get):
            self.assertEqual([row["source"] for row in pandape.fetch()], ["pandape"])
            self.assertEqual([fetch()[0]["source"] for fetch in wrappers],
                             list(pandape.LEGACY_SOURCES.values()))
        with patch.dict(pandape.BOARDS, boards, clear=True), \
                patch.object(pandape, "get_text", side_effect=RuntimeError("falhou")):
            for fetch in wrappers:
                with self.subTest(fetch=fetch.__name__), self.assertRaisesRegex(RuntimeError, "falhou"):
                    fetch()
        with patch.object(pandape, "_SEED_ERROR", RuntimeError("seed quebrada")), \
                patch.dict(pandape.BOARDS, {}, clear=True), \
                patch.object(pandape, "get_text", side_effect=fake_get):
            self.assertEqual([fetch()[0]["source"] for fetch in wrappers],
                             list(pandape.LEGACY_SOURCES.values()))

    def test_budget_exhaustion_fails_aggregate(self):
        boards = {f"b{i}": dict(BOARD, slug=f"b{i}") for i in range(2)}
        with patch.dict(pandape.BOARDS, boards, clear=True), \
                patch.dict(os.environ, {"PANDAPE_MAX_PAGES": "1"}), \
                patch.object(pandape, "get_text", return_value=page(1, [card(1, "A", "Natal - RN")])):
            with self.assertRaisesRegex(RuntimeError, "incompletos"):
                pandape.fetch()


if __name__ == "__main__":
    unittest.main()
