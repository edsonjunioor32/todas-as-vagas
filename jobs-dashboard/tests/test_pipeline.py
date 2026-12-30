# -*- coding: utf-8 -*-
import inspect
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
from datetime import date
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import pipeline  # noqa: E402
import snapshot_contract  # noqa: E402
import storage  # noqa: E402
from sources import ats_boards, infojobs, nerdin, smartrecruiters_brazil, solides  # noqa: E402
from discover_greenhouse_br import is_brazilian  # noqa: E402


def sample_job(source, native_id, *, work_model="", city="São Paulo", country="BR"):
    return {
        "source": source,
        "native_id": native_id,
        "title": f"Vaga {native_id}",
        "company": "Empresa",
        "url": f"https://example.com/{native_id}",
        "work_model": work_model,
        "city": city,
        "state": "SP",
        "country": country,
        "market": "BR",
        "skills": [],
        "contract_types": [],
    }


class CollectionTests(unittest.TestCase):
    def test_greenhouse_health_is_read_from_source_metrics(self):
        health = {"boards": {"ilia": {"status": "ok", "uids": ["greenhouse:1"]}}}

        self.assertEqual(
            pipeline.greenhouse_health_from_metrics(
                [
                    {"name": "gupy", "health": None},
                    {"name": "greenhouse", "health": health},
                ]
            ),
            health,
        )
        self.assertIsNone(pipeline.greenhouse_health_from_metrics([]))

    def test_empty_response_policy_covers_registry_except_explicit_empty_feeds(self):
        registry_sources = {name for name, _fetch in pipeline.REGISTRY}
        allow_empty = {
            "fiotec", "saleco", "providerit", "beq", "emphasys", "mootit",
            "slmandic", "frigelar", "grupokyly", "ctdoagro", "grupolagoa",
            "lncarreira", "rhvital", "grupobembarato", "faisrh",
            "excelenciarh", "grandy", "agiliza", "slmandic.slmandichospitais",
            "harpiait",
            "adaptworks", "adere", "agroconsult", "atenajobs", "exedconsulting",
            "finchsolucoes", "gruposynoro", "huntrh", "ibptech",
            "incluperecursoshumanos", "lince", "llcrewing", "lp2consultoria",
            "macedoerocha", "mperfetto", "projeart", "rumosolucoes", "stautrh",
            "superhar", "wayon",
            "grupoultra", "imec", "pro7", "grupoguiarh", "onthejobrh",
            "hiring", "handsrh", "rcsoftware", "comecarh", "eneva", "sow",
            "pinheirosupermercado", "wkrecursoshumanos", "holden",
            "grupodombosco", "grupoconeleste", "damyller", "vortigodigital",
            "lepusrecrutamentoeselecaoti", "ctfmgacc",
            "carreirassolareviva", "clin", "gcb",
            "mdcnossostalentos",
            "genesys", "fico", "transocean-brazil", "workday-fiserv",
            "houlihan-lokey", "spectris-pms", "trafigura", "fis", "goto",
            "expanscience",
            # Workday 1-2 vagas BR da reenumeração de 2026-12-29.
            "qiagen", "resmed", "tate-and-lyle", "dow", "elementis",
            "arxada", "csg", "volaris-group", "wri-brasil", "elekta",
            "expedia-group",
            "americantowerbrazil", "ihg", "hoya", "convergint",
            "elerarenovaveis",
            "ericsson", "morganstanley", "paypal", "amdocs",
            "britishcouncil", "infineon", "nvidia",
            "sunco-lighting", "caliza", "wingz", "argyle", "rallyware",
            "well-done-chemical", "ip-house",
            # Vazios legítimos confirmados ao vivo em 2026-12-12.
            "arcorbrasil", "bancooriginal", "entera", "indiq", "overlabs",
            "rhville", "voerh",
            "zeitview", "vida-shoes", "edclub",
            # Fiserv Phenom: zero BR confirmado pela agregação da faceta
            # em 2026-12-28 (Brazil: 0), coletor com orçamento de páginas.
            "fiserv",
            # Benway agregado pelo sitemap: zero após frescor/filtros
            # com sitemap íntegro é vazio legítimo (2026-12-29).
            "benway",
        }

        self.assertEqual(
            pipeline.NONEMPTY_SOURCES,
            (registry_sources - allow_empty) | pipeline.PAUSED_SOURCES,
        )
        self.assertTrue(allow_empty <= registry_sources)
        self.assertEqual(
            pipeline.PAUSED_SOURCES,
            frozenset({"azify", "assefaz", "cprocco", "atitude", "docusign"})
            | pipeline.QUARANTINED_DEAD_BOARDS,
        )
        self.assertEqual(
            pipeline.ALLOW_EMPTY_SOURCES,
            frozenset(allow_empty),
        )

        for name in sorted(registry_sources):
            with self.subTest(source=name):
                result = pipeline._collect_source(0, name, lambda: [])
                if name in allow_empty:
                    self.assertEqual(result["error"], "")
                else:
                    self.assertIn("returned zero vacancies", result["error"])

    def test_parallel_collection_preserves_registry_order_and_isolates_failure(self):
        def fetch(source, delay=0.02):
            time.sleep(delay)
            return [sample_job(source, "1")]

        def fail():
            raise RuntimeError("portal indisponível")

        registry = [
            ("first", lambda: fetch("first")),
            ("broken", fail),
            ("last", lambda: fetch("last")),
        ]
        with patch.dict(os.environ, {"JOBS_SOURCE_WORKERS": "3"}):
            rows, failed, metrics = pipeline.collect(registry)

        self.assertEqual([row["source"] for row in rows], ["first", "last"])
        self.assertEqual(failed, ["broken"])
        self.assertEqual([item["name"] for item in metrics], ["first", "broken", "last"])

    def test_partial_source_failure_keeps_rows_and_marks_source_failed(self):
        health = {
            "boards": {
                "ilia": {"status": "ok", "uids": ["greenhouse:1"]},
                "broken": {"status": "failed", "uids": []},
            },
            "failed_boards": ["broken"],
            "complete": False,
        }

        def partial_failure():
            raise ats_boards.GreenhouseCollectionError(
                "1 Greenhouse board failed",
                rows=[sample_job("greenhouse", "1")],
                failed_boards=["example"],
                board_health=health,
            )

        rows, failed, metrics = pipeline.collect([("greenhouse", partial_failure)])

        self.assertEqual([row["native_id"] for row in rows], ["1"])
        self.assertEqual(failed, ["greenhouse"])
        self.assertEqual(metrics[0]["status"], "falha")
        self.assertEqual(metrics[0]["health"], health)

    def test_greenhouse_404_board_is_retired_without_failing_the_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary) / "greenhouse.json"
            catalog.write_text(
                json.dumps({"companies": [{"board": "retired-board"}]}),
                encoding="utf-8",
            )

            def not_found(*_args, **_kwargs):
                raise urllib.error.HTTPError(
                    "https://boards-api.greenhouse.io/v1/boards/retired-board/jobs",
                    404,
                    "not found",
                    {},
                    None,
                )

            with patch.object(ats_boards, "GREENHOUSE_BR_CATALOG", catalog), \
                    patch.dict(ats_boards.REQUIRED_GREENHOUSE_BOARDS, {}, clear=True), \
                    patch.dict(ats_boards.MONITORED_GREENHOUSE_BOARDS, {}, clear=True), \
                    patch.object(ats_boards, "get_json", side_effect=not_found):
                result = ats_boards.fetch_greenhouse()

            self.assertEqual(result, [])
            self.assertEqual(
                result.greenhouse_health["boards"]["retired-board"]["status"],
                "retired",
            )
            self.assertEqual(result.greenhouse_health["failed_boards"], [])

    def test_greenhouse_incomplete_meta_is_reported_as_board_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary) / "greenhouse.json"
            catalog.write_text(
                json.dumps({"companies": [{"board": "partial-board"}]}),
                encoding="utf-8",
            )

            with patch.object(ats_boards, "GREENHOUSE_BR_CATALOG", catalog), \
                    patch.dict(ats_boards.REQUIRED_GREENHOUSE_BOARDS, {}, clear=True), \
                    patch.dict(ats_boards.MONITORED_GREENHOUSE_BOARDS, {}, clear=True), \
                    patch.object(
                        ats_boards,
                        "get_json",
                        return_value={"jobs": [], "meta": {"total": 1}},
                    ):
                with self.assertRaises(ats_boards.GreenhouseCollectionError) as context:
                    ats_boards.fetch_greenhouse()

            self.assertEqual(
                context.exception.greenhouse_health["boards"]["partial-board"]["status"],
                "failed",
            )

    def test_smartrecruiters_partial_keeps_rows_health_and_marks_failed(self):
        health = {
            "companies": {
                "Accor": {"status": "complete", "rows": 1},
                "Broken": {"status": "incomplete", "rows": 0},
            },
            "complete": False,
            "seed_candidates": [["Accor", 1]],
            "incomplete_companies": ["Broken"],
        }

        def partial():
            raise smartrecruiters_brazil.SmartRecruitersPartialError(
                "parcial",
                rows=[sample_job("smartrecruiters_brazil", "1")],
                health=health,
            )

        rows, failed, metrics = pipeline.collect(
            [("smartrecruiters_brazil", partial)]
        )
        self.assertEqual([row["native_id"] for row in rows], ["1"])
        # Partial is failure, never success: previous rows are preserved
        # by the failed-source policy instead of being replaced.
        self.assertEqual(failed, ["smartrecruiters_brazil"])
        self.assertEqual(
            pipeline.smartrecruiters_health_from_metrics(metrics), health
        )
        self.assertIn(
            "smartrecruiters_brazil",
            pipeline.sources_to_preserve(failed),
        )

    def test_seed_persisted_only_via_pipeline_helper_after_storage(self):
        health = {"seed_candidates": [["Accor", 1]]}
        metrics = [{"name": "smartrecruiters_brazil", "health": health}]
        with patch.object(
            smartrecruiters_brazil, "persist_seed_candidates",
            return_value=1,
        ) as persist:
            self.assertEqual(pipeline.persist_smartrecruiters_seed(metrics), 1)
        persist.assert_called_once_with(health)
        with patch.object(
            smartrecruiters_brazil, "persist_seed_candidates"
        ) as persist:
            self.assertEqual(pipeline.persist_smartrecruiters_seed([]), 0)
        persist.assert_not_called()

    def test_dry_run_collection_writes_no_checkpoint_state(self):
        registry = [("first", lambda: [sample_job("first", "1")])]
        with tempfile.TemporaryDirectory() as directory:
            rows, failed, _metrics = pipeline.collect(
                registry,
                checkpoint_dir=directory,
                persist_checkpoints=False,
            )
            self.assertEqual([row["source"] for row in rows], ["first"])
            self.assertEqual(failed, [])
            self.assertEqual(list(Path(directory).iterdir()), [])
            # Control: a real run does write the checkpoint.
            pipeline.collect(registry, checkpoint_dir=directory)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_partial_catalog_history_extra_retention_keeps_display_limit(self):
        # Explicit, named extra history retention for partial catalogues.
        self.assertEqual(
            storage.PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS, 30
        )
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            self.addCleanup(conn.close)
            row = sample_job("smartrecruiters_brazil", "previous")
            # Published 10 days before the 2026-06-25 age cutoff for
            # 2026-08-25 (2 months): outside display, inside the extra
            # 30-day history retention.
            row["published_date"] = "2026-06-15"
            storage.upsert(conn, [row], today="2026-08-25")
            output = Path(temporary) / "snapshot.json"
            count, _ = storage.export_snapshot(
                conn, str(output), today="2026-08-25",
                failed_sources=["smartrecruiters_brazil"],
                source_counts={"smartrecruiters_brazil": 1},
            )
            # Display limit unchanged: retained history does not publish.
            self.assertEqual(count, 0)
            self.assertEqual(
                storage.prune(
                    conn, today="2026-08-25",
                    partial_catalog_sources={"smartrecruiters_brazil"},
                ),
                0,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1
            )
            # After the extra window it is pruned even with the marker.
            self.assertEqual(
                storage.prune(
                    conn, today="2026-09-25",
                    partial_catalog_sources={"smartrecruiters_brazil"},
                ),
                1,
            )
            conn.close()

    def test_partial_retention_extends_last_seen_cutoff_only_thirty_days(self):
        with tempfile.TemporaryDirectory() as directory:
            conn = storage.connect(str(Path(directory) / "jobs.db"))
            self.addCleanup(conn.close)
            storage.upsert(conn, [sample_job("smartrecruiters_brazil", "x")],
                           today="2026-08-01")
            # Publication remains within the ordinary age window; last_seen
            # alone crosses the 120-day limit and then the 30-day extension.
            conn.execute("UPDATE jobs SET published_date = ?", ("2026-11-30",))
            conn.commit()
            self.assertEqual(storage.prune(conn, today="2026-12-10",
                partial_catalog_sources={"smartrecruiters_brazil"}), 0)
            self.assertEqual(storage.prune(conn, today="2026-12-30",
                partial_catalog_sources={"smartrecruiters_brazil"}), 1)
            conn.close()

    def test_partial_smartrecruiters_is_not_checkpointed(self):
        health = {"complete": False, "seed_candidates": [["NewCo", 1]]}
        def partial():
            raise smartrecruiters_brazil.SmartRecruitersPartialError(
                "partial", rows=[sample_job("smartrecruiters_brazil", "1")],
                health=health)
        with tempfile.TemporaryDirectory() as directory:
            rows, failed, metrics = pipeline.collect(
                [("smartrecruiters_brazil", partial)], checkpoint_dir=directory)
            self.assertEqual(len(rows), 1)
            self.assertEqual(failed, ["smartrecruiters_brazil"])
            self.assertEqual(metrics[0]["health"], health)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_smartrecruiters_checkpoint_resume_preserves_rows_and_seed_candidates(self):
        health = {"complete": True, "seed_candidates": [["NewCo", 1]]}
        original = sample_job("smartrecruiters_brazil", "new-1")
        original["description"] = "private description"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkpoints = root / "checkpoints"
            seed = root / "seed.json"
            fetch = unittest.mock.Mock(return_value=smartrecruiters_brazil.SmartRecruitersRows(
                [original], health))
            registry = [("smartrecruiters_brazil", fetch)]
            first_rows, first_failed, _ = pipeline.collect(registry, checkpoint_dir=checkpoints)
            self.assertEqual(first_failed, [])
            self.assertFalse(seed.exists())
            self.assertEqual(first_rows[0]["description"], "private description")

            rows, failed, metrics = pipeline.collect(registry, checkpoint_dir=checkpoints)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(failed, [])
            self.assertTrue(metrics[0]["resumed"])
            self.assertEqual(metrics[0]["health"], health)
            self.assertNotIn("description", rows[0])
            conn = storage.connect(str(root / "jobs.db"))
            try:
                storage.upsert(conn, rows, today="2026-12-12")
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
                with patch.object(smartrecruiters_brazil, "SEED_PATH", seed):
                    self.assertEqual(pipeline.persist_smartrecruiters_seed(metrics), 1)
                payload = json.loads(seed.read_text(encoding="utf-8"))
                self.assertEqual(payload["companies"][0]["identifier"], "NewCo")
            finally:
                conn.close()

    def test_failed_gupy_is_not_added_to_sources_to_preserve(self):
        self.assertNotIn("gupy", pipeline.sources_to_preserve(["gupy"]))
        self.assertIn("greenhouse", pipeline.sources_to_preserve(["greenhouse"]))

    def test_malformed_rows_are_isolated_and_degrade_only_their_source(self):
        missing_source = sample_job("ignored", "2")
        missing_source.pop("source")
        missing_source.pop("native_id")
        missing_source.pop("company")
        wrong_source = sample_job("another-source", "3")
        malformed_salary = sample_job("ignored", "4")
        malformed_salary["salary_min"] = {"amount": 1000}

        rows, failed, metrics = pipeline.collect([("expected-source", lambda: [
            sample_job("expected-source", "1"),
            missing_source,
            wrong_source,
            malformed_salary,
        ])])

        self.assertEqual([row["native_id"] for row in rows], ["1", ""])
        self.assertEqual({row["source"] for row in rows}, {"expected-source"})
        self.assertEqual(rows[1]["native_id"], "")
        self.assertEqual(rows[1]["company"], "")
        self.assertEqual(failed, ["expected-source"])
        self.assertEqual(metrics[0]["status"], "falha")
        self.assertEqual(metrics[0]["dropped"], 2)
        with tempfile.TemporaryDirectory() as directory:
            conn = storage.connect(str(Path(directory) / "jobs.db"))
            storage.upsert(conn, rows, today="2026-09-26")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)
            conn.close()

    def test_collection_resumes_completed_sources_and_retries_only_failed_source(self):
        calls = {"first": 0, "broken": 0}

        def first():
            calls["first"] += 1
            return [sample_job("first", "1")]

        def broken_then_ok():
            calls["broken"] += 1
            if calls["broken"] == 1:
                raise RuntimeError("portal indisponível")
            return [sample_job("broken", "1")]

        registry = [("first", first), ("broken", broken_then_ok)]
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"JOBS_SOURCE_WORKERS": "2"}
        ):
            rows, failed, _ = pipeline.collect(registry, checkpoint_dir=directory)
            self.assertEqual([row["source"] for row in rows], ["first"])
            self.assertEqual(failed, ["broken"])

            rows, failed, metrics = pipeline.collect(registry, checkpoint_dir=directory)

        self.assertEqual([row["source"] for row in rows], ["first", "broken"])
        self.assertEqual(failed, [])
        self.assertEqual(calls, {"first": 1, "broken": 2})
        self.assertEqual(
            {item["name"]: item["resumed"] for item in metrics},
            {"first": True, "broken": False},
        )


class GreenhouseLocationTests(unittest.TestCase):
    def test_discovery_does_not_mistake_foreign_state_codes_for_brazil(self):
        def item(location):
            return {"location": {"name": location}}

        self.assertFalse(is_brazilian(item("Boston, MA")))
        self.assertFalse(is_brazilian(item("San Juan, PR")))
        self.assertTrue(is_brazilian(item("São Paulo, SP")))
        self.assertTrue(is_brazilian(item("Brasil")))

    def test_infer_work_models_only_fills_missing_brazilian_values(self):
        rows = [
            sample_job("a", "1", city="Brasil"),
            sample_job("b", "2", city="São Paulo"),
            sample_job("c", "3", work_model="hybrid", city="Recife"),
            sample_job("d", "4", city="", country="US"),
            sample_job("e", "5", city="", country="BR"),
            sample_job("linkedin", "6", city="São Paulo"),
        ]
        self.assertEqual(pipeline.infer_work_models(rows), 2)
        self.assertEqual(rows[0]["work_model"], "remote")
        self.assertEqual(rows[1]["work_model"], "on-site")
        self.assertEqual(rows[2]["work_model"], "hybrid")
        self.assertEqual(rows[3]["work_model"], "")
        self.assertEqual(rows[4]["work_model"], "")
        self.assertEqual(rows[5]["work_model"], "")

    def test_future_publication_dates_are_cleared_without_dropping_rows(self):
        rows = [
            sample_job("portal", "future"),
            sample_job("portal", "current"),
        ]
        rows[0]["published_date"] = "2026-10-07T00:00:00+00:00"
        rows[1]["published_date"] = "2026-09-24"

        corrected = pipeline.sanitize_future_publication_dates(
            rows, today="2026-09-24"
        )

        self.assertEqual(corrected, {"portal": 1})
        self.assertEqual(rows[0]["published_date"], "")
        self.assertEqual(rows[1]["published_date"], "2026-09-24")

    def test_senior_global_market_is_normalized_to_brazil(self):
        rows = [
            sample_job("senior", "1", city="São Paulo"),
            sample_job("other", "2", city="São Paulo"),
        ]
        rows[0]["market"] = "Global"
        rows[1]["market"] = "Global"

        pipeline.normalize_market(rows)

        self.assertEqual(rows[0]["market"], "BR")
        self.assertEqual(rows[1]["market"], "Global")


class PublicationWindowTests(unittest.TestCase):
    def test_feed_cutoff_uses_calendar_months_and_clamps_day(self):
        for today, expected in [("2026-08-31", "2026-02-28"),
                                ("2024-08-31", "2024-02-29"),
                                ("2026-01-31", "2025-07-31")]:
            with self.subTest(today=today):
                self.assertEqual(storage.active_feed_cutoff(today), expected)

    def test_active_feed_has_six_month_ceiling(self):
        rows = []
        for source, native_id, published in [
            ("dbccompany", "boundary", "2026-02-25"),
            ("dbccompany", "old", "2026-02-24"),
            ("other", "general-old", "2026-06-24"),
            ("other", "general-boundary", "2026-06-25"),
        ]:
            row = sample_job(source, native_id)
            row["published_date"] = published
            rows.append(row)
        kept, dropped = pipeline.discard_old_publications(
            rows, "2026-06-25", today="2026-08-25"
        )
        self.assertEqual([row["native_id"] for row in kept], ["boundary", "general-boundary"])
        self.assertEqual(dropped, 2)

    def test_extended_window_applies_from_friday_through_monday(self):
        for value in ("2026-08-28", "2026-08-29", "2026-08-30", "2026-08-31"):
            self.assertEqual(storage.publication_max_age_days(value), 63)
        self.assertIsNone(storage.publication_max_age_days("2026-08-25"))

    def test_cutoff_uses_effective_weekday_window(self):
        self.assertEqual(
            storage.publication_cutoff("2026-08-31", max_age_months=2),
            "2026-06-29",
        )

    def test_gupy_requires_recent_publication_even_with_future_application_deadline(self):
        recent = sample_job("gupy", "recent")
        recent["published_date"] = "2026-08-02"
        recent["expires_date"] = "2026-12-31"
        recent["source_status"] = "published"
        recent["source_type"] = "vacancy_type_effective"
        recent["source_publication_type"] = "external"
        mcp_recent = sample_job("gupy", "mcp-recent")
        mcp_recent["published_date"] = "2026-08-02"
        mcp_recent["expires_date"] = "2026-12-31"
        mcp_recent["source_status"] = "public_search"
        mcp_recent["source_type"] = "vacancy_type_effective"
        mcp_recent["source_publication_type"] = "candidate_mcp"
        stale = sample_job("gupy", "stale")
        stale["published_date"] = "2026-08-01"
        stale["expires_date"] = "2026-12-31"
        missing_date = sample_job("gupy", "unknown-date")
        missing_date["expires_date"] = "2026-12-31"

        kept, dropped = pipeline.discard_old_publications(
            [recent, mcp_recent, stale, missing_date],
            cutoff="2026-07-31",
            today="2026-10-02",
            max_age_months=2,
        )

        self.assertEqual([row["native_id"] for row in kept], ["recent", "mcp-recent"])
        self.assertEqual(dropped, 2)
        self.assertEqual(
            storage.publication_cutoff("2026-08-25", max_age_months=2),
            "2026-06-25",
        )


class StorageTests(unittest.TestCase):
    def test_benway_reconciles_only_complete_selected_snapshots(self):
        from sources.benway import BenwayPartialError

        a, b = (sample_job("benway", key) for key in ("tenant-a:A", "tenant-b:B"))
        other = sample_job("other", "other")
        with tempfile.TemporaryDirectory() as temporary, contextlib.ExitStack() as stack:
            root = Path(temporary)
            db, output = root / "jobs.db", root / "vagas.json"
            stack.enter_context(patch.multiple(
                pipeline, ROOT=root, DB_PATH=db, JSON_PATH=output, PAUSED_SOURCES=set(),
            ))
            stack.enter_context(patch.dict(os.environ, {pipeline.CHECKPOINT_ENV: ""}))
            stack.enter_context(patch.object(pipeline, "write_actions_summary"))
            stack.enter_context(patch.object(pipeline, "load_glassdoor_cache", return_value=None))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

            def run(day, rows, *, partial=False, sources=""):
                def fetch():
                    if partial:
                        raise BenwayPartialError([{"id": "A"}], rows)
                    return rows

                registry = [("benway", fetch), ("other", lambda: [other])]
                with patch.object(pipeline, "REGISTRY", registry), \
                        patch.object(sys, "argv", ["pipeline.py", "--sources", sources]), \
                        patch.object(storage, "local_today", return_value=date(2026, 12, day)):
                    pipeline.main()
                snapshot = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(snapshot["failed_sources"], ["benway"] if partial else [])
                return set(snapshot["jobs"]["url"]) - {other["url"]}

            both = {a["url"], b["url"]}
            self.assertEqual(run(1, [a, b]), both)
            self.assertEqual(run(2, [], sources="other"), both)
            self.assertEqual(run(2, [b], partial=True), both)
            self.assertEqual(run(2, [b]), {b["url"]})
            with contextlib.closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute(
                    "SELECT last_seen_date FROM jobs WHERE job_uid = ?", ("benway:tenant-a:A",)
                ).fetchone(), ("2026-12-01",))
            self.assertEqual(run(3, [a, b]), both)
            self.assertEqual(run(3, []), set())

    def test_storage_import_does_not_initialize_collectors(self):
        env = dict(os.environ, RIPPLING_CATALOG_WORKERS='invalid', PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run(
            [sys.executable, '-c', "import sys, storage; assert 'sources' not in sys.modules; print(len(storage.RIPPLING_SOURCES))"],
            cwd=str(DASHBOARD), env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(int(result.stdout.strip()), len(storage.RIPPLING_SOURCES))

    def test_storage_rippling_sources_match_collector_seed_and_fallback(self):
        from sources import rippling
        self.assertEqual(storage.RIPPLING_SOURCES, set(rippling.TENANTS))
        self.assertEqual(set(snapshot_contract.load_rippling_tenants(Path('missing-rippling-seed.json'))), set(rippling.FALLBACK_TENANTS))
    def test_rippling_migration_keeps_first_observation_and_boundary(self):
        with tempfile.TemporaryDirectory() as temporary:
            db = str(Path(temporary) / 'jobs.db')
            output = str(Path(temporary) / 'vagas.json')
            conn = storage.connect(db)
            row = sample_job('onerpm', 'migration')
            storage.upsert(conn, [row], today='2026-01-01')
            conn.execute('DROP TABLE rippling_first_seen')
            conn.commit()
            conn.close()
            conn = storage.connect(db)
            self.assertEqual(conn.execute('SELECT first_seen_date FROM rippling_first_seen WHERE job_uid = ?', ('onerpm:migration',)).fetchone(), ('2026-01-01',))
            storage.upsert(conn, [row], today='2026-07-01')
            storage.export_snapshot(conn, output, today='2026-07-01', source_counts={'onerpm': 1})
            self.assertIn(row['url'], json.loads(Path(output).read_text(encoding='utf-8'))['jobs']['url'])
            storage.upsert(conn, [row], today='2026-07-02')
            storage.export_snapshot(conn, output, today='2026-07-02', source_counts={'onerpm': 1})
            self.assertNotIn(row['url'], json.loads(Path(output).read_text(encoding='utf-8'))['jobs']['url'])
            storage.export_snapshot(conn, output, today='2026-07-02', failed_sources=['onerpm'], selected_sources={'other'})
            self.assertNotIn(row['url'], json.loads(Path(output).read_text(encoding='utf-8'))['jobs']['url'])
            conn.close()

    def test_rippling_first_seen_survives_prune_and_six_month_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            db = str(Path(temporary) / 'jobs.db')
            output = str(Path(temporary) / 'vagas.json')
            conn = storage.connect(db)
            rippling_row = sample_job('onerpm', 'rippling-old')
            other_row = sample_job('ordinary-test', 'ordinary-old')
            storage.upsert(conn, [rippling_row, other_row], today='2026-01-01')
            storage.prune(conn, today='2026-03-15', active_feed_sources={'onerpm'})
            storage.upsert(conn, [rippling_row], today='2026-03-15')
            storage.export_snapshot(conn, output, today='2026-03-15', source_counts={'onerpm': 1})
            self.assertIn(rippling_row['url'], json.loads(Path(output).read_text(encoding='utf-8'))['jobs']['url'])
            storage.prune(conn, today='2026-08-01', active_feed_sources=set())
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs WHERE source='onerpm'").fetchone()[0], 0)
            conn.close()
            conn = storage.connect(db)
            storage.upsert(conn, [rippling_row, other_row], today='2026-08-01')
            dates = dict(conn.execute('SELECT source, first_seen_date FROM jobs'))
            self.assertEqual(dates['onerpm'], '2026-01-01')
            self.assertEqual(dates['ordinary-test'], '2026-08-01')
            storage.export_snapshot(conn, output, today='2026-08-01', source_counts={'onerpm': 1, 'ordinary-test': 1})
            urls = json.loads(Path(output).read_text(encoding='utf-8'))['jobs']['url']
            self.assertNotIn(rippling_row['url'], urls)
            self.assertIn(other_row['url'], urls)
            conn.close()

    def test_pipeline_refreshes_old_feed_history_and_exports_cached_job(self):
        for partial in (False, True):
            with self.subTest(partial=partial), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                db_path, output = root / "jobs.db", root / "vagas.json"
                old = sample_job("dbccompany", "old")
                old["published_date"] = "2025-01-01"
                cached = sample_job("dbccompany", "cached")
                cached["published_date"] = "2026-04-25"
                conn = storage.connect(str(db_path))
                storage.upsert(conn, [old], today="2026-04-01")
                storage.upsert(conn, [cached], today="2026-08-25")
                conn.close()
                args = ["pipeline.py"] + (["--sources", "dbccompany"] if partial else [])
                with contextlib.ExitStack() as stack:
                    stack.enter_context(patch.object(sys, "argv", args))
                    stack.enter_context(patch.object(pipeline, "ROOT", root))
                    stack.enter_context(patch.object(pipeline, "DB_PATH", db_path))
                    stack.enter_context(patch.object(pipeline, "JSON_PATH", output))
                    stack.enter_context(patch.object(pipeline, "PAUSED_SOURCES", set()))
                    stack.enter_context(patch.object(pipeline, "selected_registry", return_value=[("dbccompany", lambda: [])]))
                    stack.enter_context(patch.object(pipeline, "collect", return_value=([old], [], [])))
                    stack.enter_context(patch.object(storage, "local_today", return_value=date(2026, 8, 25)))
                    stack.enter_context(patch.object(pipeline, "write_actions_summary"))
                    stack.enter_context(patch.object(pipeline, "load_glassdoor_cache", return_value=None))
                    stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                    pipeline.main()
                conn = storage.connect(str(db_path))
                last_seen = conn.execute("SELECT last_seen_date FROM jobs WHERE job_uid = ?", ("dbccompany:old",)).fetchone()[0]
                conn.close()
                snapshot = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(last_seen, "2026-08-25")
                self.assertEqual(snapshot["jobs"]["title"], ["Vaga cached"])

    def test_old_only_feed_refreshes_history_and_keeps_eligible_cached_job(self):
        old = sample_job("dbccompany", "old")
        old["published_date"] = "2025-01-01"
        persisted, eligible, dropped = pipeline.partition_publication_rows(
            [old], "2026-06-25", today="2026-08-25"
        )
        self.assertEqual((len(persisted), len(eligible), dropped), (1, 0, 1))
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            self.addCleanup(conn.close)
            cached = sample_job("dbccompany", "cached")
            cached["published_date"] = "2026-04-25"
            storage.upsert(conn, [old, cached], today="2026-04-01")
            storage.upsert(conn, persisted, today="2026-08-25")
            conn.execute("UPDATE jobs SET last_seen_date = ? WHERE job_uid = ?", ("2026-08-25", "dbccompany:cached"))
            active = pipeline.active_feed_sources_for_prune(persisted, failed=[])
            storage.prune(conn, today="2026-08-25", active_feed_sources=active)
            self.assertEqual(conn.execute("SELECT last_seen_date FROM jobs WHERE job_uid = ?", ("dbccompany:old",)).fetchone()[0], "2026-08-25")
            output = Path(temporary) / "snapshot.json"
            count, _ = storage.export_snapshot(
                conn, str(output), today="2026-08-25", source_counts={},
                active_feed_sources=active,
            )
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 1)
            self.assertEqual(payload["jobs"]["title"], ["Vaga cached"])
            conn.close()

    def test_feed_age_limit_in_full_and_partial_prune_and_export(self):
        for partial in (False, True):
            with self.subTest(partial=partial), tempfile.TemporaryDirectory() as temporary:
                conn = storage.connect(str(Path(temporary) / "jobs.db"))
                jobs = []
                for source, native_id, published in [
                    ("dbccompany", "feed-boundary", "2026-02-25"),
                    ("dbccompany", "feed-old", "2026-02-24"),
                    ("other", "general-boundary", "2026-06-25"),
                    ("other", "general-old", "2026-06-24"),
                ]:
                    row = sample_job(source, native_id)
                    row["published_date"] = published
                    jobs.append(row)
                storage.upsert(conn, jobs, today="2026-08-25")
                options = {"selected_sources": {"linkedin"}} if partial else {}
                output = Path(temporary) / "snapshot.json"
                count, _ = storage.export_snapshot(
                    conn, str(output), today="2026-08-25",
                    source_counts={"dbccompany": 2, "other": 2}, **options
                )
                self.assertEqual(count, 2)
                self.assertEqual(storage.prune(
                    conn, today="2026-08-25", active_feed_sources={"dbccompany"}, **options
                ), 1)
                remaining = {row[0] for row in conn.execute("SELECT job_uid FROM jobs")}
                self.assertEqual(remaining, {"dbccompany:feed-boundary", "dbccompany:feed-old", "other:general-boundary"})
                conn.close()

    def test_unsuccessful_feed_is_not_extended_to_six_months(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            row = sample_job("dbccompany", "failed")
            row["published_date"] = "2026-04-25"
            storage.upsert(conn, [row], today="2026-08-25")
            count, _ = storage.export_snapshot(
                conn, str(Path(temporary) / "snapshot.json"), today="2026-08-25",
                source_counts={"dbccompany": 1}, failed_sources=["dbccompany"]
            )
            self.assertEqual(count, 0)
            self.assertEqual(storage.prune(conn, today="2026-08-25"), 1)
            conn.close()

    def test_six_month_ceiling_applies_even_with_longer_general_window(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            row = sample_job("dbccompany", "too-old")
            row["published_date"] = "2026-02-24"
            storage.upsert(conn, [row], today="2026-08-25")
            count, _ = storage.export_snapshot(
                conn, str(Path(temporary) / "snapshot.json"), today="2026-08-25",
                max_age_months=12, source_counts={"dbccompany": 1}
            )
            self.assertEqual(count, 0)
            self.assertEqual(storage.prune(
                conn, today="2026-08-25", max_age_months=12,
                active_feed_sources={"dbccompany"}
            ), 0)
            conn.close()

    def test_missing_publication_uses_first_seen_without_inventing_date(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            for source, native_id, first_seen in [
                ("dbccompany", "boundary", "2026-02-25"),
                ("dbccompany", "old", "2026-02-24"),
                ("other", "general-boundary", "2026-06-25"),
                ("other", "general-old", "2026-06-24"),
            ]:
                row = sample_job(source, native_id)
                storage.upsert(conn, [row], today=first_seen)
                storage.upsert(conn, [row], today="2026-08-25")
            output = Path(temporary) / "snapshot.json"
            count, _ = storage.export_snapshot(
                conn, str(output), today="2026-08-25", source_counts={"dbccompany": 2}
            )
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 2)
            self.assertEqual(payload["jobs"]["pub"], ["", ""])
            self.assertEqual(set(payload["jobs"]["title"]), {"Vaga boundary", "Vaga general-boundary"})
            conn.close()

    def test_source_with_only_old_jobs_remains_active_for_historical_prune(self):
        row = sample_job("dbccompany", "old")
        row["published_date"] = "2025-01-01"
        kept, _ = pipeline.discard_old_publications([row], "2026-06-25", today="2026-08-25")
        self.assertEqual(kept, [])
        active = pipeline.active_feed_sources_for_prune([row], failed=[], selected_sources=None)
        self.assertIn("dbccompany", active)
        self.assertNotIn("dbccompany", pipeline.active_feed_sources_for_prune(
            [row], failed=["dbccompany"], selected_sources={"dbccompany"}
        ))
        self.assertIn("dbccompany", pipeline.active_feed_sources_for_prune(
            [], failed=[], selected_sources={"linkedin"}
        ))
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(conn, [row], today="2026-08-25")
            self.assertEqual(storage.prune(conn, today="2026-08-25", active_feed_sources=active), 0)
            count, _ = storage.export_snapshot(
                conn, str(Path(temporary) / "snapshot.json"), today="2026-08-25", source_counts={}
            )
            self.assertEqual(count, 0)
            conn.close()

    def test_upsert_preserves_known_modality_and_bulk_inference_repairs_legacy(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            known = sample_job("portal", "1", work_model="remote", city="Brasil")
            storage.upsert(conn, [known], today="2026-08-20")
            storage.upsert(
                conn,
                [sample_job("portal", "1", work_model="", city="Brasil")],
                today="2026-08-20",
            )
            self.assertEqual(
                conn.execute("SELECT work_model FROM jobs WHERE job_uid = 'portal:1'").fetchone()[0],
                "remote",
            )

            legacy = sample_job("portal", "2", work_model="", city="Curitiba")
            storage.upsert(conn, [legacy], today="2026-08-20")
            self.assertEqual(storage.infer_missing_work_models(conn), 1)
            self.assertEqual(
                conn.execute("SELECT work_model FROM jobs WHERE job_uid = 'portal:2'").fetchone()[0],
                "on-site",
            )

            storage.upsert(conn, [
                sample_job("linkedin", "3", work_model="remote"),
                sample_job("linkedin", "4", work_model="on-site"),
            ], today="2026-08-20")
            self.assertEqual(storage.clear_linkedin_work_models(conn), 2)
            storage.upsert(
                conn,
                [sample_job("linkedin", "3", work_model="")],
                today="2026-08-20",
            )
            self.assertEqual(storage.infer_missing_work_models(conn), 0)
            models = conn.execute(
                "SELECT work_model FROM jobs WHERE source = 'linkedin' ORDER BY job_uid"
            ).fetchall()
            self.assertEqual([row[0] for row in models], ["", ""])
            conn.close()

    def test_linkedin_snapshot_refresh_rolls_back_old_labels_on_upsert_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [sample_job("linkedin", "old", work_model="remote")],
                today="2026-08-20",
            )
            conn.execute("""
                CREATE TRIGGER reject_linkedin_test_row
                BEFORE INSERT ON jobs
                WHEN NEW.job_uid = 'linkedin:new'
                BEGIN
                    SELECT RAISE(ABORT, 'test failure');
                END;
            """)
            conn.commit()

            with self.assertRaises(sqlite3.IntegrityError):
                storage.upsert_linkedin_snapshot(
                    conn,
                    [sample_job("linkedin", "new", work_model="")],
                    today="2026-08-20",
                )

            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:old'"
                ).fetchone()[0],
                "remote",
            )
            conn.close()

    def test_upsert_linkedin_snapshot_preserves_historical_work_models_not_in_current_batch(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [
                    sample_job("linkedin", "hist_1", work_model="remote"),
                    sample_job("linkedin", "hist_2", work_model="hybrid"),
                ],
                today="2026-08-20",
            )
            cleared = storage.upsert_linkedin_snapshot(
                conn,
                [
                    sample_job("linkedin", "hist_2", work_model=""),
                    sample_job("linkedin", "new_3", work_model="on-site"),
                ],
                today="2026-08-21",
            )
            self.assertEqual(cleared, 1)
            # hist_1 was not in the snapshot: historical work_model 'remote' is preserved!
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:hist_1'"
                ).fetchone()[0],
                "remote",
            )
            # hist_2 was in the snapshot with empty work_model: updated to empty
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:hist_2'"
                ).fetchone()[0],
                "",
            )
            # new_3 was inserted with on-site
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:new_3'"
                ).fetchone()[0],
                "on-site",
            )
            conn.close()

    def test_clear_linkedin_work_models_with_target_uids_only_preserves_unmentioned_rows(self):
        """target_uids sem jobs deve limpar apenas os UIDs alvo e preservar as demais vagas."""
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [
                    sample_job("linkedin", "u1", work_model="remote"),
                    sample_job("linkedin", "u2", work_model="hybrid"),
                ],
                today="2026-08-20",
            )
            # Limpa especificando apenas target_uids (com e sem prefixo 'linkedin:')
            cleared = storage.clear_linkedin_work_models(
                conn, target_uids=["u1"]
            )
            self.assertEqual(cleared, 1)
            # u1 foi limpa
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:u1'"
                ).fetchone()[0],
                "",
            )
            # u2 NÃO foi tocada e preserva 'hybrid'
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:u2'"
                ).fetchone()[0],
                "hybrid",
            )
            conn.close()

    def test_clear_linkedin_work_models_with_empty_jobs_list_does_not_wipe_rows(self):
        """Passar jobs=[] não deve apagar modalidades de vagas existentes."""
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [sample_job("linkedin", "u1", work_model="remote")],
                today="2026-08-20",
            )
            cleared = storage.clear_linkedin_work_models(conn, jobs=[])
            self.assertEqual(cleared, 0)
            self.assertEqual(
                conn.execute(
                    "SELECT work_model FROM jobs WHERE job_uid = 'linkedin:u1'"
                ).fetchone()[0],
                "remote",
            )
            conn.close()

    def test_rewrite_source_market_repairs_legacy_senior_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            legacy = sample_job("senior", "1")
            legacy["market"] = "global"
            storage.upsert(conn, [legacy], today="2026-08-20")

            other = sample_job("other", "2")
            other["market"] = "global"
            storage.upsert(conn, [other], today="2026-08-20")

            self.assertEqual(
                storage.rewrite_source_market(conn, "senior", "global", "BR"),
                1,
            )
            self.assertEqual(
                conn.execute("SELECT market FROM jobs WHERE job_uid = 'senior:1'").fetchone()[0],
                "BR",
            )
            self.assertEqual(
                conn.execute("SELECT market FROM jobs WHERE job_uid = 'other:2'").fetchone()[0],
                "global",
            )
            conn.close()

    def test_rewrite_source_market_all_repairs_yellowipe_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            legacy = sample_job("yellowipe", "1")
            legacy["market"] = "BR"
            storage.upsert(conn, [legacy], today="2026-08-20")

            old_global = sample_job("yellowipe", "2")
            old_global["market"] = "global"
            storage.upsert(conn, [old_global], today="2026-08-20")

            self.assertEqual(
                storage.rewrite_source_market_all(
                    conn, "yellowipe", "Global - Portugal"
                ),
                2,
            )
            markets = conn.execute(
                "SELECT market FROM jobs WHERE source = 'yellowipe' ORDER BY job_uid"
            ).fetchall()
            self.assertEqual(
                [row[0] for row in markets],
                ["Global - Portugal", "Global - Portugal"],
            )
            conn.close()

    def test_failed_source_keeps_last_valid_rows_beyond_fresh_window(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(conn, [sample_job("greenhouse", "1")], today="2026-08-20")
            out = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-08-25",
                failed_sources=["greenhouse"],
            )
            self.assertEqual(count, 1)
            conn.close()

    def test_greenhouse_reconciles_healthy_boards_without_touching_failed_boards(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            current = sample_job("greenhouse", "1")
            current["url"] = "https://job-boards.greenhouse.io/ilia/jobs/1"
            stale = sample_job("greenhouse", "2")
            stale["url"] = "https://job-boards.greenhouse.io/ilia/jobs/2"
            failed = sample_job("greenhouse", "3")
            failed["url"] = "https://job-boards.greenhouse.io/broken/jobs/3"
            retired = sample_job("greenhouse", "4")
            retired["url"] = "https://job-boards.greenhouse.io/gone/jobs/4"
            storage.upsert(conn, [current, stale, failed, retired], today="2026-11-13")

            removed = storage.reconcile_greenhouse_boards(
                conn,
                {
                    "boards": {
                        "ilia": {"status": "ok", "uids": ["greenhouse:1"]},
                        "broken": {"status": "failed", "uids": []},
                        "gone": {"status": "retired", "uids": []},
                    }
                },
            )

            self.assertEqual(removed, 2)
            remaining = conn.execute(
                "SELECT job_uid FROM jobs ORDER BY job_uid"
            ).fetchall()
            self.assertEqual(
                [row[0] for row in remaining], ["greenhouse:1", "greenhouse:3"]
            )
            conn.close()

    def test_source_health_delays_warning_for_a_full_day_and_keeps_first_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            row = sample_job("portal", "1")
            row["published_date"] = "2026-11-02"
            storage.upsert(conn, [row], today="2026-11-02")

            first_failure = "2026-11-02T08:00:00+00:00"
            storage.update_source_health(
                conn,
                attempted_sources={"portal"},
                failed_sources={"portal"},
                observed_at=first_failure,
            )
            storage.update_source_health(
                conn,
                attempted_sources={"portal"},
                failed_sources={"portal"},
                observed_at="2026-11-03T08:00:00+00:00",
            )
            health = storage.source_health_snapshot(conn)["portal"]
            self.assertEqual(health["failure_started_at"], first_failure)

            out = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(out),
                today="2026-11-03",
                failed_sources=["portal"],
            )
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(count, 1)
            self.assertEqual(payload["source_warning_after_hours"], 24)
            self.assertEqual(payload["source_failure_started_at"]["portal"], first_failure)
            self.assertTrue(payload["source_last_success_at"]["portal"])

            storage.update_source_health(
                conn,
                attempted_sources={"portal"},
                failed_sources=set(),
                observed_at="2026-11-03T09:00:00+00:00",
            )
            health = storage.source_health_snapshot(conn)["portal"]
            self.assertEqual(health["last_success_at"], "2026-11-03T09:00:00+00:00")
            self.assertEqual(health["failure_started_at"], "")
            conn.close()


    def test_paused_source_is_not_a_failure_but_rows_stay_preserved(self):
        # Paused on purpose (assefaz/atitude/azify/cprocco): never in
        # failed_sources or the outage warning, even if an older run left
        # a failure timestamp behind; stored rows remain eligible until
        # the normal publication-age cutoff, like a failed source.
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            for source in ("assefaz", "portal"):
                row = sample_job(source, "1")
                row["published_date"] = "2026-11-02"
                storage.upsert(conn, [row], today="2026-11-02")
            storage.update_source_health(
                conn,
                attempted_sources={"assefaz", "portal"},
                failed_sources={"assefaz", "portal"},
                observed_at="2026-11-02T08:00:00+00:00",
            )
            storage.update_source_health(
                conn,
                attempted_sources={"portal"},
                failed_sources={"portal"},
                observed_at="2026-11-10T08:00:00+00:00",
                paused_sources={"assefaz"},
            )
            health = storage.source_health_snapshot(conn)["assefaz"]
            self.assertEqual(health["failure_started_at"], "")
            self.assertTrue(health["last_success_at"])

            out = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-11-10",
                failed_sources=["portal", "assefaz"],
                paused_sources=["assefaz"],
                selected_sources={"portal"},
            )
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(count, 2)
            self.assertEqual(payload["failed_sources"], ["portal"])
            self.assertEqual(payload["paused_sources"], ["assefaz"])
            self.assertNotIn("assefaz", payload["source_failure_started_at"])
            self.assertEqual(payload["failed_source_count"], 1)
            conn.close()

    def test_quarantined_dead_boards_leave_active_collection(self):
        # Fatia 4 (2026-12-28): 13 boards Quickin/Recrut.AI encerrados,
        # revalidados ao vivo (Quickin 403/404, Recrut.AI 404). A
        # quarentena é o mecanismo existente de pausa: fora da coleta
        # ativa e do alerta, com vagas armazenadas preservadas; as seeds
        # e o registro continuam intactos para reativação removendo o
        # nome de PAUSED_SOURCES após nova validação ao vivo.
        expected = {
            "infovagas", "jobi-hub", "conexgp", "metrisdho", "koria",
            "bymomagroup", "fpdhconsultoria", "soulemure", "evangelizar",
            "dommainc", "bravante", "novomateus", "commcenter",
        }
        self.assertEqual(pipeline.QUARANTINED_DEAD_BOARDS, frozenset(expected))
        self.assertTrue(expected <= pipeline.PAUSED_SOURCES)

        registry_names = {name for name, _fetch in pipeline.REGISTRY}
        self.assertTrue(expected <= registry_names)
        selected_names = {name for name, _fetch in pipeline.selected_registry(None)}
        self.assertFalse(expected & selected_names)
        for name in sorted(expected):
            with self.subTest(source=name):
                with self.assertRaises(SystemExit) as raised:
                    pipeline.selected_registry(name)
                self.assertIn("Paused source", str(raised.exception))

        # Preservação: entram em sources_to_preserve mesmo sem falha
        # nesta execução, como as demais pausadas.
        self.assertTrue(expected <= set(pipeline.sources_to_preserve([])))
        # commcenter saiu de ALLOW_EMPTY: pausado/quarentenado não é
        # vazio legítimo (a seed mantém o allow_empty do coletor).
        self.assertNotIn("commcenter", pipeline.ALLOW_EMPTY_SOURCES)
        self.assertIn("commcenter", pipeline.NONEMPTY_SOURCES)

    def test_failed_gupy_is_never_exported_as_current(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            current = sample_job("gupy", "current")
            current["published_date"] = "2026-09-30"
            current["expires_date"] = "2026-12-31"
            storage.upsert(conn, [current], today="2026-10-02")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-10-02",
                failed_sources=["gupy"],
            )

            self.assertEqual(count, 0)
            conn.close()

    def test_verified_current_gupy_export_includes_publication_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            verified = sample_job("gupy", "verified")
            verified.update({
                "published_date": "2026-08-02",
                "expires_date": "2026-12-31",
                "source_status": "published",
                "source_type": "vacancy_type_effective",
                "source_publication_type": "external",
            })
            storage.upsert(conn, [verified], today="2026-10-02")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-10-02",
            )
            payload = json.loads(out.read_text(encoding="utf-8"))

            self.assertEqual(count, 1)
            self.assertEqual(payload["jobs"]["status"], ["published"])
            self.assertEqual(payload["jobs"]["type"], ["vacancy_type_effective"])
            self.assertEqual(payload["jobs"]["publication_type"], ["external"])
            conn.close()

    def test_public_candidate_mcp_listing_is_exported_with_its_actual_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            row = sample_job("gupy", "mcp-public")
            row.update({
                "published_date": "2026-10-01",
                "expires_date": "2026-12-31",
                "source_status": "public_search",
                "source_type": "vacancy_type_effective",
                "source_publication_type": "candidate_mcp",
            })
            storage.upsert(conn, [row], today="2026-10-02")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn, str(out), fresh_days=3, today="2026-10-02"
            )
            payload = json.loads(out.read_text(encoding="utf-8"))

            self.assertEqual(count, 1)
            self.assertEqual(payload["jobs"]["status"], ["public_search"])
            self.assertEqual(payload["jobs"]["publication_type"], ["candidate_mcp"])
            conn.close()

    def test_unverified_legacy_gupy_row_is_not_exported(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            legacy = sample_job("gupy", "legacy")
            legacy["published_date"] = "2026-09-30"
            storage.upsert(conn, [legacy], today="2026-10-02")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-10-02",
            )

            self.assertEqual(count, 0)
            conn.close()

    def test_gupy_future_deadline_does_not_bypass_publication_cutoff(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            stale = sample_job("gupy", "stale")
            stale["published_date"] = "2026-08-01"
            stale["expires_date"] = "2026-12-31"
            storage.upsert(conn, [stale], today="2026-10-02")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-10-02",
            )

            self.assertEqual(count, 0)
            conn.close()

    def test_gupy_prune_uses_publication_age_not_future_deadline(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            stale = sample_job("gupy", "stale")
            stale["published_date"] = "2026-08-01"
            stale["expires_date"] = "2026-12-31"
            missing = sample_job("gupy", "missing-date")
            missing["expires_date"] = "2026-12-31"
            storage.upsert(conn, [stale, missing], today="2026-10-02")

            removed = storage.prune(
                conn,
                today="2026-10-02",
                max_age_months=2,
                max_age_days=63,
            )

            self.assertEqual(removed, 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
            conn.close()


    def test_public_snapshot_has_no_default_job_count_limit(self):
        default = inspect.signature(storage.export_snapshot).parameters["max_jobs"].default
        self.assertIsNone(default)

        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [sample_job("portal", "1"), sample_job("portal", "2")],
                today="2026-08-20",
            )
            out = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(out),
                today="2026-08-20",
            )
            self.assertEqual(count, 2)
            conn.close()


    def test_snapshot_does_not_promote_first_seen_to_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            row = sample_job("portal", "without-date")
            row["published_date"] = ""
            storage.upsert(conn, [row], today="2026-10-17")
            out = Path(temporary) / "vagas.json"

            count, _ = storage.export_snapshot(
                conn, str(out), today="2026-10-17"
            )
            payload = json.loads(out.read_text(encoding="utf-8"))

            self.assertEqual(count, 1)
            self.assertEqual(payload["jobs"]["pub"], [""])
            self.assertEqual(payload["jobs"]["seen"], ["2026-10-17"])
            conn.close()


    def test_snapshot_merges_legacy_nerdin_case_variant_without_losing_unique_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            legacy_duplicate = sample_job("Nerdin", "shared")
            legacy_duplicate["title"] = "Título legado"
            current_duplicate = sample_job("nerdin", "shared")
            current_duplicate["title"] = "Título atualizado"
            legacy_only = sample_job("Nerdin", "legacy-only")
            storage.upsert(
                conn,
                [legacy_duplicate, current_duplicate, legacy_only],
                today="2026-09-28",
            )
            conn.execute(
                "UPDATE jobs SET last_seen_date = '2026-09-26' "
                "WHERE job_uid IN ('Nerdin:shared', 'Nerdin:legacy-only')"
            )
            conn.commit()

            out = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn,
                str(out),
                fresh_days=3,
                today="2026-09-28",
                source_counts={"nerdin": 1},
            )
            payload = json.loads(out.read_text(encoding="utf-8"))
            source_names = payload["dict"]["source"]
            sources = [source_names[index] for index in payload["jobs"]["src"]]
            rows = [
                {key: values[index] for key, values in payload["jobs"].items()}
                for index in range(count)
            ]
            conn.close()

            self.assertEqual(count, 2)
            self.assertEqual(payload["source_counts"], {"nerdin": 2})
            self.assertEqual(set(sources), {"nerdin"})
            duplicate = next(row for row in rows if row["url"].endswith("/shared"))
            self.assertEqual(duplicate["title"], "Título atualizado")
            self.assertEqual(duplicate["seen"], "2026-09-28")
            self.assertTrue(any(row["url"].endswith("/legacy-only") for row in rows))
class NerdinTests(unittest.TestCase):
    def test_public_card_is_normalized_by_shared_adapter(self):
        markup = """
        <div class="vaga-card" data-href="vaga_emprego/vaga-analista-123.php">
          <h3 class="vaga-titulo">Analista de Suporte</h3>
          <span class="vaga-empresa-nome">Empresa Teste</span>
          <div class="vaga-local-linha">Recife • PE</div>
          <p class="vaga-resumo-linha">CLT • Pleno • Presencial</p>
          <p class="vaga-meta-extra">Sistemas • hoje</p>
          <time datetime="2026-08-20T12:30:00-03:00"></time>
          <a class="hashtag">#suporte</a>
        </div>
        Página 1 de 1
        """
        rows, pages = nerdin._parse_page(markup)
        self.assertEqual(pages, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["native_id"], "123")
        self.assertEqual(rows[0]["work_model"], "on-site")
        self.assertEqual(rows[0]["contract_types"], ["CLT"])


class InfoJobsTests(unittest.TestCase):
    def test_max_jobs_allows_the_two_thousand_vacancy_ceiling(self):
        with patch.dict(os.environ, {"INFOJOBS_MAX_JOBS": "2000"}):
            self.assertEqual(
                infojobs._integer_env("INFOJOBS_MAX_JOBS", 500, 20, 2000),
                2000,
            )

    def test_job_identifiers_deduplicates_and_ignores_invalid_urls(self):
        identifiers = infojobs._job_identifiers([
            {"href": "https://www.infojobs.com.br/vaga-de-emprego-a__101.aspx"},
            {"href": "https://www.infojobs.com.br/vaga-de-emprego-a__101.aspx?ref=x"},
            {"href": "https://www.infojobs.com.br/empregos.aspx"},
            {"href": "https://www.infojobs.com.br/vaga-de-emprego-b__202.aspx"},
        ])
        self.assertEqual(identifiers, {"101", "202"})

    def test_general_listing_keeps_non_remote_vacancies_and_parses_modality(self):
        raw = {
            "href": "https://www.infojobs.com.br/vaga-de-emprego-analista__987654.aspx?x=1",
            "title": "Analista de Dados",
            "text": "Analista de Dados\nHoje\nEmpresa Teste\nSão Paulo - SP\nPresencial\nCLT",
        }
        row = infojobs._normalize(raw, today=date(2026, 8, 20))
        self.assertIsNotNone(row)
        self.assertEqual(row["native_id"], "987654")
        self.assertEqual(row["work_model"], "on-site")
        self.assertEqual((row["city"], row["state"]), ("São Paulo", "SP"))

    def test_nationwide_result_is_not_labeled_remote_without_an_explicit_tag(self):
        raw = {
            "href": "https://www.infojobs.com.br/vaga-de-emprego-consultor__123456.aspx",
            "title": "Consultor Comercial",
            "text": "Consultor Comercial\nOntem\nEmpresa Teste\nTodo Brasil\nCLT",
        }
        row = infojobs._normalize(raw, today=date(2026, 8, 20))
        self.assertEqual(row["work_model"], "")
        self.assertEqual((row["city"], row["state"]), ("", ""))


class SolidesTests(unittest.TestCase):
    def test_current_portal_url_uses_stable_page_size(self):
        self.assertEqual(solides.PAGE_SIZE, 20)
        self.assertEqual(
            solides._url(3),
            "https://vagas.solides.com.br/api/vacancies?page=3&take=20",
        )

    def test_page_accepts_current_portal_payload(self):
        payload = {
            "totalPages": 2,
            "currentPage": 1,
            "count": 1,
            "data": [{"id": 918136, "title": "Analista"}],
        }
        with patch.object(solides, "get_json", return_value=payload):
            model, rows = solides._page(1)
        self.assertEqual(model["totalPages"], 2)
        self.assertEqual(rows, payload["data"])

    def test_page_keeps_legacy_envelope_compatibility(self):
        payload = {
            "success": True,
            "data": {"totalPages": 1, "data": [{"id": 7}]},
        }
        with patch.object(solides, "get_json", return_value=payload):
            model, rows = solides._page(1)
        self.assertEqual(model["totalPages"], 1)
        self.assertEqual(rows, payload["data"]["data"])

    def test_normalize_maps_current_portal_objects_without_contract_change(self):
        row = solides._normalize(
            {
                "id": 918136,
                "title": "Analista de Gestão de Pessoas",
                "companyName": "Empresa Teste",
                "description": "<p>Descrição da vaga</p>",
                "city": {"id": 3830, "name": "São Paulo", "stateId": 20},
                "state": {"id": 20, "name": "São Paulo", "code": "SP"},
                "address": {
                    "country": {"id": 30, "name": "Brasil", "code": "BR"},
                },
                "salary": {
                    "type": "simple",
                    "showRangeToApplicant": True,
                    "initialRange": 0,
                    "finalRange": 0,
                },
                "occupationAreas": {
                    "id": 349594,
                    "name": "Recursos Humanos",
                    "level": None,
                },
                "recruitmentContractType": {
                    "id": 10,
                    "name": "CLT",
                    "level": None,
                },
                "jobType": "hibrido",
                "homeOffice": False,
                "createdAt": "2026-09-09",
            }
        )
        self.assertEqual(row["native_id"], "918136")
        self.assertEqual(row["city"], "São Paulo, SP")
        self.assertEqual(row["categories"], ["Recursos Humanos"])
        self.assertEqual(row["contract_types"], ["CLT"])
        self.assertEqual(row["description"], "Descrição da vaga")
        self.assertIn("/918136/analista-de-gestao-de-pessoas", row["url"])

    def test_partial_export_preserves_gupy_and_feed_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            try:
                # 1. Gupy job seen yesterday
                verified_gupy = sample_job("gupy", "gupy-1")
                verified_gupy.update({
                    "published_date": "2026-10-01",
                    "expires_date": "2026-12-31",
                    "source_status": "published",
                    "source_type": "vacancy_type_effective",
                    "source_publication_type": "external",
                })
                storage.upsert(conn, [verified_gupy], today="2026-10-02")

                # 2. Feed source with old publication date
                feed_job = sample_job("afonsofranca", "af-1")
                feed_job.update({
                    "published_date": "2026-04-03",
                })
                storage.upsert(conn, [feed_job], today="2026-10-02")

                # 3. LinkedIn job collected today
                linkedin_job = sample_job("linkedin", "li-1")
                linkedin_job.update({
                    "published_date": "2026-10-03",
                })
                storage.upsert(conn, [linkedin_job], today="2026-10-03")

                out = Path(temporary) / "vagas.json"

                # In a partial LinkedIn-only run on 2026-10-03:
                count, _ = storage.export_snapshot(
                    conn,
                    str(out),
                    fresh_days=3,
                    today="2026-10-03",
                    source_counts={"linkedin": 1},
                    selected_sources={"linkedin"},
                )
                payload = json.loads(out.read_text(encoding="utf-8"))
                # All 3 jobs must be exported
                self.assertEqual(count, 3)
                self.assertIn("gupy", payload["source_counts"])
                self.assertIn("afonsofranca", payload["source_counts"])
                self.assertIn("linkedin", payload["source_counts"])

                # Test prune preserves unselected feed sources
                pruned = storage.prune(
                    conn,
                    keep_days=120,
                    today="2026-10-03",
                    max_age_months=2,
                    active_feed_sources=set(),
                    selected_sources={"linkedin"},
                )
                self.assertEqual(pruned, 0)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()

