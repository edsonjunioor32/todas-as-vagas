import json
import sys
import urllib.error
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))

import glassdoor
import glassdoor_catalog
import storage


def manifest(*, approved=True):
    return {
        "schema_version": 1,
        "profiles": {
            "empresa-teste": {
                "id": "empresa-teste",
                "company_names": ["Empresa Teste"],
                "company_keys": ["empresa teste"],
                "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE1.htm",
            }
        },
    }


class GlassdoorTests(unittest.TestCase):
    def test_parse_public_structured_metrics_without_visible_text_scraping(self):
        body = """
        <html><head>
          <script type="application/ld+json">
            {"@type":"Organization","aggregateRating":{"ratingValue":"4.3","reviewCount":"1.234"}}
          </script>
        </head><body>999,9 avaliações falsas</body></html>
        """
        self.assertEqual(
            glassdoor.parse_public_profile(body),
            {"rating": 4.3, "review_count": 1234},
        )

    def test_parse_profile_overall_rating_from_reference_shape_without_review_text(self):
        body = """
        <script type="application/ld+json">
          {
            "employer": {
              "ratings": {"overallRating": "4.0"},
              "reviews": [{"summary": "texto que não deve ser capturado"}]
            }
          }
        </script>
        """
        self.assertEqual(
            glassdoor.parse_public_profile(body),
            {"rating": 4.0, "review_count": None},
        )

    def test_parse_browserless_profile_reads_only_aggregate_metrics(self):
        body = """
        <h1>Avaliações da empresa Cresol</h1>
        <div>4,7 ★</div>
        <div>94% recomendariam a amigos</div>
        <div>(Total de 1.087 avaliações)</div>
        <h2>Classificação por categoria</h2>
        <div>texto de avaliação que não deve ser capturado</div>
        """
        self.assertEqual(
            glassdoor.parse_browserless_profile(body),
            {"rating": 4.7, "review_count": 1087},
        )

    def test_fetch_profile_falls_back_to_browserless_for_curated_profile(self):
        requests = []

        class Response:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return self.body

        rendered = """
        <h1>Avaliações da empresa Cresol</h1>
        <div>4,7 ★</div>
        <div>(Total de 1.087 avaliações)</div>
        <h2>Classificação por categoria</h2>
        """.encode("utf-8")

        def opener(request, timeout):
            requests.append((request.full_url, request.data, timeout))
            if "18081/companies/ratings" in request.full_url:
                raise urllib.error.HTTPError(request.full_url, 503, "temporário", {}, None)
            if request.full_url.endswith("/robots.txt"):
                return Response(b"User-agent: *\nAllow: /\n")
            if "3000/chromium/content" in request.full_url:
                return Response(rendered)
            # Leitura direta do perfil canônico falha; Browserless é o próximo fallback.
            raise urllib.error.HTTPError(request.full_url, 403, "bloqueado", {}, None)

        profile = {
            "company_names": ["Cresol"],
            "scraper_company": "Cresol",
            "browserless_fallback": True,
            "url": "https://www.glassdoor.com.br/Avaliações/Cresol-Avaliações-E665894.htm",
        }
        with patch.dict(
            "os.environ",
            {
                "OMKAR_GLASSDOOR_ENABLED": "true",
                "OMKAR_GLASSDOOR_ENDPOINT": "http://127.0.0.1:18081",
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.fetch_profile(
                profile,
                timeout=7,
                retries=1,
                opener=opener,
            )
        self.assertEqual(result, {"rating": 4.7, "review_count": 1087, "source": "browserless"})
        # Omkar, robots, leitura direta, robots, Browserless.
        self.assertEqual(len(requests), 5)
        self.assertIn("token=test-token", requests[4][0])
        self.assertEqual(json.loads(requests[4][1].decode("utf-8"))["url"], profile["url"])

    def test_browserless_fallback_requires_explicit_profile_opt_in(self):
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            if "18081/companies/ratings" in request.full_url:
                raise urllib.error.HTTPError(request.full_url, 503, "temporário", {}, None)
            raise AssertionError("Browserless não deveria ser chamado")

        profile = manifest()["profiles"]["empresa-teste"]
        with patch.dict(
            "os.environ",
            {
                "OMKAR_GLASSDOOR_ENABLED": "true",
                "OMKAR_GLASSDOOR_ENDPOINT": "http://127.0.0.1:18081",
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            # Sem opt-in, Browserless não é chamado; a leitura direta do
            # perfil canônico é tentada e também falha neste opener.
            with self.assertRaises(glassdoor.GlassdoorFetchError):
                glassdoor.fetch_profile(profile, timeout=7, retries=1, opener=opener)
        self.assertTrue(any("18081/companies/ratings" in url for url in calls))
        self.assertFalse(any("3000/chromium" in url for url in calls))

    def test_parse_omkar_company_ratings_reads_only_overall_rating(self):
        body = {
            "company": {"id": 8990981, "name": "Heineken Brasil"},
            "ratings": {"overall": 4.0, "culture_and_values": 3.9},
            "reviews_count": 245,
            "reviews": [{"pros": "texto que não deve ser capturado"}],
        }
        profile = {
            "company_names": ["Heineken Brasil", "HEINEKEN Brazil"],
            "url": "https://www.glassdoor.com.br/Avaliações/Heineken-Brasil-Avaliações-E8990981.htm",
        }
        self.assertEqual(
            glassdoor.parse_omkar_company_ratings(body, profile),
            {"rating": 4.0, "review_count": 245, "source": "omkar", "glassdoor_id": 8990981},
        )

    def test_parse_omkar_company_ratings_rejects_wrong_company(self):
        body = {
            "company": {"id": 1, "name": "Outra Empresa"},
            "ratings": {"overall": 4.8},
            "reviews_count": 12,
        }
        with self.assertRaises(glassdoor.ProfileDataUnavailable):
            glassdoor.parse_omkar_company_ratings(
                body,
                {"company_names": ["Empresa Teste"], "url": manifest()["profiles"]["empresa-teste"]["url"]},
            )

    def test_omkar_rejects_conflicting_profile_identities(self):
        profile = {"company_names": ["Empresa Teste"],
                   "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE1.11,24.htm"}
        base = {"company": {"name": "Empresa Teste"}, "ratings": {"overall": 4.2},
                "reviews_count": 1}
        cases = [
            ({"id": "2"}, {}),
            ({"id": 2}, {}),
            ({"url": "https://www.glassdoor.com.br/Reviews/Outra-Reviews-E2.htm"}, {}),
            ({}, {"url": "https://www.glassdoor.com.br/Reviews/Outra-Reviews-E2.htm"}),
        ]
        for company_fields, payload_fields in cases:
            with self.subTest(company_fields=company_fields, payload_fields=payload_fields):
                body = {**base, **payload_fields, "company": {**base["company"], **company_fields}}
                with self.assertRaises(glassdoor.ProfileDataUnavailable):
                    glassdoor.parse_omkar_company_ratings(body, profile)
        with self.assertRaises(glassdoor.ProfileDataUnavailable):
            glassdoor.parse_omkar_company_ratings(base, {**profile, "glassdoor_id": "2"})

    def test_omkar_accepts_matching_string_id_and_alternate_profile_url(self):
        profile = {"company_names": ["Empresa Teste"], "glassdoor_id": "1",
                   "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE1.11,24.htm"}
        body = {"company": {"name": "Empresa Teste", "id": "1",
                            "url": "https://www.glassdoor.com.br/Reviews/Empresa-Teste-Reviews-E1.htm"},
                "ratings": {"overall": 4.2}, "reviews_count": 1}
        self.assertEqual(glassdoor.parse_omkar_company_ratings(body, profile),
                         {"rating": 4.2, "review_count": 1, "source": "omkar", "glassdoor_id": 1})

    def test_omkar_rejects_missing_or_zero_reviews(self):
        profile = {"company_names": ["Empresa Teste"]}
        for count in (None, 0, "0", "invalid"):
            with self.subTest(count=count):
                body = {"company": {"name": "Empresa Teste"}, "ratings": {"overall": 4.2}}
                if count is not None:
                    body["reviews_count"] = count
                with self.assertRaises(glassdoor.ProfileDataUnavailable):
                    glassdoor.parse_omkar_company_ratings(body, profile)

    def test_fetch_profile_uses_local_omkar_ratings_endpoint(self):
        requests = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return json.dumps({
                    "company": {"name": "Empresa Teste"},
                    "ratings": {"overall": 4.6},
                    "reviews_count": 17,
                }).encode("utf-8")

        def opener(request, timeout):
            requests.append((request.full_url, timeout))
            return Response()

        profile = manifest()["profiles"]["empresa-teste"]
        with patch.dict(
            "os.environ",
            {
                "OMKAR_GLASSDOOR_ENABLED": "true",
                "OMKAR_GLASSDOOR_ENDPOINT": "http://127.0.0.1:18081",
            },
        ):
            self.assertEqual(
                glassdoor.fetch_profile(profile, timeout=7, opener=opener),
                {"rating": 4.6, "review_count": 17, "source": "omkar"},
            )
        self.assertEqual(requests[0][0], "http://127.0.0.1:18081/companies/ratings?company=Empresa+Teste")
        self.assertEqual(requests[0][1], 7)

    def test_manifest_url_is_explicit_and_canonical(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            path.write_text(
                json.dumps({
                    "schema_version": 1,
                    "profiles": [{
                        "id": "empresa-teste",
                        "approved": True,
                        "company_names": ["Empresa Teste"],
                        "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE1.htm?x=1",
                    }],
                }),
                encoding="utf-8",
            )
            loaded = glassdoor.load_manifest(path)
        self.assertEqual(
            loaded["profiles"]["empresa-teste"]["url"],
            "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE1.htm",
        )
        self.assertFalse(glassdoor.is_canonical_profile_url("https://example.com/profile"))

    def test_failed_daily_refresh_preserves_last_valid_values_and_is_not_retried_same_day(self):
        previous = {
            "schema_version": 1,
            "profiles": {
                "empresa-teste": {
                    "id": "empresa-teste",
                    "company_names": ["Empresa Teste"],
                    "url": manifest()["profiles"]["empresa-teste"]["url"],
                    "rating": 4.1,
                    "review_count": 88,
                    "checked_at": "2026-11-10",
                    "last_attempted_date": "2026-11-10",
                }
            },
        }
        calls = []

        def fail(profile, **kwargs):
            calls.append(profile["id"])
            raise TimeoutError("timeout")

        updated, summary = glassdoor.update_cache(
            manifest(),
            previous,
            now=datetime(2026, 11, 11, 8, 0),
            fetcher=fail,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )
        entry = updated["profiles"]["empresa-teste"]
        self.assertEqual(entry["rating"], 4.1)
        self.assertEqual(entry["review_count"], 88)
        self.assertEqual(entry["checked_at"], "2026-11-10")
        self.assertEqual(entry["last_attempted_date"], "2026-11-11")
        self.assertEqual(summary["failed"], 1)

        again, second = glassdoor.update_cache(
            manifest(),
            updated,
            now=datetime(2026, 11, 11, 20, 0),
            fetcher=fail,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )
        self.assertEqual(calls, ["empresa-teste"])
        self.assertEqual(second["skipped"], 1)
        self.assertEqual(again["profiles"]["empresa-teste"]["rating"], 4.1)

    def test_forced_refresh_retries_profile_marked_today(self):
        previous = {
            "schema_version": 1,
            "profiles": {
                "empresa-teste": {
                    "id": "empresa-teste",
                    "company_names": ["Empresa Teste"],
                    "url": manifest()["profiles"]["empresa-teste"]["url"],
                    "rating": None,
                    "review_count": None,
                    "checked_at": None,
                    "last_attempted_date": "2026-11-12",
                }
            },
        }
        calls = []

        def succeed(profile, **kwargs):
            calls.append(profile["id"])
            return {"rating": 4.6, "review_count": 17}

        updated, summary = glassdoor.update_cache(
            manifest(),
            previous,
            now=datetime(2026, 11, 12, 20, 0),
            fetcher=succeed,
            sleeper=lambda _seconds: None,
            profile_delay=0,
            force=True,
        )
        self.assertEqual(calls, ["empresa-teste"])
        self.assertEqual(summary["succeeded"], 1)
        self.assertEqual(summary["skipped"], 0)
        self.assertEqual(updated["profiles"]["empresa-teste"]["rating"], 4.6)
        self.assertEqual(updated["profiles"]["empresa-teste"]["checked_at"], "2026-11-12")

    def test_catalog_refresh_discovers_all_companies_in_a_resumable_batch(self):
        snapshot = {
            "count": 3,
            "dict": {"company": ["Empresa Nova", "Outra Empresa", "Empresa Teste"]},
            "jobs": {"cmp": [0, 1, 2]},
        }
        calls = []

        def succeed(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.4, "review_count": 31}

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            {
                "schema_version": 1,
                "profiles": manifest()["profiles"],
                "catalog_profiles": {},
            },
            now=datetime(2026, 11, 12, 8, 0),
            batch_size=1,
            fetcher=succeed,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        self.assertEqual(calls, ["Empresa Nova"])
        self.assertEqual(summary["discovered"], 2)
        self.assertEqual(summary["attempted"], 1)
        self.assertEqual(summary["succeeded"], 1)
        self.assertEqual(
            updated["catalog_profiles"][glassdoor.company_key("Empresa Nova")]["rating"],
            4.4,
        )
        self.assertNotIn(glassdoor.company_key("Empresa Teste"), updated["catalog_profiles"])

    def test_catalog_refresh_prioritizes_unrated_by_job_count_and_preserves_classified(self):
        snapshot = {
            "count": 8,
            "dict": {
                "company": [
                    "Empresa Z",
                    "Empresa Beta",
                    "Empresa Alpha",
                    "Empresa Classificada",
                ]
            },
            "jobs": {"cmp": [0, 0, 0, 1, 1, 2, 2, 3]},
        }
        classified_key = glassdoor.company_key("Empresa Classificada")
        previous = {
            "schema_version": 1,
            "profiles": manifest()["profiles"],
            "catalog_profiles": {
                classified_key: {
                    "company_names": ["Empresa Classificada"],
                    "rating": 4.8,
                    "review_count": 120,
                    "checked_at": "2026-11-12",
                    "last_attempted_date": "2026-11-12",
                }
            },
        }
        calls = []

        def succeed(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.4, "review_count": 31}

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            previous,
            now=datetime(2026, 11, 13, 8, 0),
            batch_size=3,
            force=True,
            fetcher=succeed,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        self.assertEqual(calls, ["Empresa Z", "Empresa Alpha", "Empresa Beta"])
        self.assertEqual(summary["discovered"], 4)
        self.assertEqual(summary["unrated"], 3)
        self.assertEqual(summary["preserved"], 1)
        self.assertEqual(summary["attempted"], 3)
        self.assertEqual(summary["succeeded"], 3)
        self.assertEqual(
            updated["catalog_profiles"][classified_key]["rating"],
            4.8,
        )
        self.assertEqual(
            updated["catalog_profiles"][classified_key]["checked_at"],
            "2026-11-12",
        )

    def test_catalog_refresh_uses_requested_offset_for_distinct_forced_batch(self):
        snapshot = {
            "count": 7,
            "dict": {"company": ["Empresa C", "Empresa A", "Empresa B", "Empresa Teste"]},
            "jobs": {"cmp": [0, 0, 0, 1, 2, 2, 3]},
        }
        calls = []

        def succeed(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.4, "review_count": 31}

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            {
                "schema_version": 1,
                "profiles": manifest()["profiles"],
                "catalog_profiles": {},
            },
            now=datetime(2026, 11, 13, 8, 0),
            batch_size=2,
            catalog_offset=1,
            force=True,
            fetcher=succeed,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        self.assertEqual(calls, ["Empresa B", "Empresa A"])
        self.assertEqual(summary["offset"], 1)
        self.assertEqual(summary["before_offset"], 1)
        self.assertEqual(summary["attempted"], 2)
        self.assertEqual(summary["succeeded"], 2)
        self.assertEqual(
            updated["catalog_profiles"][glassdoor.company_key("Empresa A")]["rating"],
            4.4,
        )

    def test_catalog_resolution_injects_exact_canonical_profile_before_fetch(self):
        snapshot = {
            "count": 2,
            "dict": {"company": ["Empresa Nova"]},
            "jobs": {"cmp": [0, 0]},
        }
        resolved_url = (
            "https://www.glassdoor.com.br/Avaliações/Empresa-Nova-Avaliações-E123.htm"
        )
        calls = []

        def resolver(company_name):
            self.assertEqual(company_name, "Empresa Nova")
            return [{"company_name": "Empresa Nova", "url": resolved_url}]

        def succeed(profile, **kwargs):
            calls.append(profile)
            return {"rating": 4.4, "review_count": 31, "source": "omkar"}

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            {"schema_version": 1, "profiles": manifest()["profiles"], "catalog_profiles": {}},
            now=datetime(2026, 11, 13, 8, 0),
            batch_size=1,
            resolver=resolver,
            fetcher=succeed,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        key = glassdoor.company_key("Empresa Nova")
        self.assertEqual(summary["resolved"], 1)
        self.assertEqual(summary["resolution_ambiguous"], 0)
        self.assertEqual(summary["resolution_missing"], 0)
        self.assertEqual(calls[0]["url"], resolved_url)
        self.assertEqual(updated["catalog_profiles"][key]["rating"], 4.4)
        self.assertEqual(
            updated["catalog_profiles"][key]["resolved_url"],
            resolved_url,
        )

    def test_catalog_resolution_rejects_noncanonical_or_ambiguous_candidates(self):
        snapshot = {
            "count": 2,
            "dict": {"company": ["Empresa Nova", "Empresa Ambigua"]},
            "jobs": {"cmp": [0, 1]},
        }
        ambiguous_key = glassdoor.company_key("Empresa Ambigua")
        missing_key = glassdoor.company_key("Empresa Nova")
        previous = {
            "schema_version": 1,
            "profiles": manifest()["profiles"],
            "catalog_profiles": {
                missing_key: {
                    "company_names": ["Empresa Nova"],
                    "rating": None,
                    "review_count": 18,
                    "checked_at": "2026-11-11",
                }
            },
        }
        calls = []

        def resolver(company_name):
            if company_name == "Empresa Nova":
                return [{
                    "company_name": "Empresa Nova",
                    "url": "https://www.glassdoor.com.br/job-listing/vaga-E123.htm",
                }]
            return [
                {
                    "company_name": "Empresa Ambigua",
                    "url": "https://www.glassdoor.com.br/Avaliações/Empresa-Ambigua-Avaliações-E1.htm",
                },
                {
                    "company_name": "Empresa Ambigua",
                    "url": "https://www.glassdoor.com.br/Reviews/Empresa-Ambigua-Reviews-E2.htm",
                },
            ]

        def fail_if_called(profile, **kwargs):
            calls.append(profile)
            raise AssertionError("a fonte não deve ser chamada sem URL única aprovada")

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            previous,
            now=datetime(2026, 11, 13, 8, 0),
            batch_size=2,
            resolver=resolver,
            fetcher=fail_if_called,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        self.assertEqual(calls, [])
        self.assertEqual(summary["resolution_missing"], 1)
        self.assertEqual(summary["resolution_ambiguous"], 1)
        self.assertIsNone(updated["catalog_profiles"][missing_key]["rating"])
        self.assertEqual(
            updated["catalog_profiles"][missing_key]["resolution_status"],
            "missing",
        )
        self.assertEqual(
            updated["catalog_profiles"][ambiguous_key]["resolution_status"],
            "ambiguous",
        )

    def test_browserless_catalog_resolver_accepts_one_exact_glassdoor_profile(self):
        requests = []

        class Response:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return self.body

        def opener(request, timeout):
            requests.append((request, timeout))
            if request.full_url == "https://www.glassdoor.com.br/robots.txt":
                return Response(b"User-agent: *\nAllow: /\n")
            payload = json.loads(request.data.decode("utf-8"))
            self.assertIn(
                "https://www.glassdoor.com.br/Search/results.htm?keyword=Cresol",
                payload["url"],
            )
            return Response(
                b'<a href="/Avalia%C3%A7%C3%B5es/Cresol-Avalia%C3%A7%C3%B5es-E665894.htm">Cresol</a>'
            )

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.resolve_catalog_profile_via_browserless(
                "Cresol",
                timeout=7,
                opener=opener,
            )

        self.assertEqual(result["status"], "matched")
        self.assertEqual(
            result["url"],
            "https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Cresol-Avalia%C3%A7%C3%B5es-E665894.htm",
        )
        self.assertEqual(result["source"], "browserless")
        self.assertEqual(len(requests), 2)

    def test_browserless_catalog_resolver_marks_zero_exact_profiles_missing(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return b"<main><p>Nenhum resultado relevante</p></main>"

        def opener(request, timeout):
            if request.full_url.endswith("/robots.txt"):
                return Response()
            return Response()

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.resolve_catalog_profile_via_browserless(
                "Cresol",
                opener=opener,
            )

        self.assertEqual(
            result,
            {
                "status": "missing",
                "reason": "no_exact_profile",
                "source": "browserless",
            },
        )

    def test_browserless_catalog_resolver_marks_multiple_exact_profiles_ambiguous(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return (
                    b'<a href="/Avalia%C3%A7%C3%B5es/Cresol-Avalia%C3%A7%C3%B5es-E1.htm">Cresol</a>'
                    b'<a href="/Overview/Working-at-Cresol-EI_IE2.htm">Cresol</a>'
                )

        def opener(request, timeout):
            return Response()

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.resolve_catalog_profile_via_browserless(
                "Cresol",
                opener=opener,
            )

        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(result["reason"], "multiple_exact_profiles")
        self.assertEqual(result["source"], "browserless")

    def test_browserless_catalog_resolver_rejects_jobs_generic_search_and_other_domains(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return (
                    b'<a href="/job-listing/Cresol-E1.htm">Cresol</a>'
                    b'<a href="https://evil.example/Avalia%C3%A7%C3%B5es/Cresol-Avalia%C3%A7%C3%B5es-E2.htm">Cresol</a>'
                    b'<a href="/Search/results.htm?keyword=Cresol">Cresol</a>'
                )

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.resolve_catalog_profile_via_browserless(
                "Cresol",
                opener=lambda _request, _timeout: Response(),
            )

        self.assertEqual(result["status"], "missing")
        self.assertEqual(result["reason"], "no_exact_profile")

    def test_browserless_catalog_resolver_does_not_call_browserless_when_disabled(self):
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            raise AssertionError("Browserless não deveria ser chamado")

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "false",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ):
            result = glassdoor.resolve_catalog_profile_via_browserless(
                "Cresol",
                opener=opener,
            )

        self.assertEqual(
            result,
            {
                "status": "disabled",
                "reason": "browserless_disabled",
                "source": "disabled",
            },
        )
        self.assertEqual(calls, [])

    def test_catalog_browserless_budget_covers_resolution_and_profile_fallback(self):
        snapshot = {
            "count": 2,
            "dict": {"company": ["Empresa A", "Empresa B"]},
            "jobs": {"cmp": [0, 1]},
        }
        resolver_calls = []
        fetch_calls = []

        def resolved(company_name, **kwargs):
            resolver_calls.append(company_name)
            return {
                "status": "matched",
                "url": "https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Empresa-A-Avalia%C3%A7%C3%B5es-E1.htm",
                "source": "browserless",
            }

        def fail_after_primary(profile, **kwargs):
            fetch_calls.append(profile)
            self.assertTrue(profile["browserless_fallback"])
            error = glassdoor.GlassdoorFetchError("fonte primária indisponível")
            error.fallback_attempted = True
            raise error

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ), patch.object(
            glassdoor_catalog,
            "resolve_catalog_profile_via_browserless",
            side_effect=resolved,
        ):
            updated, summary = glassdoor.update_catalog_cache(
                snapshot,
                {"schema_version": 1, "profiles": manifest()["profiles"], "catalog_profiles": {}},
                now=datetime(2026, 11, 13, 8, 0),
                batch_size=2,
                fetcher=fail_after_primary,
                sleeper=lambda _seconds: None,
                profile_delay=0,
                catalog_browserless_max_calls=2,
            )

        self.assertEqual(resolver_calls, ["Empresa A"])
        self.assertEqual(len(fetch_calls), 1)
        self.assertEqual(summary["browserless_failed"], 1)
        self.assertEqual(summary["resolution_disabled"], 1)
        self.assertEqual(
            updated["catalog_profiles"][glassdoor.company_key("Empresa B")]["resolution_reason"],
            "browserless_budget_exhausted",
        )

    def test_catalog_resolution_reuses_cached_url_without_spending_resolution_budget(self):
        snapshot = {
            "count": 1,
            "dict": {"company": ["Empresa Cacheada"]},
            "jobs": {"cmp": [0]},
        }
        key = glassdoor.company_key("Empresa Cacheada")
        resolved_url = (
            "https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Empresa-Cacheada-"
            "Avalia%C3%A7%C3%B5es-E77.htm"
        )
        calls = []

        def succeed(profile, **kwargs):
            calls.append(profile)
            self.assertEqual(profile["url"], resolved_url)
            self.assertTrue(profile["browserless_fallback"])
            return {"rating": 4.6, "review_count": 77, "source": "omkar"}

        with patch.dict(
            "os.environ",
            {
                "BROWSERLESS_GLASSDOOR_ENABLED": "true",
                "BROWSERLESS_ENDPOINT": "http://127.0.0.1:3000/chromium/content",
                "BROWSERLESS_TOKEN": "test-token",
            },
        ), patch.object(
            glassdoor_catalog,
            "resolve_catalog_profile_via_browserless",
            side_effect=AssertionError("URL resolvida em cache não deve ser consultada"),
        ):
            updated, summary = glassdoor.update_catalog_cache(
                snapshot,
                {
                    "schema_version": 1,
                    "profiles": manifest()["profiles"],
                    "catalog_profiles": {
                        key: {
                            "company_names": ["Empresa Cacheada"],
                            "resolved_url": resolved_url,
                            "resolution_status": "matched",
                            "resolution_checked_at": "2026-11-12",
                            "resolution_source": "browserless",
                            "rating": None,
                            "review_count": 12,
                            "checked_at": None,
                            "last_attempted_date": None,
                        }
                    },
                },
                now=datetime(2026, 11, 13, 8, 0),
                batch_size=1,
                fetcher=succeed,
                sleeper=lambda _seconds: None,
                profile_delay=0,
                catalog_browserless_max_calls=1,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(summary["resolved"], 1)
        self.assertEqual(summary["resolution_errors"], 0)
        self.assertEqual(updated["catalog_profiles"][key]["resolution_source"], "cache")
        self.assertEqual(updated["catalog_profiles"][key]["rating"], 4.6)

    def test_catalog_refresh_preserves_previous_review_count_when_source_fails(self):
        snapshot = {
            "count": 1,
            "dict": {"company": ["Empresa Nova"]},
            "jobs": {"cmp": [0]},
        }
        key = glassdoor.company_key("Empresa Nova")
        previous = {
            "schema_version": 1,
            "profiles": manifest()["profiles"],
            "catalog_profiles": {
                key: {
                    "company_names": ["Empresa Nova"],
                    "rating": None,
                    "review_count": 18,
                    "checked_at": "2026-11-04",
                    "last_attempted_date": "2026-11-04",
                }
            },
        }

        def fail(_profile, **kwargs):
            raise TimeoutError("timeout")

        updated, summary = glassdoor.update_catalog_cache(
            snapshot,
            previous,
            now=datetime(2026, 11, 12, 8, 0),
            fetcher=fail,
            sleeper=lambda _seconds: None,
            profile_delay=0,
        )

        entry = updated["catalog_profiles"][key]
        self.assertEqual(summary["failed"], 1)
        self.assertIsNone(entry["rating"])
        self.assertEqual(entry["review_count"], 18)
        self.assertEqual(entry["checked_at"], "2026-11-04")
        self.assertEqual(entry["last_attempted_date"], "2026-11-12")

    def test_enrich_snapshot_uses_nulls_for_unconfigured_companies(self):
        payload = {
            "schema_version": 3,
            "count": 2,
            "dict": {"company": ["Empresa Teste", "Outra Empresa"]},
            "jobs": {"cmp": [0, 1]},
        }
        cache = {
            "schema_version": 1,
            "profiles": {
                "empresa-teste": {
                    "company_names": ["Empresa Teste"],
                    "url": manifest()["profiles"]["empresa-teste"]["url"],
                    "rating": 4.5,
                    "review_count": 120,
                    "checked_at": "2026-11-11",
                }
            },
        }
        enriched, matched = glassdoor.enrich_snapshot(payload, cache)
        self.assertEqual(matched, 1)
        self.assertEqual(enriched["jobs"]["gdr"], [4.5, None])
        self.assertEqual(enriched["jobs"]["gdc"], [120, None])
        self.assertEqual(enriched["jobs"]["gdu"][1], None)
        self.assertEqual(enriched["jobs"]["gdt"], ["2026-11-11", None])

    def test_enrich_snapshot_keeps_hasdata_rating_and_reference_separate(self):
        payload = {
            "schema_version": 3,
            "count": 1,
            "dict": {"company": ["Empresa Teste"]},
            "jobs": {"cmp": [0]},
        }
        cache = {
            "schema_version": 1,
            "profiles": {
                "empresa-teste": {
                    "company_names": ["Empresa Teste"],
                    "url": manifest()["profiles"]["empresa-teste"]["url"],
                    "hasdata_rating": 4.4,
                    "hasdata_reference_url": "https://www.glassdoor.com.br/job-listing/vaga-1.htm",
                    "hasdata_checked_at": "2026-11-11",
                }
            },
        }
        enriched, matched = glassdoor.enrich_snapshot(payload, cache)
        self.assertEqual(matched, 1)
        self.assertEqual(enriched["jobs"]["gdr"], [None])
        self.assertEqual(enriched["jobs"]["gdc"], [None])
        self.assertEqual(enriched["jobs"]["gfr"], [4.4])
        self.assertEqual(enriched["jobs"]["gfu"], ["https://www.glassdoor.com.br/job-listing/vaga-1.htm"])
        self.assertEqual(enriched["jobs"]["gft"], ["2026-11-11"])

    def test_enrich_snapshot_hides_fallback_when_official_rating_exists(self):
        payload = {
            "schema_version": 3,
            "count": 1,
            "dict": {"company": ["Empresa Teste"]},
            "jobs": {"cmp": [0]},
        }
        cache = {
            "schema_version": 1,
            "profiles": {
                "empresa-teste": {
                    "company_names": ["Empresa Teste"],
                    "url": manifest()["profiles"]["empresa-teste"]["url"],
                    "rating": 4.0,
                    "checked_at": "2026-11-12",
                    "hasdata_rating": 4.2,
                    "hasdata_reference_url": "https://www.glassdoor.com.br/job-listing/vaga-1.htm",
                    "hasdata_checked_at": "2026-11-12",
                }
            },
        }
        enriched, matched = glassdoor.enrich_snapshot(payload, cache)
        self.assertEqual(matched, 1)
        self.assertEqual(enriched["jobs"]["gdr"], [4.0])
        self.assertEqual(enriched["jobs"]["gfr"], [None])
        self.assertEqual(enriched["jobs"]["gfu"], [None])
        self.assertEqual(enriched["jobs"]["gft"], [None])

    def test_enrich_snapshot_matches_catalog_name_heineken_brazil(self):
        payload = {
            "schema_version": 3,
            "count": 1,
            "dict": {"company": ["HEINEKEN Brazil"]},
            "jobs": {"cmp": [0]},
        }
        cache = {
            "schema_version": 1,
            "profiles": {
                "heineken-brasil": {
                    "company_names": ["Heineken N.V.", "HEINEKEN Brazil"],
                    "url": "https://www.glassdoor.com.br/Avalia%C3%A7%C3%B5es/Heineken-Brasil-Avalia%C3%A7%C3%B5es-E8990981.htm",
                    "hasdata_rating": 4.2,
                    "hasdata_reference_url": "https://www.glassdoor.com.br/job-listing/vaga-1.htm",
                    "hasdata_checked_at": "2026-11-12",
                }
            },
        }
        enriched, matched = glassdoor.enrich_snapshot(payload, cache)
        self.assertEqual(matched, 1)
        self.assertEqual(enriched["jobs"]["gfr"], [4.2])
        self.assertEqual(enriched["jobs"]["gfu"], ["https://www.glassdoor.com.br/job-listing/vaga-1.htm"])
        self.assertEqual(enriched["jobs"]["gft"], ["2026-11-12"])

    def test_enrich_snapshot_matches_discovered_catalog_company(self):
        payload = {
            "schema_version": 3,
            "count": 1,
            "dict": {"company": ["Empresa Nova"]},
            "jobs": {"cmp": [0]},
        }
        cache = {
            "schema_version": 1,
            "profiles": {},
            "catalog_profiles": {
                "empresa nova": {
                    "company_names": ["Empresa Nova"],
                    "rating": 4.4,
                    "review_count": 31,
                    "checked_at": "2026-11-12",
                }
            },
        }

        enriched, matched = glassdoor.enrich_snapshot(payload, cache)

        self.assertEqual(matched, 1)
        self.assertEqual(enriched["jobs"]["gdr"], [4.4])
        self.assertEqual(enriched["jobs"]["gdc"], [31])
        self.assertEqual(enriched["jobs"]["gdu"], [None])

    def test_export_snapshot_includes_optional_arrays_without_changing_job_count(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = storage.connect(str(Path(directory) / "jobs.db"))
            storage.upsert(conn, [{
                "source": "portal",
                "native_id": "1",
                "title": "Vaga",
                "company": "Empresa Teste",
                "url": "https://example.com/1",
                "city": "São Paulo",
                "state": "SP",
                "country": "BR",
                "market": "BR",
                "skills": [],
                "contract_types": [],
            }], today="2026-11-11")
            output = Path(directory) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(output),
                today="2026-11-11",
                glassdoor_cache={
                    "schema_version": 1,
                    "profiles": {
                        "empresa-teste": {
                            "company_names": ["Empresa Teste"],
                            "url": manifest()["profiles"]["empresa-teste"]["url"],
                            "rating": 4.2,
                            "review_count": 42,
                            "checked_at": "2026-11-11",
                        }
                    },
                },
            )
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 1)
            self.assertEqual(data["jobs"]["gdr"], [4.2])
            self.assertEqual(data["jobs"]["gdc"], [42])
            conn.close()

    def test_daily_workflow_is_separate_and_serialized(self):
        workflow = (ROOT / ".github/workflows/glassdoor-daily.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "23 6 * * *"', workflow)
        self.assertIn("group: catalog-publication", workflow)
        self.assertIn("glassdoor.py", workflow)
        self.assertIn("--timeout 15", workflow)
        self.assertIn("--profile-delay 1", workflow)
        self.assertIn("catalog_batch_size", workflow)
        self.assertIn("catalog_offset", workflow)
        self.assertIn("--catalog-batch-size", workflow)
        self.assertIn("--catalog-offset", workflow)
        self.assertIn("force_refresh", workflow)
        self.assertIn("extra_args+=(--force)", workflow)
        self.assertIn('"${extra_args[@]}"', workflow)
        self.assertIn("runs-on: self-hosted", workflow)
        self.assertIn("OMKAR_GLASSDOOR_ENDPOINT", workflow)
        self.assertIn("BROWSERLESS_GLASSDOOR_ENABLED", workflow)
        self.assertIn("BROWSERLESS_ENDPOINT", workflow)
        self.assertIn("catalog_browserless_max_calls", workflow)
        self.assertIn("--catalog-browserless-max-calls", workflow)
        self.assertNotIn(r"\${{", workflow)
        self.assertIn("glassdoor-scraper.git", workflow)
        self.assertNotIn("JOBS_SOURCE_WORKERS", workflow)

    def test_daily_batch_defaults_match_collector(self):
        workflow = (ROOT / ".github/workflows/glassdoor-daily.yml").read_text(encoding="utf-8")
        size = glassdoor.DEFAULT_CATALOG_BATCH_SIZE
        batch_input = workflow.split("      catalog_batch_size:", 1)[1].split("      catalog_offset:", 1)[0]
        self.assertIn(f"default: {size}\n", batch_input)
        self.assertIn("inputs.catalog_batch_size || '" + str(size) + "'", workflow)
        self.assertIn('catalog_batch_size="${INPUT_CATALOG_BATCH_SIZE:-' + str(size) + '}"', workflow)

    def test_daily_workflow_prepares_fit_vendor_assets_and_retries_pages_deploy(self):
        workflow = (ROOT / ".github/workflows/glassdoor-daily.yml").read_text(encoding="utf-8")
        self.assertIn("actions/setup-node@", workflow)
        self.assertIn("npm run prepare:fit", workflow)
        self.assertIn("docs/vendor/pdf.mjs", workflow)
        self.assertIn("docs/vendor/pdf.worker.mjs", workflow)
        self.assertIn("docs/vendor/mammoth.browser.min.js", workflow)
        self.assertIn("--depth=1", workflow)
        self.assertIn("- name: Aguardar o artefato do Pages na API", workflow)
        self.assertIn("id: deployment-retry", workflow)
        self.assertIn(
            "url: ${{ steps.deployment.outputs.page_url || steps.deployment-retry.outputs.page_url }}",
            workflow,
        )

    def test_frontend_does_not_turn_missing_metrics_into_zero(self):
        app = (ROOT / "docs/app.js").read_text(encoding="utf-8")
        self.assertIn("function optionalGlassdoorNumber(value)", app)
        self.assertIn("const rating = optionalGlassdoorNumber(job.glassdoorRating);", app)
        self.assertIn("const fallbackRating = optionalGlassdoorNumber(job.glassdoorFallbackRating);", app)
        self.assertNotIn("const rating = Number(job.glassdoorRating);", app)
        self.assertNotIn("const fallbackRating = Number(job.glassdoorFallbackRating);", app)


if __name__ == "__main__":
    unittest.main()
