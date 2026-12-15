import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))

from sources import trakstar  # noqa: E402
import pipeline  # noqa: E402


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:trakstar="https://hire.trakstar.com/xmlns">
  <channel>
    <title>Sensedia Careers</title>
    <item>
      <guid>sens-13443</guid>
      <title>Analista Operações Cloud (SRE) | Pleno</title>
      <link>https://sensedia.hire.trakstar.com/jobs/sens-13443</link>
      <pubDate>Tue, 08 Sep 2026 12:00:00 GMT</pubDate>
      <description><![CDATA[Atuação com cloud e operação de sistemas.]]></description>
      <trakstar:location>Campinas, São Paulo, Brasil</trakstar:location>
      <trakstar:work_mode>Fully remote</trakstar:work_mode>
      <trakstar:employment_type>Full-time</trakstar:employment_type>
      <trakstar:department>Product Engineering</trakstar:department>
    </item>
    <item>
      <guid>sens-13607</guid>
      <title>Analista de Suporte | Junior - Vaga Exclusiva PCD</title>
      <link>https://sensedia.hire.trakstar.com/jobs/sens-13607</link>
      <pubDate>Mon, 07 Sep 2026 12:00:00 GMT</pubDate>
      <description>Atendimento ao cliente.</description>
      <location>Campinas, São Paulo, Brasil</location>
      <remote>true</remote>
      <employment_type>Full-time</employment_type>
      <category>Support</category>
    </item>
  </channel>
</rss>
"""


class TrakstarTests(unittest.TestCase):
    def test_sensedia_feed_normalizes_public_fields(self):
        with patch.object(trakstar, "get_text", return_value=RSS):
            rows = trakstar.fetch()

        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(first["source"], "sensedia")
        self.assertEqual(first["native_id"], "sens-13443")
        self.assertEqual(first["company"], "Sensedia")
        self.assertEqual(first["city"], "Campinas")
        self.assertEqual(first["state"], "São Paulo")
        self.assertEqual(first["country"], "Brasil")
        self.assertEqual(first["work_model"], "remote")
        self.assertEqual(first["published_date"], "2026-09-08T12:00:00+00:00")
        self.assertEqual(first["contract_types"], ["Full-time"])
        self.assertEqual(first["categories"], ["Product Engineering"])

        second = rows[1]
        self.assertTrue(second["pcd"])
        self.assertEqual(second["work_model"], "remote")
        self.assertEqual(second["categories"], ["Support"])

    def test_sensedia_is_registered_as_a_protected_source(self):
        selected = pipeline.selected_registry("sensedia")

        self.assertEqual([name for name, _fetch in selected], ["sensedia"])
        self.assertIn("sensedia", pipeline.NONEMPTY_SOURCES)



def _feed(tenant, items):
    body = "".join(
        f"""
    <item>
      <guid>{guid}</guid>
      <title>{title}</title>
      <link>https://{tenant}.hire.trakstar.com/jobs/{guid}</link>
      <pubDate>Mon, 01 Dec 2026 12:00:00 GMT</pubDate>
      <description>Descricao da vaga.</description>
      <trakstar:locationCity>{city}</trakstar:locationCity>
      <trakstar:locationState>{state}</trakstar:locationState>
      <trakstar:locationCountry>{country}</trakstar:locationCountry>
      <trakstar:positionType>Full-time</trakstar:positionType>
      <trakstar:team>Engineering</trakstar:team>
    </item>"""
        for guid, title, city, state, country in items
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:trakstar="https://hire.trakstar.com/xmlns">
  <channel><title>Careers</title>{body}
  </channel>
</rss>
"""


class TrakstarGenericTests(unittest.TestCase):
    def test_invalid_or_partial_feed_fails_and_pipeline_preserves_source(self):
        good = _feed("zeitview", [("1", "Dev", "Recife", "", "Brazil")])
        invalid_item = good.replace("<title>Dev</title>", "<title></title>")
        partial = good.replace("</channel>", invalid_item.split("<channel><title>Careers</title>")[1].split("</channel>")[0] + "</channel>")
        for feed in ("<error/>", "<rss/>",
                     "<rss><channel><error>upstream failure</error></channel></rss>",
                     _feed("zeitview", []), invalid_item, partial):
            with self.subTest(feed=feed), patch.object(trakstar, "get_text", return_value=feed):
                result = pipeline._collect_source(0, "zeitview", trakstar.FETCHERS["zeitview"])
                self.assertTrue(result["error"])
                self.assertEqual(result["rows"], [])
                self.assertIn("zeitview", pipeline.sources_to_preserve([result["name"]]))

    def test_generic_location_city_state_and_foreign_country(self):
        feed = _feed("zeitview", [
            ("1", "Brasil", "", "", ""),
            ("2", "Exterior", "", "", ""),
            ("3", "País explícito", "Salvador", "", "United States"),
        ])
        feed = feed.replace("<trakstar:locationCity></trakstar:locationCity>",
                            "<location>São Paulo, SP</location>", 1)
        feed = feed.replace("<trakstar:locationCity></trakstar:locationCity>",
                            "<location>Salvador, United States</location>", 1)
        with patch.object(trakstar, "get_text", return_value=feed):
            rows = trakstar.fetch_tenant("zeitview")
        self.assertEqual([(r["native_id"], r["city"], r["state"], r["country"]) for r in rows],
                         [("1", "São Paulo", "SP", "BR")])
        self.assertEqual(trakstar.LAST_LOCATION_STATS["zeitview"]["discarded_foreign_location"], 2)

    def test_unknown_city_with_state_and_explicit_foreign_country(self):
        feed = _feed("zeitview", [
            ("1", "Cidade", "", "", ""),
            ("2", "Exterior", "", "", ""),
            ("3", "País explícito", "Salvador", "", "United States"),
        ])
        feed = feed.replace("<trakstar:locationCity></trakstar:locationCity>",
                            "<location>Indaiatuba, SP</location>", 1)
        feed = feed.replace("<trakstar:locationCity></trakstar:locationCity>",
                            "<location>Salvador, SP, United States</location>", 1)
        with patch.object(trakstar, "get_text", return_value=feed):
            rows = trakstar.fetch_tenant("zeitview")
        self.assertEqual([(r["native_id"], r["city"], r["state"], r["country"]) for r in rows],
                         [("1", "Indaiatuba", "SP", "")])
        self.assertEqual(trakstar.LAST_LOCATION_STATS["zeitview"]["unrecognized_location"], 1)
        self.assertEqual(trakstar.LAST_LOCATION_STATS["zeitview"]["discarded_foreign_location"], 2)

    def test_rejects_spoofed_hosts(self):
        good = _feed("zeitview", [("1", "Dev", "Recife", "", "Brazil")])
        target = "https://zeitview.hire.trakstar.com/jobs/1"
        for url in ("https://evil.example/zeitview.hire.trakstar.com/jobs/1",
                    "https://zeitview.hire.trakstar.com.evil.example/jobs/1",
                    "https://zeitview.hire.trakstar.com@evil.example/jobs/1"):
            with self.subTest(url=url), patch.object(trakstar, "get_text", return_value=good.replace(target, url)):
                with self.assertRaises(RuntimeError):
                    trakstar.fetch_tenant("zeitview")

    def test_explicit_foreign_country_overrides_homonymous_city(self):
        feed = _feed("zeitview", [("1", "Dev", "Salvador", "", "United States")])
        with patch.object(trakstar, "get_text", return_value=feed):
            self.assertEqual(trakstar.fetch_tenant("zeitview"), [])
        self.assertEqual(trakstar.LAST_LOCATION_STATS["zeitview"]["discarded_foreign_location"], 1)

    def test_seed_has_seven_recent_tenants_and_refuses_sensedia(self):
        self.assertEqual(
            list(trakstar.TENANTS),
            ["brcondos", "inevent", "cheesecakelabs", "allianceit",
             "zeitview", "vida-shoes", "edclub"],
        )
        self.assertNotIn("sensedia", trakstar.TENANTS)
        self.assertEqual(
            [name for name, _ in trakstar.TARGETS], list(trakstar.TENANTS)
        )
        for name in ("zeitview", "vida-shoes", "edclub"):
            self.assertTrue(trakstar.TENANTS[name]["allow_empty"])
            self.assertIn(name, pipeline.ALLOW_EMPTY_SOURCES)
        # Sensedia na seed é recusada mesmo se entrar por engano.
        self.assertIsNone(trakstar._normalize_board(
            {"source": "sensedia", "tenant": "sensedia", "company": "Sensedia"}
        ))

    def test_brazil_filter_checks_city_state_and_country(self):
        feed = _feed("cheesecakelabs", [
            ("a1", "Dev Brasil cidade", "Brazil - Remote", "", ""),
            ("a2", "Dev Brasil pais", "Sao Paulo", "SP", "Brazil"),
            ("a3", "Dev estrangeiro", "New York", "NY", "United States"),
            ("a4", "Dev remoto generico", "Remote", "", ""),
        ])
        with patch.object(trakstar, "get_text", return_value=feed):
            rows = trakstar.fetch_tenant("cheesecakelabs")
        self.assertEqual([row["native_id"] for row in rows], ["a1", "a2", "a4"])
        self.assertEqual(rows[0]["country"], "BR")
        self.assertEqual(rows[0]["city"], "Brasil")
        self.assertEqual(rows[1]["country"], "BR")
        # Desconhecida mantida e contada; estrangeiro descartado e contado.
        self.assertEqual(rows[2]["country"], "")
        stats = trakstar.LAST_LOCATION_STATS["cheesecakelabs"]
        self.assertEqual(stats["unrecognized_location"], 1)
        self.assertEqual(stats["discarded_foreign_location"], 1)

    def test_allow_empty_tenant_clears_instead_of_failing(self):
        feed = _feed("zeitview", [
            ("z1", "Pilot US", "Austin", "TX", "United States"),
        ])
        with patch.object(trakstar, "get_text", return_value=feed):
            self.assertEqual(trakstar.fetch_tenant("zeitview"), [])

    def test_non_allow_empty_tenant_without_brazil_vacancy_fails(self):
        feed = _feed("brcondos", [
            ("b1", "Role US", "Austin", "TX", "United States"),
        ])
        with patch.object(trakstar, "get_text", return_value=feed):
            with self.assertRaises(RuntimeError):
                trakstar.fetch_tenant("brcondos")

    def test_fetch_all_isolates_tenant_failure(self):
        def fake_get_text(url, **_kwargs):
            if "brcondos" in url:
                raise RuntimeError("boom")
            tenant = url.split("//", 1)[1].split(".", 1)[0]
            return _feed(tenant, [
                ("x1", "Dev", "Recife", "Pernambuco", "Brasil"),
            ])

        with patch.object(trakstar, "get_text", side_effect=fake_get_text):
            rows = trakstar.fetch_all_tenants()
        self.assertEqual(len(rows), 6)
        self.assertEqual(
            [failure["source"] for failure in trakstar.LAST_CATALOG_FAILURES],
            ["brcondos"],
        )


if __name__ == "__main__":
    unittest.main()
