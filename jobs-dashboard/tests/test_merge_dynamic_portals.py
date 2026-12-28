# -*- coding: utf-8 -*-
import json
import gzip
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import merge_dynamic_portals as merge  # noqa: E402
import pipeline  # noqa: E402
import storage  # noqa: E402


def sample(source, native_id, *, published="2026-08-25", description=""):
    return {
        "source": source,
        "native_id": native_id,
        "title": "Vaga de teste",
        "company": "Empresa de teste",
        "url": f"https://example.com/{source}/{native_id}",
        "work_model": "remote",
        "city": "Brasil",
        "state": "",
        "country": "BR",
        "market": "BR",
        "published_date": published,
        "expires_date": "",
        "skills": [],
        "contract_types": [],
        "levels": [],
        "categories": ["Tecnologia"],
        "description": description,
    }


class PartialCatalogTests(unittest.TestCase):
    def test_history_restore_replaces_stale_cache_and_failed_full_run_keeps_empty(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote, checkout = root / "remote.git", root / "checkout"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            checkout.mkdir()
            subprocess.run(["git", "init", str(checkout)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(checkout), "remote", "add", "origin", str(remote)], check=True)
            db, stale = root / "jobs.db", root / "stale.db"
            conn = storage.connect(str(db))
            storage.upsert(conn, [sample("indiq", "old"), sample("rhville", "old")], today="2026-08-25")
            conn.close()
            shutil.copyfile(db, stale)
            snapshot, fit = root / "vagas.json", root / "fit.json"
            snapshot.write_text(json.dumps({"count": 2, "failed_sources": [], "collected_source_counts": {}}), encoding="utf-8")
            with patch.object(merge, "TARGET_NAMES", {"indiq", "rhville"}), patch.object(
                merge, "OPTIONAL_EMPTY_SOURCES", set()
            ), patch.object(storage, "local_today", return_value=date(2026, 8, 25)):
                merge.merge_catalog([], {"indiq": 0}, db_path=db, json_path=snapshot, fit_path=fit, failed_sources=["rhville"])

            def remote_git(*args, data=None):
                return subprocess.run(["git", "--git-dir", str(remote), *args], input=data,
                                      check=True, capture_output=True).stdout.decode().strip()

            blob = remote_git("hash-object", "-w", "--stdin", data=gzip.compress(db.read_bytes()))
            data_tree = remote_git("mktree", data=f"100644 blob {blob}\tjobs.db.gz\n".encode())
            tree = remote_git("mktree", data=f"040000 tree {data_tree}\tdata\n".encode())
            commit = remote_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                "commit-tree", tree, "-m", "fixture")
            remote_git("update-ref", "refs/heads/history-data", commit)
            restored = checkout / "jobs.db"
            shutil.copyfile(stale, restored)
            marker = checkout / "history-sha"
            helper = DASHBOARD / "history_data.py"
            subprocess.run([sys.executable, str(helper), "restore", "--db", str(restored), "--marker", str(marker)], cwd=checkout, check=True)
            conn = storage.connect(str(restored))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs WHERE source='indiq'").fetchone()[0], 1)
            conn.close()
            full_snapshot = root / "full.json"
            metrics = [{"name": "indiq", "status": "falha", "jobs": 0, "dropped": 0},
                       {"name": "rhville", "status": "ok", "jobs": 1, "dropped": 0}]
            with patch.object(sys, "argv", ["pipeline.py"]), patch.object(pipeline, "ROOT", root), patch.object(
                pipeline, "DB_PATH", restored
            ), patch.object(pipeline, "JSON_PATH", full_snapshot), patch.object(
                pipeline, "PAUSED_SOURCES", set()
            ), patch.object(pipeline, "selected_registry", return_value=[("indiq", lambda: []), ("rhville", lambda: [])]), patch.object(
                pipeline, "collect", return_value=([sample("rhville", "old")], ["indiq"], metrics)
            ), patch.object(storage, "local_today", return_value=date(2026, 8, 25)), patch.object(
                pipeline, "write_actions_summary"
            ), patch.object(pipeline, "load_glassdoor_cache", return_value=None):
                pipeline.main()
            self.assertNotIn("https://example.com/indiq/old", json.loads(full_snapshot.read_text(encoding="utf-8"))["jobs"]["url"])
            subprocess.run([sys.executable, str(helper), "check", "--marker", str(marker)], cwd=checkout, check=True, capture_output=True)
            newer = remote_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                               "commit-tree", tree, "-m", "concurrent update")
            remote_git("update-ref", "refs/heads/history-data", newer)
            rejected = subprocess.run([sys.executable, str(helper), "check", "--marker", str(marker)], cwd=checkout, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"history-data mudou", rejected.stderr)
            broken_blob = remote_git("hash-object", "-w", "--stdin", data=b"not gzip")
            broken_data = remote_git("mktree", data=f"100644 blob {broken_blob}\tjobs.db.gz\n".encode())
            broken_tree = remote_git("mktree", data=f"040000 tree {broken_data}\tdata\n".encode())
            broken_commit = remote_git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                       "commit-tree", broken_tree, "-m", "invalid history")
            remote_git("update-ref", "refs/heads/history-data", broken_commit)
            before = restored.read_bytes()
            invalid = subprocess.run([sys.executable, str(helper), "restore", "--db", str(restored), "--marker", str(marker)], cwd=checkout, capture_output=True)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertEqual(restored.read_bytes(), before)
            self.assertEqual(marker.read_text(encoding="ascii").strip(), commit)

    def test_confirmed_allow_empty_is_collected_and_failed_empty_is_preserved(self):
        targets = (("indiq", lambda: []), ("rhville", lambda: []))
        metrics = [{"name": "indiq", "status": "vazio", "jobs": 0, "dropped": 0},
                   {"name": "rhville", "status": "falha", "jobs": 0, "dropped": 0}]
        with patch.object(merge, "TARGETS", targets), patch.object(merge, "TARGET_NAMES", {"indiq", "rhville"}), patch.object(
            merge, "OPTIONAL_EMPTY_SOURCES", set()
        ), patch.object(pipeline, "collect", return_value=([], ["rhville"], metrics)):
            rows, counts, failed = merge.collect_rows()
        self.assertEqual(rows, [])
        self.assertEqual(counts, {"indiq": 0})
        self.assertEqual(failed, ["rhville"])

    def test_merge_accepts_confirmed_empty_and_preserves_feed_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db, snapshot, fit = root / "jobs.db", root / "vagas.json", root / "fit.json"
            conn = storage.connect(str(db))
            storage.upsert(conn, [sample("indiq", "old"), sample("rhville", "old")], today="2026-08-25")
            conn.close()
            snapshot.write_text(json.dumps({"count": 2, "failed_sources": [], "collected_source_counts": {}}), encoding="utf-8")
            with patch.object(merge, "TARGET_NAMES", {"indiq", "rhville", "experian"}), patch.object(
                merge, "OPTIONAL_EMPTY_SOURCES", set()
            ), patch.object(storage, "local_today", return_value=date(2026, 8, 25)):
                merge.merge_catalog([], {"indiq": 0}, db_path=db, json_path=snapshot, fit_path=fit, failed_sources=["rhville"])
                first = json.loads(snapshot.read_text(encoding="utf-8"))
                self.assertEqual(first["jobs"]["url"], ["https://example.com/rhville/old"])
                merge.merge_catalog([sample("experian", "new")], {"experian": 1}, db_path=db, json_path=snapshot, fit_path=fit, failed_sources=["indiq"])
                second = json.loads(snapshot.read_text(encoding="utf-8"))
                self.assertNotIn("https://example.com/indiq/old", second["jobs"]["url"])
                merge.merge_catalog([sample("indiq", "new")], {"indiq": 1}, db_path=db, json_path=snapshot, fit_path=fit)
                third = json.loads(snapshot.read_text(encoding="utf-8"))
                self.assertIn("https://example.com/indiq/new", third["jobs"]["url"])
                self.assertNotIn("https://example.com/indiq/old", third["jobs"]["url"])
                merge.merge_catalog([sample("indiq", "old")], {"indiq": 1}, db_path=db, json_path=snapshot, fit_path=fit)
                fourth = json.loads(snapshot.read_text(encoding="utf-8"))
                self.assertIn("https://example.com/indiq/old", fourth["jobs"]["url"])
            conn = storage.connect(str(db))
            sources = {row[0] for row in conn.execute("SELECT source FROM jobs")}
            uids = {row[0] for row in conn.execute("SELECT job_uid FROM jobs")}
            conn.close()
            self.assertEqual(sources, {"indiq", "rhville", "experian"})
            self.assertTrue({"indiq:old", "indiq:new", "rhville:old"}.issubset(uids))
            self.assertEqual(third["failed_sources"], ["rhville"])

    def test_old_only_feed_updates_history_without_hiding_cached_valid_job(self):
        rows = [sample("dbccompany", "old", published="2025-01-01")]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path, json_path, fit_path = root / "jobs.db", root / "vagas.json", root / "fit.json"
            conn = storage.connect(str(db_path))
            storage.upsert(conn, rows, today="2026-04-01")
            storage.upsert(conn, [sample("dbccompany", "cached", published="2026-04-25")], today="2026-08-25")
            conn.close()
            json_path.write_text(json.dumps({"count": 1, "failed_sources": [], "collected_source_counts": {}}), encoding="utf-8")
            with patch.object(merge, "TARGETS", (("dbccompany", lambda: []),)), patch.object(
                merge, "TARGET_NAMES", {"dbccompany"}
            ), patch.object(merge, "OPTIONAL_EMPTY_SOURCES", set()), patch.object(
                storage, "local_today", return_value=date(2026, 8, 25)
            ), patch.object(pipeline, "collect", return_value=(rows, [], [])):
                collected, counts, failed = merge.collect_rows()
                self.assertEqual(counts, {"dbccompany": 1})
                self.assertEqual(failed, [])
                result = merge.merge_catalog(collected, counts, db_path=db_path, json_path=json_path, fit_path=fit_path)
            conn = storage.connect(str(db_path))
            observed = conn.execute("SELECT last_seen_date FROM jobs WHERE job_uid = ?", ("dbccompany:old",)).fetchone()
            conn.close()
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(observed[0], "2026-08-25")
            self.assertEqual(result["public_count"], 1)
            self.assertEqual(payload["jobs"]["title"], ["Vaga de teste"])
            self.assertEqual(payload["jobs"]["url"], ["https://example.com/dbccompany/cached"])

    def test_collect_rows_returns_healthy_rows_and_marks_empty_or_failed_sources(self):
        rows = [
            sample("experian", "fresh"),
            sample("digisystem", "partial"),
        ]
        with patch.object(
            merge, "TARGETS", (("experian", lambda: []), ("digisystem", lambda: []))
        ), patch.object(merge, "TARGET_NAMES", {"experian", "digisystem"}), patch.object(
            merge, "OPTIONAL_EMPTY_SOURCES", set()
        ), patch.object(
            merge.storage, "local_today", return_value=date(2026, 9, 30)
        ), patch.object(
            pipeline, "collect", return_value=(rows, ["digisystem"], [])
        ):
            collected, counts, failed = merge.collect_rows()

        self.assertEqual({row["native_id"] for row in collected}, {"fresh", "partial"})
        self.assertEqual(counts, {"experian": 1, "digisystem": 1})
        self.assertEqual(failed, ["digisystem"])

    def test_collect_rows_does_not_treat_an_unexpected_empty_feed_as_healthy(self):
        rows = [sample("experian", "fresh")]
        with patch.object(
            merge, "TARGETS", (("experian", lambda: []), ("digisystem", lambda: []))
        ), patch.object(merge, "TARGET_NAMES", {"experian", "digisystem"}), patch.object(
            merge, "OPTIONAL_EMPTY_SOURCES", set()
        ), patch.object(
            merge.storage, "local_today", return_value=date(2026, 9, 30)
        ), patch.object(
            pipeline, "collect", return_value=(rows, [], [])
        ):
            collected, counts, failed = merge.collect_rows()

        self.assertEqual([row["native_id"] for row in collected], ["fresh"])
        self.assertEqual(failed, ["digisystem"])

    def test_collect_rows_skips_paused_quarantined_sources(self):
        # Board quarentenado (pipeline.PAUSED_SOURCES) não é tentado no
        # merge parcial nem conta como ausente/falhado; só a fonte ativa
        # é coletada. Sem rede: pipeline.collect é mockado e recebe só
        # os targets ativos.
        rows = [sample("experian", "fresh")]
        seen_targets = []

        def fake_collect(targets, persist_checkpoints=True):
            seen_targets.extend(name for name, _fetch in targets)
            return rows, [], []

        with patch.object(
            merge, "TARGETS",
            (("experian", lambda: []), ("infovagas", lambda: [])),
        ), patch.object(
            merge, "TARGET_NAMES", {"experian", "infovagas"}
        ), patch.object(
            merge, "OPTIONAL_EMPTY_SOURCES", set()
        ), patch.object(
            merge.storage, "local_today", return_value=date(2026, 9, 30)
        ), patch.object(pipeline, "collect", side_effect=fake_collect):
            collected, counts, failed = merge.collect_rows()

        self.assertIn("infovagas", pipeline.PAUSED_SOURCES)
        self.assertEqual(seen_targets, ["experian"])
        self.assertEqual([row["native_id"] for row in collected], ["fresh"])
        self.assertEqual(counts, {"experian": 1})
        self.assertEqual(failed, [])

    def test_partial_merge_replaces_only_healthy_sources_and_keeps_failed_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "jobs.db"
            json_path = root / "vagas.json"
            fit_path = root / "fit.json"
            conn = storage.connect(str(db_path))
            storage.upsert(conn, [
                sample("experian", "stale"),
                sample("digisystem", "previous"),
            ], today="2026-09-20")
            conn.close()
            json_path.write_text(json.dumps({
                "count": 2,
                "failed_sources": ["experian", "digisystem", "legacy-source"],
                "collected_source_counts": {"experian": 1, "digisystem": 1},
            }), encoding="utf-8")

            result = merge.merge_catalog(
                [sample("experian", "fresh"), sample("digisystem", "partial")],
                {"experian": 1, "digisystem": 1},
                failed_sources=["digisystem"],
                db_path=db_path,
                json_path=json_path,
                fit_path=fit_path,
            )

            conn = storage.connect(str(db_path))
            records = conn.execute(
                "SELECT source, job_uid FROM jobs ORDER BY source, job_uid"
            ).fetchall()
            conn.close()
            payload = json.loads(json_path.read_text(encoding="utf-8"))

        self.assertEqual(records, [
            ("digisystem", "digisystem:partial"),
            ("digisystem", "digisystem:previous"),
            ("experian", "experian:fresh"),
        ])
        self.assertEqual(payload["failed_sources"], ["digisystem", "legacy-source"])
        self.assertEqual(result["removed"], {"experian": 1})

    def test_partial_merge_keeps_catalog_untouched_when_no_feed_is_healthy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "jobs.db"
            json_path = root / "vagas.json"
            fit_path = root / "fit.json"
            conn = storage.connect(str(db_path))
            storage.upsert(conn, [sample("digisystem", "previous")])
            conn.close()
            original_json = json.dumps({
                "count": 1,
                "failed_sources": [],
            })
            json_path.write_text(original_json, encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "nenhuma fonte dinâmica saudável"):
                merge.merge_catalog(
                    [],
                    {"digisystem": 1},
                    failed_sources=["digisystem"],
                    db_path=db_path,
                    json_path=json_path,
                    fit_path=fit_path,
                )

            conn = storage.connect(str(db_path))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
            conn.close()
            self.assertEqual(json_path.read_text(encoding="utf-8"), original_json)

    def test_count_mismatch_marks_only_that_feed_failed_and_preserves_its_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "jobs.db"
            json_path = root / "vagas.json"
            fit_path = root / "fit.json"
            conn = storage.connect(str(db_path))
            storage.upsert(conn, [
                sample("experian", "stale"),
                sample("digisystem", "previous"),
            ], today="2026-09-20")
            conn.close()
            json_path.write_text(json.dumps({
                "count": 2,
                "failed_sources": [],
                "collected_source_counts": {},
            }), encoding="utf-8")

            result = merge.merge_catalog(
                [sample("experian", "fresh"), sample("digisystem", "partial")],
                {"experian": 1, "digisystem": 2},
                db_path=db_path,
                json_path=json_path,
                fit_path=fit_path,
            )

            conn = storage.connect(str(db_path))
            digisystem_uids = [row[0] for row in conn.execute(
                "SELECT job_uid FROM jobs WHERE source = 'digisystem' ORDER BY job_uid"
            ).fetchall()]
            conn.close()
            payload = json.loads(json_path.read_text(encoding="utf-8"))

        self.assertEqual(digisystem_uids, ["digisystem:partial", "digisystem:previous"])
        self.assertEqual(payload["failed_sources"], ["digisystem"])
        self.assertEqual(result["removed"], {"experian": 1})

    def test_dbc_active_feed_discards_release_date_over_six_months_old(self):
        rows, dropped = pipeline.discard_old_publications(
            [sample("dbccompany", "old", published="2021-01-07")],
            "2026-06-25",
            today="2026-08-25",
        )
        self.assertEqual(len(rows), 0)
        self.assertEqual(dropped, 1)

    def test_mindsight_active_feeds_keep_old_publication_dates(self):
        rows, dropped = pipeline.discard_old_publications(
            [
                sample("liquidz", "old-liquidz", published="2026-07-07"),
                sample("pontotel", "old-pontotel", published="2026-07-07"),
            ],
            "2026-07-08",
            today="2026-09-08",
        )
        self.assertEqual(
            {row["source"] for row in rows},
            {"liquidz", "pontotel"},
        )
        self.assertEqual(dropped, 0)

    def test_fit_merge_preserves_existing_jobs(self):
        description = (
            "Requisitos: experiência com SQL e APIs REST para suporte de sistemas. "
            "Diferenciais: conhecimento em Linux. "
            "A pessoa atuará em incidentes e documentação da operação."
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            existing = root / "fit.json"
            existing.write_text(json.dumps({
                "schema_version": 1,
                "generated_at": "2026-08-24T00:00:00+00:00",
                "count": 1,
                "terms": ["Termo antigo"],
                "jobs": {"https://example.com/old": {"m": [0], "p": [], "c": [], "x": [], "q": 20}},
            }), encoding="utf-8")
            changed, total = merge.merge_fit_index(
                [sample("digisystem", "1", description=description)], existing
            )
            payload = json.loads(existing.read_text(encoding="utf-8"))
            self.assertEqual(changed, 1)
            self.assertEqual(total, 2)
            self.assertIn("https://example.com/old", payload["jobs"])
            self.assertIn("https://example.com/digisystem/1", payload["jobs"])

    def test_snapshot_export_keeps_old_dbc_when_current_feed_succeeds(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(conn, [sample("dbccompany", "old", published="2026-02-25")], today="2026-08-25")
            output = Path(temporary) / "vagas.json"
            count, _ = storage.export_snapshot(
                conn, str(output), today="2026-08-25", source_counts={"dbccompany": 2}
            )
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 1)
            self.assertEqual(payload["source_counts"], {"dbccompany": 1})
            conn.close()

    def test_partial_snapshot_guard_rejects_batch_only_publication(self):
        with self.assertRaisesRegex(RuntimeError, "redução insegura"):
            merge.ensure_snapshot_not_shrunk(48946, 5139)

    def test_partial_snapshot_guard_allows_normal_variation(self):
        merge.ensure_snapshot_not_shrunk(48946, 30000)

    def test_prune_keeps_old_dbc_when_current_feed_succeeds(self):
        with tempfile.TemporaryDirectory() as temporary:
            conn = storage.connect(str(Path(temporary) / "jobs.db"))
            storage.upsert(
                conn,
                [sample("dbccompany", "old", published="2026-02-25")],
                today="2026-08-25",
            )
            removed = storage.prune(
                conn,
                today="2026-08-25",
                active_feed_sources={"dbccompany"},
            )
            self.assertEqual(removed, 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM jobs WHERE source = 'dbccompany'").fetchone()[0],
                1,
            )
            conn.close()

    def test_partial_merge_preserves_previous_day_gupy_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "jobs.db"
            json_path = root / "vagas.json"
            fit_path = root / "fit.json"
            conn = storage.connect(str(db_path))
            gupy_row = sample("gupy", "g1", published="2026-09-25")
            gupy_row.update({
                "source_status": "public_search",
                "source_type": "vacancy_type_effective",
                "source_publication_type": "candidate_mcp",
            })
            storage.upsert(
                conn,
                [gupy_row, sample("experian", "stale", published="2026-09-25")],
                today="2026-09-29",
            )
            conn.close()
            json_path.write_text(json.dumps({
                "count": 2,
                "failed_sources": [],
                "collected_source_counts": {"gupy": 1, "experian": 1},
            }), encoding="utf-8")

            with patch.object(merge.storage, "local_today", return_value=date(2026, 9, 30)):
                merge.merge_catalog(
                    [sample("experian", "fresh", published="2026-09-30")],
                    {"experian": 1},
                    db_path=db_path,
                    json_path=json_path,
                    fit_path=fit_path,
                )

            payload = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["source_counts"].get("gupy"), 1)
        self.assertEqual(payload["source_counts"].get("experian"), 1)

    def test_collect_rows_sanitizes_future_publication_dates(self):
        future_row = sample("experian", "future-1", published="2026-10-05")
        with patch.object(
            merge, "TARGETS", (("experian", lambda: []),)
        ), patch.object(merge, "TARGET_NAMES", {"experian"}), patch.object(
            merge, "OPTIONAL_EMPTY_SOURCES", set()
        ), patch.object(
            merge.storage, "local_today", return_value=date(2026, 9, 30)
        ), patch.object(
            pipeline, "collect", return_value=([future_row], [], [])
        ):
            collected, _counts, _failed = merge.collect_rows()

        self.assertEqual(len(collected), 1)
        self.assertEqual(collected[0]["published_date"], "")

    def test_maybe_vacuum_reclaims_freelist_pages_when_threshold_exceeded(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            conn = storage.connect(str(db_path))
            rows = [
                {
                    **sample("experian", f"job-{idx}", published="2026-09-25"),
                    "description": ("x" * 4000) + str(idx),
                }
                for idx in range(200)
            ]
            storage.upsert(conn, rows, today="2026-09-29")
            conn.execute("DELETE FROM jobs WHERE job_uid NOT LIKE '%job-0'")
            conn.commit()
            freelist_before = conn.execute("PRAGMA freelist_count").fetchone()[0]
            self.assertGreater(freelist_before, 0)

            result = storage.maybe_vacuum(conn, min_freelist_ratio=0.15)
            self.assertTrue(result["vacuumed"])
            self.assertEqual(conn.execute("PRAGMA freelist_count").fetchone()[0], 0)

            second = storage.maybe_vacuum(conn, min_freelist_ratio=0.15)
            self.assertFalse(second["vacuumed"])
            conn.close()


if __name__ == "__main__":
    unittest.main()
