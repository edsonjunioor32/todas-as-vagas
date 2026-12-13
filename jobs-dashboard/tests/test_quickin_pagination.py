# -*- coding: utf-8 -*-
"""Regression tests for complete Quickin catalogue collection."""
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

from sources import quickin  # noqa: E402


class QuickinPaginationTests(unittest.TestCase):
    @staticmethod
    def _listing(count, board="infovagas"):
        return "\n".join(
            f'<a href="/{board}/jobs/{index:024x}">Vaga {index}</a>'
            for index in range(1, count + 1)
        )

    @staticmethod
    def _rendered(count, board="infovagas"):
        return [
            (
                f"https://jobs.quickin.io/{board}/jobs/{index:024x}",
                f"Vaga {index}",
            )
            for index in range(1, count + 1)
        ]

    @staticmethod
    def _fake_detail(url, label, source, detail_re, company_override):
        match = detail_re.search(url)
        return {"native_id": match.group(1), "title": label, "url": url}

    def test_full_first_page_requires_rendered_pagination_and_merges_all_jobs(self):
        first_page = self._listing(quickin.QUICKIN_PAGE_SIZE)
        rendered = self._rendered(27)
        with (
            patch.object(quickin, "get_text", return_value=first_page),
            patch.object(
                quickin,
                "rendered_paginated_links",
                return_value=rendered,
            ) as browser,
            patch.object(quickin, "_fetch_detail", side_effect=self._fake_detail),
        ):
            rows = quickin._fetch_board("infovagas", "infovagas")

        self.assertEqual(len(rows), 27)
        browser.assert_called_once()

    def test_partial_first_page_does_not_launch_browser(self):
        first_page = self._listing(6, board="meutudo")
        with (
            patch.object(quickin, "get_text", return_value=first_page),
            patch.object(quickin, "rendered_paginated_links") as browser,
            patch.object(quickin, "_fetch_detail", side_effect=self._fake_detail),
        ):
            rows = quickin._fetch_board("meutudo", "meutudo")

        self.assertEqual(len(rows), 6)
        browser.assert_not_called()

    def test_browser_failure_is_not_silently_accepted_as_ten_jobs(self):
        first_page = self._listing(quickin.QUICKIN_PAGE_SIZE)
        with (
            patch.object(quickin, "get_text", return_value=first_page),
            patch.object(
                quickin,
                "rendered_paginated_links",
                side_effect=RuntimeError("pagination verification failed"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "pagination verification failed"):
                quickin._fetch_board("infovagas", "infovagas")

    @staticmethod
    def _nuxt_markup(payload_json):
        return (
            '<script id="__NUXT_DATA__" type="application/json">'
            + payload_json
            + "</script>"
        )

    def test_empty_nuxt_payload_allow_empty_skips_browser(self):
        markup = self._nuxt_markup('[{"docs":1,"total":2},[],0]')
        with (
            patch.object(quickin, "get_text", return_value=markup),
            patch.object(quickin, "rendered_paginated_links") as browser,
        ):
            rows = quickin._fetch_board(
                "indiq", "indiq", allow_empty=True
            )
        self.assertEqual(rows, [])
        browser.assert_not_called()

    def test_empty_nuxt_payload_without_allow_empty_fails_fast(self):
        markup = self._nuxt_markup('[{"docs":1,"total":2},[],0]')
        with (
            patch.object(quickin, "get_text", return_value=markup),
            patch.object(quickin, "rendered_paginated_links") as browser,
        ):
            with self.assertRaisesRegex(RuntimeError, "catálogo vazio"):
                quickin._fetch_board("someboard", "someboard")
        browser.assert_not_called()

    def test_nonempty_nuxt_payload_still_renders(self):
        markup = self._nuxt_markup(
            '[{"docs":1,"total":2},[3],1,{"id":4},"0123456789abcdef"]'
        )
        with (
            patch.object(quickin, "get_text", return_value=markup),
            patch.object(
                quickin,
                "rendered_paginated_links",
                return_value=self._rendered(1, board="someboard"),
            ) as browser,
            patch.object(quickin, "_fetch_detail", side_effect=self._fake_detail),
        ):
            rows = quickin._fetch_board("someboard", "someboard")
        self.assertEqual(len(rows), 1)
        browser.assert_called_once()

    def test_confirmed_empty_catalog_rejects_ambiguous_payloads(self):
        self.assertTrue(quickin._confirmed_empty_catalog(
            self._nuxt_markup('[{"docs":1,"total":2},[],0]')
        ))
        self.assertFalse(quickin._confirmed_empty_catalog(
            self._nuxt_markup('[{"docs":1,"total":2},[],3]')
        ))
        # total literal pequeno é valor, não referência para outro índice.
        self.assertFalse(quickin._confirmed_empty_catalog(
            self._nuxt_markup(
                '[{"docs":1,"total":2},[],7,"a","b","c","d","e"]'
            )
        ))
        self.assertFalse(quickin._confirmed_empty_catalog("<html></html>"))
        self.assertTrue(quickin._confirmed_empty_catalog(
            '{"docs":[],"total":0}'
        ))
        self.assertFalse(quickin._confirmed_empty_catalog(
            '{"docs":[],"total":0,"other":{"total":5}}'
        ))

    def test_board_404_fails_fast_without_browser(self):
        error = urllib.error.HTTPError(
            "https://jobs.quickin.io/bymomagroup/jobs",
            404, "Not Found", {}, None,
        )
        with (
            patch.object(quickin, "get_text", side_effect=error),
            patch.object(quickin, "rendered_paginated_links") as browser,
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                quickin._fetch_board("bymomagroup", "bymomagroup")
            # 404 não é vazio legítimo nem para board allow_empty.
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                quickin._fetch_board(
                    "indiq", "indiq", allow_empty=True
                )
        browser.assert_not_called()

    def test_ambiguous_empty_is_never_accepted_after_rendering(self):
        for markup in (self._nuxt_markup('[{"metadata":1},{"docs":2,"total":3},[],0]'),
                       '<html>{"docs":[],"total":0}</html>', '<html></html>'):
            with self.subTest(markup=markup), patch.object(quickin, "get_text", return_value=markup), patch.object(
                quickin, "rendered_paginated_links", return_value=[]
            ):
                with self.assertRaises(RuntimeError):
                    quickin._fetch_board("indiq", "indiq", allow_empty=True)

    def test_non_authoritative_empty_still_collects_rendered_jobs(self):
        markup = self._nuxt_markup('[{"metadata":1},{"docs":2,"total":3},[],0]')
        with patch.object(quickin, "get_text", return_value=markup), patch.object(
            quickin, "rendered_paginated_links", return_value=self._rendered(1, board="indiq")
        ) as browser, patch.object(quickin, "_fetch_detail", side_effect=self._fake_detail):
            rows = quickin._fetch_board("indiq", "indiq", allow_empty=True)
        self.assertEqual(len(rows), 1)
        browser.assert_called_once()


if __name__ == "__main__":
    unittest.main()
