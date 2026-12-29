# -*- coding: utf-8 -*-
"""Cobertura das notas Glassdoor no catálogo: Omkar sem URL e fila justa (sem rede)."""
import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import glassdoor  # noqa: E402
import glassdoor_catalog  # noqa: E402
import glassdoor_common  # noqa: E402
import glassdoor_profiles  # noqa: E402

SNAPSHOT = {
    "count": 4,
    "dict": {"company": ["Empresa Grande", "Empresa Pequena", "Nunca Tentada"]},
    "jobs": {"cmp": [0, 0, 1, 2]},
}
NO_BROWSERLESS = {"BROWSERLESS_GLASSDOOR_ENABLED": "false"}


def entry(name, last_attempted=None):
    return {"company_names": [name], "status": "unavailable" if last_attempted else "",
            "last_attempted_date": last_attempted}


class CatalogCoverageTests(unittest.TestCase):
    def _run(self, catalog_profiles, batch_size, fetch):
        with patch.dict(os.environ, NO_BROWSERLESS), \
             patch.object(glassdoor_catalog, "fetch_profile", fetch):
            return glassdoor.update_catalog_cache(
                SNAPSHOT,
                {"schema_version": 1, "profiles": {}, "catalog_profiles": catalog_profiles},
                now=datetime(2026, 11, 17, 8, 0),
                batch_size=batch_size,
                fetcher=fetch,
                sleeper=lambda _seconds: None,
                profile_delay=0,
            )

    def test_without_browserless_the_company_is_still_queried_by_name(self):
        calls = []

        def fetch(profile, **kwargs):
            calls.append((profile["scraper_company"], profile.get("url")))
            return {"rating": 4.1, "review_count": 12, "source": "omkar"}

        updated, summary = self._run({}, 3, fetch)
        self.assertEqual(sorted(name for name, _ in calls),
                         ["Empresa Grande", "Empresa Pequena", "Nunca Tentada"])
        self.assertTrue(all(url is None for _, url in calls))
        self.assertEqual(summary["succeeded"], 3)
        self.assertEqual(summary["resolution_disabled"], 0)
        rated = [e for e in updated["catalog_profiles"].values() if e["rating"] == 4.1]
        self.assertEqual(len(rated), 3)
        self.assertTrue(all(e["resolution_source"] == "name" for e in rated))

    def test_queue_prefers_never_attempted_then_oldest_attempt(self):
        calls = []

        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            raise glassdoor.ProfileDataUnavailable("sem nota")

        keys = {name: glassdoor.company_key(name) for name in SNAPSHOT["dict"]["company"]}
        previous = {
            keys["Empresa Grande"]: entry("Empresa Grande", "2026-11-16"),
            keys["Empresa Pequena"]: entry("Empresa Pequena", "2026-11-10"),
        }
        self._run(previous, 2, fetch)
        self.assertEqual(calls, ["Nunca Tentada", "Empresa Pequena"])


class NameCleanupTests(unittest.TestCase):
    def test_legal_suffix_free(self):
        cases = {
            "Wiz, Inc.": "Wiz",
            "Banco XYZ S.A.": "Banco XYZ",
            "LOJA ELETRICA LIMITADA": "LOJA ELETRICA",
            "Quantum-Systems GmbH": "Quantum-Systems",
            "Empresa Exemplo Ltda.": "Empresa Exemplo",
            "Squadra": None,
            "Acme": None,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(glassdoor_catalog.legal_suffix_free(name), expected)

    def test_invalid_company_names(self):
        for name in ("Homologação - Vagas", "Vagas Granjas São José",
                     "Legal Counsel - 12 month FTC at Rightmove Greenhouse", "x" * 121):
            with self.subTest(name=name[:30]):
                self.assertTrue(glassdoor_catalog.invalid_company_name(name))
        for name in ("Vagabundo Bar", "Squadra", "Wiz, Inc."):
            with self.subTest(name=name):
                self.assertFalse(glassdoor_catalog.invalid_company_name(name))

    def _run(self, companies, fetch):
        snapshot = {"count": len(companies), "dict": {"company": companies},
                    "jobs": {"cmp": list(range(len(companies)))}}
        with patch.dict(os.environ, NO_BROWSERLESS), \
             patch.object(glassdoor_catalog, "fetch_profile", fetch):
            return glassdoor.update_catalog_cache(
                snapshot, {"schema_version": 1, "profiles": {}, "catalog_profiles": {}},
                now=datetime(2026, 11, 17, 8, 0), batch_size=10, fetcher=fetch,
                sleeper=lambda _s: None, profile_delay=0,
            )

    def test_retries_without_suffix_and_accepts_only_exact_names(self):
        calls = []

        def fetch(profile, **kwargs):
            calls.append((profile["scraper_company"], tuple(profile["company_names"])))
            if profile["scraper_company"] == "Wiz, Inc.":
                return {"rating": 4.5, "review_count": 80}
            raise glassdoor.ProfileDataUnavailable("nome não confere")

        updated, summary = self._run(["Wiz, Inc."], fetch)
        # A grafia original é consultada sem associar outras empresas.
        self.assertEqual(calls[0][0], "Wiz, Inc.")
        self.assertIn("Wiz, Inc.", calls[0][1])
        self.assertEqual(summary["succeeded"], 1)
        rating = next(iter(updated["catalog_profiles"].values()))["rating"]
        self.assertEqual(rating, 4.5)

    def test_failed_retry_keeps_company_unavailable(self):
        def fetch(profile, **kwargs):
            raise glassdoor.ProfileDataUnavailable("sem perfil")

        updated, summary = self._run(["Loja Eletrica Ltda"], fetch)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["suffix_retry_succeeded"], 0)
        self.assertEqual(next(iter(updated["catalog_profiles"].values()))["status"], "unavailable")

    def test_invalid_names_are_skipped_without_queries_or_batch_slots(self):
        calls = []

        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.0, "review_count": 5}

        updated, summary = self._run(["Homologação - Vagas", "Empresa Real"], fetch)
        self.assertEqual(calls, ["Empresa Real"])
        self.assertEqual(summary["invalid_names"], 1)
        invalid = updated["catalog_profiles"][glassdoor.company_key("Homologação - Vagas")]
        self.assertEqual(invalid["resolution_reason"], "invalid_company_name")
        self.assertIn("Homologação - Vagas", invalid["company_names"])


class CatalogPriorityAndSloganTests(unittest.TestCase):
    def test_alternative_name_strips_slogan_and_suffix(self):
        alt = glassdoor_catalog.alternative_company_name
        self.assertEqual(alt("Assaí Atacadista - O atacadista com 50 anos"), "Assaí Atacadista")
        self.assertEqual(alt("CONDOR - CENTRAL"), "CONDOR")
        self.assertEqual(alt("Drogal Farmaceutica LTDA"), "Drogal Farmaceutica")
        self.assertEqual(alt("Atrio Hoteis SA"), "Atrio Hoteis")
        self.assertIsNone(alt("Savegnago"))
        self.assertIsNone(alt("Coca-Cola"))

    def test_generic_career_pages_are_invalid(self):
        self.assertTrue(glassdoor_catalog.invalid_company_name("Página de Carreira"))
        self.assertTrue(glassdoor_catalog.invalid_company_name("Trabalhe Conosco"))
        self.assertFalse(glassdoor_catalog.invalid_company_name("Concremat"))

    def test_not_really_attempted_companies_return_to_front_of_queue(self):
        snapshot = {"dict": {"company": ["Grande", "Antiga"]}, "jobs": {"cmp": [0, 0, 0, 1]}}
        previous = {"profiles": {}, "catalog_profiles": {
            glassdoor.company_key("Grande"): {**entry("Grande", "2026-11-16"),
                                              "resolution_reason": "browserless_disabled"},
            glassdoor.company_key("Antiga"): entry("Antiga", "2026-11-10"),
        }}
        calls = []

        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.0, "source": "omkar"}

        with patch.dict(os.environ, NO_BROWSERLESS):
            glassdoor.update_catalog_cache(snapshot, previous, now=datetime(2026, 11, 17, 8, 0),
                                           batch_size=1, fetcher=fetch,
                                           sleeper=lambda _s: None, profile_delay=0)
        self.assertEqual(calls, ["Grande"])

    def test_slogan_retry_uses_clean_name(self):
        snapshot = {"dict": {"company": ["Assaí Atacadista - O atacadista"]}, "jobs": {"cmp": [0]}}
        calls = []

        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            if profile["scraper_company"] == "Assaí Atacadista - O atacadista":
                return {"rating": 3.9, "source": "omkar"}
            return {"rating": None, "source": "omkar"}

        with patch.dict(os.environ, NO_BROWSERLESS):
            updated, summary = glassdoor.update_catalog_cache(
                snapshot, {"profiles": {}, "catalog_profiles": {}},
                now=datetime(2026, 11, 17, 8, 0), batch_size=5, fetcher=fetch,
                sleeper=lambda _s: None, profile_delay=0)
        self.assertEqual(calls, ["Assaí Atacadista - O atacadista"])
        self.assertEqual(summary["succeeded"], 1)


class LargestCompaniesManifestTests(unittest.TestCase):
    def test_largest_unrated_companies_have_approved_profiles(self):
        manifest = glassdoor.load_manifest()
        aliases = {}
        for profile in manifest["profiles"].values():
            for key in profile["company_keys"]:
                aliases[key] = profile["id"]
        expected = {
            "IEL MT": "iel-instituto-euvaldo-lodi",
            "Vitru Educação": "vitru",
            "Atakarejo": "atakarejo",
            "DIVISÃO COMÉRCIO DO GRUPO ÁGUIA BRANCA": "grupo-aguia-branca",
            "Assaí Atacadista - O atacadista com 50 anos de tradição! #VemserAssaí": "assai-atacadista",
            "McDonald's Restaurante - Arcos Dorados": "arcos-dorados-mcdonalds",
            "Savegnago": "savegnago-supermercados",
            "ORBENK": "grupo-orbenk",
            "DROGAL FARMACEUTICA LTDA": "drogal",
            "Concremat": "concremat",
            "RD Saúde - Farmácias": "rd-saude",
            "Priner": "priner",
            "Magalu": "magazine-luiza",
            "AccorHotel": "accor",
            "Stone - Indeed": "stone",
            "Grupo Daycoval": "banco-daycoval",
            "Brisanet": "brisanet",
        }
        for name, profile_id in expected.items():
            with self.subTest(name=name):
                self.assertEqual(aliases.get(glassdoor.company_key(name)), profile_id)

    def test_related_employers_do_not_inherit_group_ratings(self):
        profiles = glassdoor.load_manifest()["profiles"]
        for company, group in (("Marista Brasil", "grupo-marista"),
                               ("Novo Mateus", "grupo-mateus")):
            with self.subTest(company=company):
                self.assertNotIn(glassdoor.company_key(company),
                                 profiles.get(group, {}).get("company_keys", ()))


class TtlQueueRefreshMetricsTests(unittest.TestCase):
    def test_malformed_omkar_payload_retries_after_seven_days(self):
        snapshot = {"dict": {"company": ["Empresa"]}, "jobs": {"cmp": [0]}}
        for payload in ("{invalid", "[]"):
            with self.subTest(payload=payload):
                def fetch(profile, **_kwargs):
                    return glassdoor.parse_omkar_company_ratings(payload, profile)

                updated, summary = self._run(snapshot, {}, 1, fetch)
                entry = updated["catalog_profiles"]["empresa"]
                self.assertEqual(entry["failure_reason"], "unexpected_error")
                self.assertEqual(entry["next_attempt_date"], "2026-12-19")
                self.assertFalse(summary["consecutive_failures_stop"])

    def test_inconclusive_probes_do_not_count_as_recovery(self):
        names = [f"Empresa {i}" for i in range(12)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(12))}}
        calls, delays = [], []

        def fetch(profile, **_kwargs):
            calls.append(profile["scraper_company"])
            if len(calls) <= 5:
                raise TimeoutError("timed out")
            raise ValueError("parser quebrou")

        updated, summary = self._run(snapshot, {}, 12, fetch, sleeper=delays.append)
        self.assertEqual(summary["attempted"], 8)
        self.assertEqual(summary["queued"], 4)
        self.assertEqual(delays, [30.0, 60.0, 120.0])
        self.assertEqual(summary["systemic_probes"], 3)
        self.assertEqual(summary["systemic_probe_recoveries"], 0)
        self.assertTrue(summary["consecutive_failures_stop"])
        reasons = [entry.get("failure_reason") for entry in updated["catalog_profiles"].values()]
        self.assertEqual(reasons.count("provider_unavailable"), 5)
        self.assertEqual(reasons.count("unexpected_error"), 3)

    def test_malformed_primary_survives_failed_direct_fallback(self):
        profile = {"company_names": ["Empresa"], "scraper_company": "Empresa",
                   "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-EI_IE123.11,18.htm"}
        with (patch.dict(os.environ, {"OMKAR_GLASSDOOR_ENABLED": "true"}),
              patch.object(glassdoor_profiles, "fetch_omkar_profile",
                           side_effect=glassdoor_profiles.MalformedProfilePayload("JSON inválido")),
              patch.object(glassdoor_profiles, "_fetch_direct_profile",
                           side_effect=TimeoutError("timed out"))):
            with self.assertRaises(glassdoor.GlassdoorError) as caught:
                glassdoor_profiles.fetch_profile(profile, retries=1)
        self.assertEqual(glassdoor_catalog.classify_failure(caught.exception), "unexpected_error")

    def test_unverified_no_rating_during_probe_is_inconclusive(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}
        calls = []

        def fetch(_profile, **_kwargs):
            calls.append(1)
            if len(calls) <= 5:
                raise TimeoutError("timed out")
            raise glassdoor.ProfileDataUnavailable("sem nota")

        updated, summary = self._run(snapshot, {}, 9, fetch)
        self.assertEqual(summary["attempted"], 8)
        self.assertEqual(summary["systemic_probe_recoveries"], 0)
        self.assertEqual(sum(e.get("failure_reason") == "no_rating"
                             for e in updated["catalog_profiles"].values()), 3)

    def test_rate_limit_during_probe_stops_and_requeues_outage_entries(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}
        calls = []

        def fetch(_profile, **_kwargs):
            calls.append(1)
            if len(calls) <= 5:
                raise TimeoutError("timed out")
            raise RuntimeError("HTTP 429 too many requests")

        updated, summary = self._run(snapshot, {}, 9, fetch)
        self.assertEqual(summary["stop_reason"], "rate_limited")
        self.assertEqual(summary["systemic_probes"], 1)
        self.assertEqual(summary["systemic_probe_recoveries"], 0)
        reasons = [entry.get("failure_reason") for entry in updated["catalog_profiles"].values()]
        self.assertEqual(reasons.count("provider_unavailable"), 5)
        self.assertEqual(reasons.count("rate_limited"), 1)

    def test_budget_prevents_probe_without_counting_one(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}

        def fetch(_profile, **_kwargs):
            raise TimeoutError("timed out")

        updated, summary = self._run(snapshot, {}, 9, fetch,
                                     clock=lambda: 0, time_budget_seconds=20)
        self.assertEqual(summary["attempted"], 5)
        self.assertEqual(summary["systemic_probes"], 0)
        self.assertEqual(summary["stop_reason"], "time_budget")
        self.assertEqual(summary["provider_unavailable_marked"], 5)
        self.assertEqual(sum(e.get("failure_reason") == "provider_unavailable"
                             for e in updated["catalog_profiles"].values()), 5)

    def test_budget_expires_during_profile_delay_before_probe(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}
        now = [0.0]
        calls = []

        def fetch(profile, **_kwargs):
            calls.append(profile["scraper_company"])
            raise TimeoutError("timed out")

        def sleep(seconds):
            now[0] += seconds

        updated, summary = self._run(
            snapshot, {}, 9, fetch, clock=lambda: now[0], sleeper=sleep,
            profile_delay=1, time_budget_seconds=34.5,
        )
        self.assertEqual(len(calls), 5)
        self.assertEqual(summary["attempted"], 5)
        self.assertEqual(summary["stop_reason"], "time_budget")
        self.assertTrue(summary["time_budget_exhausted"])
        self.assertEqual(summary["systemic_pauses"], 1)
        self.assertEqual(summary["systemic_probes"], 0)
        self.assertEqual(summary["queued"], 4)
        self.assertEqual(summary["provider_unavailable_marked"], 5)
        self.assertEqual(sum(e.get("failure_reason") == "provider_unavailable"
                             for e in updated["catalog_profiles"].values()), 5)

    def test_budget_expires_during_pause_without_counting_probe(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}
        now = [0.0]

        def fetch(_profile, **_kwargs):
            raise TimeoutError("timed out")

        def sleep(_seconds):
            now[0] += 31

        updated, summary = self._run(snapshot, {}, 9, fetch, clock=lambda: now[0],
                                     sleeper=sleep, time_budget_seconds=30)
        self.assertEqual(summary["stop_reason"], "time_budget")
        self.assertEqual(summary["systemic_probes"], 0)
        self.assertEqual(summary["queued"], 4)
        self.assertEqual(summary["provider_unavailable_marked"], 5)
        self.assertEqual(sum(e.get("failure_reason") == "provider_unavailable"
                             for e in updated["catalog_profiles"].values()), 5)

    def _run(self, snapshot, catalog_profiles, batch_size, fetch, now=None, **kwargs):
        kwargs.setdefault("sleeper", lambda _seconds: None)
        kwargs.setdefault("profile_delay", 0)
        with patch.dict(os.environ, NO_BROWSERLESS):
            return glassdoor.update_catalog_cache(
                snapshot,
                {"schema_version": 1, "profiles": {}, "catalog_profiles": catalog_profiles},
                now=now or datetime(2026, 12, 12, 8, 0),
                batch_size=batch_size,
                fetcher=fetch,
                **kwargs,
            )

    def test_definitive_absence_waits_ttl_transient_returns(self):
        snapshot = {"dict": {"company": ["Sem Perfil", "Erro Rede", "Nova"]},
                    "jobs": {"cmp": [0, 1, 2]}}
        previous = {
            "sem perfil": {**entry("Sem Perfil", "2026-12-01"),
                           "failure_reason": "no_exact_profile",
                           "next_attempt_date": "2027-01-30"},
            "erro rede": {**entry("Erro Rede", "2026-12-08"),
                          "failure_reason": "network_error",
                          "next_attempt_date": "2026-12-11"},
        }
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.0, "review_count": 9, "source": "omkar"}
        _updated, summary = self._run(snapshot, previous, 10, fetch)
        self.assertNotIn("Sem Perfil", calls)
        self.assertIn("Erro Rede", calls)
        self.assertEqual(summary["waiting_ttl"], 1)

    def test_failure_records_reason_and_next_attempt(self):
        snapshot = {"dict": {"company": ["Empresa X"]}, "jobs": {"cmp": [0]}}
        def fetch(profile, **kwargs):
            raise TimeoutError("timed out")
        updated, _summary = self._run(snapshot, {}, 5, fetch)
        item = updated["catalog_profiles"]["empresa x"]
        self.assertEqual(item["failure_reason"], "network_error")
        self.assertEqual(item["next_attempt_date"], "2026-12-15")

    def test_queue_prioritizes_jobs_over_never_attempted_small(self):
        companies = ["Grande Falhou"] + [f"Pequena {i}" for i in range(5)]
        snapshot = {"dict": {"company": companies},
                    "jobs": {"cmp": [0] * 200 + [1, 2, 3, 4, 5]}}
        previous = {"grande falhou": {**entry("Grande Falhou", "2026-12-08"),
                                      "failure_reason": "network_error",
                                      "next_attempt_date": "2026-12-11"}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.0, "review_count": 9, "source": "omkar"}
        self._run(snapshot, previous, 1, fetch)
        self.assertEqual(calls, ["Grande Falhou"])

    def test_rated_refresh_due_and_preserves_rating_on_failure(self):
        snapshot = {"dict": {"company": ["Antiga", "Nova"]}, "jobs": {"cmp": [0, 1]}}
        previous = {"antiga": {"company_names": ["Antiga"], "rating": 3.5,
                               "review_count": 40, "checked_at": "2026-10-01",
                               "last_attempted_date": "2026-10-01", "status": "matched"}}
        def fetch(profile, **kwargs):
            raise glassdoor.ProfileDataUnavailable("sem nota")
        updated, summary = self._run(snapshot, previous, 10, fetch)
        self.assertEqual(summary["refresh_due"], 1)
        self.assertEqual(summary["refresh_attempted"], 1)
        self.assertEqual(updated["catalog_profiles"]["antiga"]["rating"], 3.5)
        self.assertEqual(updated["catalog_profiles"]["antiga"]["status"], "matched")

    def test_prunes_absent_old_keeps_recent(self):
        snapshot = {"dict": {"company": ["Atual"]}, "jobs": {"cmp": [0]}}
        previous = {
            "sumiu antiga": {"company_names": ["Sumiu Antiga"], "rating": 4.0,
                             "last_seen_date": "2026-08-01"},
            "sumiu recente": {"company_names": ["Sumiu Recente"], "rating": 4.0,
                              "last_seen_date": "2026-12-01"},
        }
        def fetch(profile, **kwargs):
            return {"rating": 4.0, "review_count": 9, "source": "omkar"}
        updated, summary = self._run(snapshot, previous, 5, fetch)
        self.assertNotIn("sumiu antiga", updated["catalog_profiles"])
        self.assertIn("sumiu recente", updated["catalog_profiles"])
        self.assertEqual(summary["pruned"], 1)

    def test_distinct_names_are_not_grouped_and_jobs_are_counted(self):
        snapshot = {"dict": {"company": ["Empresa Ltda", "Empresa", "Empresa - slogan bom"]},
                    "jobs": {"cmp": [0, 0, 1, 2, 2, 2]}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.2, "review_count": 11, "source": "omkar"}
        updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertCountEqual(calls, ["Empresa", "Empresa Ltda", "Empresa - slogan bom"])
        self.assertEqual(summary["discovered"], 3)
        self.assertNotIn("Empresa Ltda", updated["catalog_profiles"]["empresa"]["company_names"])
        self.assertEqual(summary["coverage"]["jobs_total"], 6)
        self.assertEqual(summary["coverage"]["jobs_with_rating"], 6)

    def test_coverage_metrics_by_company_jobs_and_reason(self):
        snapshot = {"dict": {"company": ["Com Nota", "Sem Perfil", "Página de Carreira"]},
                    "jobs": {"cmp": [0, 0, 0, 1, 2]}}
        previous = {
            "com nota": {"company_names": ["Com Nota"], "rating": 4.0,
                         "checked_at": "2026-12-10", "status": "matched"},
            "sem perfil": {**entry("Sem Perfil", "2026-12-01"),
                           "failure_reason": "no_exact_profile",
                           "next_attempt_date": "2027-01-30"},
        }
        def fetch(profile, **kwargs):
            raise AssertionError("não deveria consultar")
        _updated, summary = self._run(snapshot, previous, 10, fetch)
        coverage = summary["coverage"]
        self.assertEqual(coverage["companies_with_rating"], 1)
        self.assertEqual(coverage["jobs_with_rating"], 3)
        self.assertEqual(coverage["jobs_coverage_pct"], 60.0)
        self.assertEqual(coverage["absence_by_reason"]["no_exact_profile"], 1)
        self.assertEqual(coverage["absence_by_reason"]["invalid_company_name"], 1)

    def test_canonical_profiles_count_in_coverage_and_present_cache_is_not_pruned(self):
        snapshot = {"dict": {"company": ["Canônica", "Outra"]}, "jobs": {"cmp": [0, 0, 1]}}
        previous = {"profiles": {"canonical": {"company_names": ["Canônica"], "rating": 4.3}},
                    "catalog_profiles": {"canonica": {"company_names": ["Canônica"], "rating": 3.0,
                                                       "last_seen_date": "2020-01-01"}}}
        with patch.dict(os.environ, NO_BROWSERLESS):
            updated, summary = glassdoor.update_catalog_cache(
                snapshot, previous, now=datetime(2026, 12, 12), batch_size=5,
                fetcher=lambda *_a, **_kw: {"rating": 4.0}, sleeper=lambda _s: None, profile_delay=0)
        self.assertIn("canonica", updated["catalog_profiles"])
        self.assertEqual(summary["coverage"]["companies_total"], 2)
        self.assertEqual(summary["coverage"]["companies_with_rating"], 2)
        self.assertEqual(summary["coverage"]["jobs_total"], 3)
        self.assertEqual(summary["coverage"]["jobs_with_rating"], 3)

    def test_consecutive_outages_pause_probe_then_stop(self):
        names = [f"Empresa {i}" for i in range(8)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(8))}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            if len(calls) == 1:
                return {"rating": 4.0}
            raise RuntimeError("connection refused")
        updated, summary = self._run(snapshot, {}, 10, fetch)
        # 1 sucesso + 5 quedas disparam pausa/sondagem; as 2 restantes são
        # sondadas e, sem recuperação, o lote encerra por indisponibilidade.
        self.assertEqual(len(calls), 8)
        self.assertTrue(summary["omkar_unavailable_stop"])
        self.assertTrue(summary["consecutive_failures_stop"])
        self.assertEqual(summary["stop_reason"], "systemic_outage")
        self.assertEqual(summary["queued"], 0)
        marked = [e for e in updated["catalog_profiles"].values()
                  if e.get("failure_reason") == "provider_unavailable"]
        self.assertEqual(len(marked), 7)
        self.assertTrue(all(e["next_attempt_date"] == "2026-12-12" for e in marked))

    def test_systemic_failures_probe_then_stop_batch(self):
        names = [f"Empresa {i}" for i in range(7)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(7))}}
        def fetch(_profile, **_kwargs):
            raise TimeoutError("timed out")
        _updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertEqual(summary["attempted"], 7)
        self.assertTrue(summary["consecutive_failures_stop"])
        self.assertEqual(summary["queued"], 0)

    def test_legacy_aliases_are_removed_even_for_absent_entries(self):
        snapshot = {"dict": {"company": ["Empresa"]}, "jobs": {"cmp": [0]}}
        old = {"empresa": {"company_names": ["Empresa", "Empresa Ltda"], "rating": 4.0,
                           "checked_at": "2026-12-11"},
               "outra": {"company_names": ["Outra", "Outra - filial"], "rating": 3.0,
                         "last_seen_date": "2026-12-11"}}
        updated, _ = self._run(snapshot, old, 10, lambda *_a, **_k: None)
        index = glassdoor.build_snapshot_index(updated)
        self.assertNotIn(glassdoor.company_key("Empresa Ltda"), index)
        self.assertNotIn(glassdoor.company_key("Outra - filial"), index)
        self.assertIn("empresa", index)

    def test_reduced_query_does_not_approve_reduced_name(self):
        snapshot = {"dict": {"company": ["Empresa Ltda"]}, "jobs": {"cmp": [0]}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            if len(calls) == 1:
                raise glassdoor.ProfileDataUnavailable("sem nota")
            return glassdoor.parse_omkar_company_ratings(
                {"company": {"name": "Empresa"}, "ratings": {"overall": 4.5},
                 "reviews_count": 9}, profile)
        updated, summary = self._run(snapshot, {}, 5, fetch)
        self.assertEqual(calls, ["Empresa Ltda", "Empresa"])
        self.assertIsNone(updated["catalog_profiles"]["empresa ltda"]["rating"])
        self.assertEqual(summary["succeeded"], 0)

    def test_reduced_query_with_real_parser_accepts_original_name(self):
        import json
        import urllib.parse
        import glassdoor_profiles
        snapshot = {"dict": {"company": ["Empresa Ltda"]}, "jobs": {"cmp": [0]}}
        queries = []
        class Response:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return json.dumps(self.body).encode()
        def opener(request, timeout):
            name = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)["company"][0]
            queries.append(name)
            rating = None if len(queries) == 1 else 4.5
            return Response({"company": {"name": "Empresa Ltda"},
                             "ratings": {"overall": rating}, "reviews_count": 9})
        def fetch(profile, **_kwargs):
            return glassdoor_profiles.fetch_omkar_profile(profile, endpoint="http://127.0.0.1:18081", opener=opener)
        updated, summary = self._run(snapshot, {}, 5, fetch)
        self.assertEqual(queries, ["Empresa Ltda", "Empresa"])
        self.assertEqual(updated["catalog_profiles"]["empresa ltda"]["rating"], 4.5)
        self.assertEqual(summary["suffix_retry_succeeded"], 1)

    def test_reduced_query_without_identity_evidence_is_rejected(self):
        snapshot = {"dict": {"company": ["Empresa Ltda"]}, "jobs": {"cmp": [0]}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": None} if len(calls) == 1 else {"rating": 4.5}
        updated, summary = self._run(snapshot, {}, 5, fetch)
        self.assertEqual(calls, ["Empresa Ltda", "Empresa"])
        self.assertIsNone(updated["catalog_profiles"]["empresa ltda"]["rating"])
        self.assertEqual(summary["succeeded"], 0)

    def test_reduced_query_accepts_previously_verified_id(self):
        snapshot = {"dict": {"company": ["Empresa Ltda"]}, "jobs": {"cmp": [0]}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": None} if len(calls) == 1 else {"rating": 4.5, "glassdoor_id": 123}
        previous = {"empresa ltda": {"company_names": ["Empresa Ltda"], "glassdoor_id": 123}}
        updated, summary = self._run(snapshot, previous, 5, fetch)
        self.assertEqual(updated["catalog_profiles"]["empresa ltda"]["rating"], 4.5)
        self.assertEqual(summary["suffix_retry_succeeded"], 1)

    def test_non_systemic_result_resets_systemic_failure_streak(self):
        names = [f"Empresa {i}" for i in range(10)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(10))}}
        calls = []
        def fetch(_profile, **_kwargs):
            calls.append(1)
            if len(calls) == 5:
                raise glassdoor.ProfileDataUnavailable("sem nota")
            raise TimeoutError("timed out")
        _updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertEqual(summary["attempted"], 10)
        self.assertTrue(summary["consecutive_failures_stop"])

    def test_expected_missing_profiles_do_not_trip_breaker(self):
        names = [f"Empresa {i}" for i in range(7)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(7))}}
        def fetch(_profile, **_kwargs):
            raise glassdoor.ProfileDataUnavailable("sem nota")
        _updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertEqual(summary["attempted"], 7)
        self.assertFalse(summary["consecutive_failures_stop"])

    def test_missing_resolution_does_not_trip_breaker(self):
        names = [f"Empresa {i}" for i in range(7)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(7))}}
        with patch.dict(os.environ, NO_BROWSERLESS):
            _updated, summary = glassdoor.update_catalog_cache(
                snapshot, {"profiles": {}, "catalog_profiles": {}},
                now=datetime(2026, 12, 12), batch_size=10, resolver=lambda _name: [],
                sleeper=lambda _s: None, profile_delay=0)
        self.assertEqual(summary["attempted"], 7)
        self.assertFalse(summary["consecutive_failures_stop"])

    def test_rate_limited_stops_batch(self):
        snapshot = {"dict": {"company": ["Aaa", "Bbb"]}, "jobs": {"cmp": [0, 1]}}
        calls = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            raise RuntimeError("HTTP 429 too many requests")
        _updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertEqual(len(calls), 1)
        self.assertTrue(summary["rate_limited_stop"])
        self.assertEqual(summary["queued"], 1)

    def test_pause_and_probe_resumes_when_provider_returns(self):
        names = [f"Empresa {i}" for i in range(9)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(9))}}
        calls = []
        delays = []
        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            if len(calls) <= 5:
                raise TimeoutError("timed out")
            return {"rating": 4.0, "review_count": 9, "source": "omkar"}
        updated, summary = self._run(
            snapshot, {}, 800, fetch, sleeper=delays.append)
        self.assertEqual(summary["attempted"], 9)
        self.assertEqual(summary["succeeded"], 4)
        self.assertEqual(summary["systemic_pauses"], 1)
        self.assertEqual(summary["systemic_probes"], 1)
        self.assertEqual(summary["systemic_probe_recoveries"], 1)
        self.assertFalse(summary["consecutive_failures_stop"])
        self.assertEqual(summary["stop_reason"], "completed")
        self.assertIn(30.0, delays)
        # Atingidas na indisponibilidade transitória voltam na próxima
        # execução (TTL 0), sem o TTL de 3 dias do erro isolado.
        marked = [e for e in updated["catalog_profiles"].values()
                  if e.get("failure_reason") == "provider_unavailable"]
        self.assertEqual(len(marked), 5)
        self.assertTrue(all(e["next_attempt_date"] == "2026-12-12" for e in marked))
        coverage = summary["coverage"]
        self.assertEqual(coverage["batch_size_requested"], 800)
        self.assertEqual(coverage["batch_size"], 800)
        self.assertEqual(coverage["stop_reason"], "completed")
        self.assertEqual(coverage["systemic_probe_recoveries"], 1)
        self.assertGreaterEqual(coverage["duration_seconds"], 0)

    def test_probes_exhausted_stop_with_backoff_and_short_ttl(self):
        names = [f"Empresa {i}" for i in range(12)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(12))}}
        delays = []
        def fetch(_profile, **_kwargs):
            raise TimeoutError("timed out")
        updated, summary = self._run(
            snapshot, {}, 800, fetch, sleeper=delays.append)
        # 5 da sequência + 3 sondagens; o restante fica na fila.
        self.assertEqual(summary["attempted"], 8)
        self.assertEqual(summary["queued"], 4)
        self.assertEqual(summary["systemic_pauses"], 3)
        self.assertEqual(summary["systemic_probes"], 3)
        self.assertEqual(summary["systemic_probe_recoveries"], 0)
        self.assertEqual(delays, [30.0, 60.0, 120.0])
        self.assertTrue(summary["consecutive_failures_stop"])
        self.assertEqual(summary["stop_reason"], "systemic_outage")
        self.assertEqual(summary["consecutive_failures_final"], 8)
        self.assertEqual(summary["consecutive_failure_reason"], "network_error")
        marked = [e for e in updated["catalog_profiles"].values()
                  if e.get("failure_reason") == "provider_unavailable"]
        self.assertEqual(len(marked), 8)
        self.assertTrue(all(e["next_attempt_date"] == "2026-12-12" for e in marked))
        coverage = summary["coverage"]
        self.assertEqual(coverage["batch_size_requested"], 800)
        self.assertTrue(coverage["consecutive_failures_stop"])
        self.assertFalse(coverage["time_budget_exhausted"])
        self.assertFalse(coverage["rate_limited_stop"])

    def test_generic_errors_do_not_trip_systemic_breaker(self):
        self.assertEqual(
            glassdoor_catalog.classify_failure(ValueError("payload inválido")),
            "unexpected_error")
        self.assertEqual(
            glassdoor_catalog.classify_failure(RuntimeError("parser quebrou")),
            "unexpected_error")
        self.assertEqual(
            glassdoor_catalog.classify_failure(
                glassdoor.GlassdoorConfigurationError("BROWSERLESS_TOKEN ausente")),
            "unexpected_error")
        self.assertEqual(
            glassdoor_catalog.classify_failure(TimeoutError("timed out")),
            "network_error")
        self.assertEqual(
            glassdoor_catalog.classify_failure(ConnectionError("connection reset")),
            "network_error")
        names = [f"Empresa {i}" for i in range(7)]
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(7))}}
        def fetch(_profile, **_kwargs):
            raise RuntimeError("parser quebrou")
        updated, summary = self._run(snapshot, {}, 10, fetch)
        self.assertEqual(summary["attempted"], 7)
        self.assertFalse(summary["consecutive_failures_stop"])
        self.assertEqual(summary["systemic_pauses"], 0)
        reasons = {e.get("failure_reason")
                   for e in updated["catalog_profiles"].values()}
        self.assertEqual(reasons, {"unexpected_error"})
        next_dates = {e.get("next_attempt_date")
                      for e in updated["catalog_profiles"].values()}
        self.assertEqual(next_dates, {"2026-12-19"})

    def test_write_cache_also_writes_small_coverage_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "glassdoor_cache.json"
            glassdoor.write_cache(cache_path, {
                "generated_at": "2026-12-12T00:00:00+00:00",
                "profiles": {},
                "catalog_profiles": {},
                "coverage": {"companies_with_rating": 4804, "stop_reason": "completed"},
            })
            coverage_path = Path(tmp) / "glassdoor_coverage.json"
            self.assertTrue(coverage_path.exists())
            payload = json.loads(coverage_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["companies_with_rating"], 4804)
            self.assertEqual(payload["stop_reason"], "completed")


class AntiHomonymAndFallbackTests(unittest.TestCase):
    def test_parse_omkar_rejects_other_country_id_mismatch_and_zero_reviews(self):
        profile = {"company_names": ["Empresa Teste"],
                   "url": "https://www.glassdoor.com.br/Overview/Working-at-Empresa-Teste-EI_IE123.htm"}
        for body in (
            {"company": {"id": 123, "name": "Empresa Teste", "country": "US"},
             "ratings": {"overall": 4.0}, "reviews_count": 10},
            {"company": {"id": 999, "name": "Empresa Teste"},
             "ratings": {"overall": 4.0}, "reviews_count": 10},
            {"company": {"id": 123, "name": "Empresa Teste"},
             "ratings": {"overall": 4.0}, "reviews_count": 0},
        ):
            with self.subTest(body=body):
                with self.assertRaises(glassdoor.ProfileDataUnavailable):
                    glassdoor.parse_omkar_company_ratings(body, profile)

    def test_omkar_retry_transient_then_success(self):
        import json as _json
        import urllib.error as _err
        attempts = []
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_a): return False
            def read(self, _limit):
                return _json.dumps({"company": {"name": "Empresa Teste"},
                                    "ratings": {"overall": 4.6},
                                    "reviews_count": 17}).encode()
        def opener(request, timeout):
            attempts.append(request.full_url)
            if len(attempts) == 1:
                raise _err.HTTPError(request.full_url, 503, "temporário", {}, None)
            return Response()
        env = {"OMKAR_GLASSDOOR_ENABLED": "true",
               "OMKAR_GLASSDOOR_ENDPOINT": "http://127.0.0.1:18081",
               "BROWSERLESS_GLASSDOOR_ENABLED": "false"}
        with patch.dict(os.environ, env):
            result = glassdoor.fetch_profile(
                {"company_names": ["Empresa Teste"]}, retries=2, backoff=0,
                sleeper=lambda _s: None, opener=opener)
        self.assertEqual(result["rating"], 4.6)
        self.assertEqual(len(attempts), 2)



class RecruiterAndSloganNameTests(unittest.TestCase):
    def test_cached_recruiter_ratings_are_not_published(self):
        names = ["BM Vagas", "Vagas Consultoria", "Efficace Pessoas & Negócios", "Grupo PMZ"]
        snapshot = {"count": 4, "dict": {"company": names}, "jobs": {"cmp": [0, 1, 2, 3]}}
        for section in ("profiles", "catalog_profiles"):
            for rating, column in (("rating", "gdr"), ("hasdata_rating", "gfr")):
                with self.subTest(section=section, rating=rating):
                    cache = {section: {name: {"company_names": [name], rating: 4.5}
                                       for name in names}}
                    enriched, matched = glassdoor.enrich_snapshot(snapshot, cache)
                    self.assertEqual(enriched["jobs"][column], [None, None, None, 4.5])
                    self.assertEqual(matched, 1)

    def test_verified_recruiters_never_consume_queries(self):
        for name in ("BM Vagas", "Vagas Consultoria",
                     "Efficace Pessoas & Negócios"):
            with self.subTest(name=name):
                self.assertTrue(glassdoor_catalog.invalid_company_name(name))

    def test_recruiter_cache_does_not_inflate_coverage(self):
        metrics = glassdoor_catalog._coverage_metrics([
            {"key": "bm vagas", "entry": {"rating": 4.5}, "job_count": 10},
            {"key": "grupo pmz", "entry": {"rating": 3.0}, "job_count": 2},
        ])
        self.assertEqual(metrics["jobs_with_rating"], 2)
        self.assertEqual(metrics["companies_with_rating"], 1)

    def test_board_slogans_are_invalid(self):
        for name in ("Junte-se a Nós!", "Colégio GGE: Junte-se a Nós!",
                     "Atacadão Dia a Dia - Faça parte do nosso time",
                     "Empregos no Grupo PMZ: Junte-se a Nossa Equipe!"):
            with self.subTest(name=name):
                self.assertTrue(glassdoor_catalog.invalid_company_name(name))

    def test_clean_names_stay_valid(self):
        for name in ("Colégio GGE", "Grupo PMZ", "Atacadão Dia a Dia",
                     "Grupo Cobra Brasil"):
            with self.subTest(name=name):
                self.assertFalse(glassdoor_catalog.invalid_company_name(name))


class CatalogThroughputDefaultsTests(unittest.TestCase):
    """Vazão do lote diário: padrões e quota de reconsulta (sem rede)."""

    def test_default_batch_is_800_within_time_budget(self):
        self.assertEqual(glassdoor_common.DEFAULT_CATALOG_BATCH_SIZE, 800)
        self.assertLessEqual(
            glassdoor_common.DEFAULT_CATALOG_BATCH_SIZE,
            glassdoor_common.MAX_CATALOG_BATCH_SIZE,
        )
        # 20m25s medidos para 800 + ciclo de sondagem (30+60+120s) cabem no
        # orçamento de 25 min, com folga para o timeout de 45 min do workflow.
        measured_800_seconds = 20 * 60 + 25
        probe_cycle_seconds = 30 + 60 + 120
        self.assertLess(
            measured_800_seconds + probe_cycle_seconds,
            glassdoor_common.DEFAULT_CATALOG_TIME_BUDGET_SECONDS,
        )
        self.assertLess(
            glassdoor_common.DEFAULT_CATALOG_TIME_BUDGET_SECONDS, 45 * 60)

    def test_refresh_quota_is_quarter_of_batch(self):
        self.assertEqual(glassdoor_common.CATALOG_REFRESH_QUOTA_DIVISOR, 4)
        # Com as duas filas cheias, 200 reconsultas e 600 descobertas.
        self.assertEqual(800 // glassdoor_common.CATALOG_REFRESH_QUOTA_DIVISOR, 200)

    def test_refresh_reservation_and_unused_capacity(self):
        for new, old, expected in ((800, 400, 200), (1, 800, 799), (800, 1, 1)):
            with self.subTest(new=new, old=old):
                self._check_default_batch(new, old, expected)

    def _check_default_batch(self, new, old, expected):
        new_names = [f"Nova {i}" for i in range(new)]
        old_names = [f"Antiga {i}" for i in range(old)]
        names = new_names + old_names
        snapshot = {"dict": {"company": names}, "jobs": {"cmp": list(range(len(names)))}}
        previous = {
            glassdoor.company_key(name): {
                "company_names": [name], "rating": 3.5, "review_count": 40,
                "checked_at": "2026-10-01", "last_attempted_date": "2026-10-01",
                "status": "matched",
            }
            for name in old_names
        }
        calls = []

        def fetch(profile, **kwargs):
            calls.append(profile["scraper_company"])
            return {"rating": 4.0, "review_count": 9, "source": "omkar"}

        with patch.dict(os.environ, NO_BROWSERLESS), \
             patch.object(glassdoor_catalog, "fetch_profile", fetch):
            _updated, summary = glassdoor.update_catalog_cache(
                snapshot,
                {"schema_version": 1, "profiles": {}, "catalog_profiles": previous},
                now=datetime(2026, 12, 29), fetcher=fetch,
                sleeper=lambda _s: None, profile_delay=0,
            )
        self.assertEqual(summary["attempted"], 800)
        self.assertEqual(summary["refresh_due"], old)
        self.assertEqual(summary["refresh_attempted"], expected)
        self.assertEqual(len(set(calls)), 800)
        self.assertEqual(len(set(calls).intersection(old_names)), expected)
        self.assertEqual(len(set(calls).intersection(new_names)), 800 - expected)


if __name__ == "__main__":
    unittest.main()
