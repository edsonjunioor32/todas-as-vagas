# -*- coding: utf-8 -*-
"""Testes de regressão para otimizações de storage, _http, _detail_cache e seed InHire."""
from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))

import storage  # noqa: E402
from sources import _detail_cache, _http, compleo, quickin, recrut_ai, totvs  # noqa: E402


class StoragePerfTests(unittest.TestCase):
    def test_connect_creates_volume_and_detail_cache_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = storage.connect(str(Path(tmp) / "jobs.db"))
            indexes = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
            conn.close()
        self.assertIn("idx_source_volume_source_observed", indexes)
        self.assertIn("idx_detail_cache_fetched", indexes)

    def test_export_snapshot_calls_backfill_at_most_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            out_path = Path(tmp) / "vagas.json"
            conn = storage.connect(str(db_path))
            storage.upsert(conn, [{
                "source": "demo",
                "native_id": "1",
                "title": "Dev",
                "company": "Acme",
                "city": "São Paulo",
                "country": "BR",
                "market": "BR",
                "published_date": "2026-12-08",
                "url": "https://example.com/1",
            }], today="2026-12-08")
            with patch.object(
                storage, "backfill_source_health", wraps=storage.backfill_source_health
            ) as spy:
                storage.export_snapshot(conn, str(out_path), today="2026-12-08")
            conn.close()
        self.assertLessEqual(spy.call_count, 1)

    def test_reconcile_greenhouse_boards_is_linear_in_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = storage.connect(str(Path(tmp) / "jobs.db"))
            jobs = [
                {
                    "source": "greenhouse",
                    "native_id": f"b{i}-1",
                    "title": "Dev",
                    "company": f"Board {i}",
                    "city": "São Paulo",
                    "country": "BR",
                    "market": "BR",
                    "published_date": "2026-12-08",
                    "url": f"https://boards.greenhouse.io/board{i}/jobs/1",
                }
                for i in range(10)
            ]
            storage.upsert(conn, jobs, today="2026-12-08")
            health = {
                "boards": {
                    f"board{i}": {"status": "ok", "uids": [f"greenhouse:b{i}-1"]}
                    for i in range(10)
                }
            }
            with patch.object(
                storage,
                "greenhouse_board_from_url",
                wraps=storage.greenhouse_board_from_url,
            ) as spy:
                removed = storage.reconcile_greenhouse_boards(conn, health)
            conn.close()
        self.assertEqual(removed, 0)
        # 10 candidates × 10 boards would be 100 in O(B*N); O(N) calls it 10 times.
        self.assertLessEqual(spy.call_count, 10)

    def test_source_volume_alerts_uses_single_range_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = storage.connect(str(Path(tmp) / "jobs.db"))
            sources = [f"src{i}" for i in range(25)]
            for day in range(1, 5):
                ts = f"2026-12-0{day}T12:00:00+00:00"
                storage.record_source_volumes(conn, {s: 100 for s in sources}, sources, observed_at=ts)
            conn.commit()
            query_count = 0

            def trace(sql):
                nonlocal query_count
                if "source_volume" in sql:
                    query_count += 1

            conn.set_trace_callback(trace)
            alerts = storage.source_volume_alerts(
                conn,
                {s: 10 if s == "src0" else 100 for s in sources},
                sources,
                observed_at="2026-12-06T12:00:00+00:00",
            )
            conn.set_trace_callback(None)
            conn.close()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["source"], "src0")
        self.assertEqual(query_count, 1)


class HttpPerfTests(unittest.TestCase):
    def test_http_requests_gzip_and_decompresses_response(self):
        compressed = gzip.compress(b'{"ok": true}')
        resp = MagicMock()
        resp.status = 200
        resp.headers = {"Content-Encoding": "gzip"}
        resp.read.return_value = compressed
        resp.__enter__.return_value = resp

        with patch.object(_http.urllib.request, "urlopen", return_value=resp) as mock_open:
            data = _http.get_json("https://example.com/api", retries=1)
        self.assertEqual(data, {"ok": True})
        req = mock_open.call_args.args[0]
        self.assertIn("gzip", req.headers.get("Accept-encoding", "").casefold())

    def test_http_rejects_oversized_response(self):
        resp = MagicMock()
        resp.status = 200
        resp.headers = {}
        resp.read.return_value = b"a" * 128
        resp.__enter__.return_value = resp

        with patch.object(_http.urllib.request, "urlopen", return_value=resp):
            with self.assertRaises(RuntimeError):
                _http.get_text("https://example.com/huge", retries=1, max_bytes=64)

    def test_keepalive_opener_handles_200_gzip_302_redirect_304_and_404(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                return None

            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/target")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/target":
                    body = gzip.compress(b'{"redirected": true}')
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/etag":
                    if self.headers.get("If-None-Match") == '"v1"':
                        self.send_response(304)
                        self.send_header("ETag", '"v1"')
                        self.end_headers()
                        return
                    body = b'{"cached": 1}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("ETag", '"v1"')
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = b"not found"
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            self.assertEqual(
                _http.get_json(f"{base}/redirect", retries=1),
                {"redirected": True},
            )
            with tempfile.TemporaryDirectory() as tmp:
                cache_file = Path(tmp) / "etag.json"
                self.assertEqual(
                    _http.get_json(f"{base}/etag", retries=1, cache_file=str(cache_file)),
                    {"cached": 1},
                )
                self.assertEqual(
                    _http.get_json(f"{base}/etag", retries=1, cache_file=str(cache_file)),
                    {"cached": 1},
                )
            with self.assertRaises(_http.urllib.error.HTTPError) as ctx:
                _http.get_text(f"{base}/missing", retries=1)
            self.assertEqual(ctx.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()


class DetailCacheRolloutTests(unittest.TestCase):
    def tearDown(self):
        _detail_cache.stop()

    def test_totvs_quickin_recrutai_compleo_reuse_detail_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            conn = storage.connect(str(db_path))
            conn.close()
            _detail_cache.start(str(db_path), now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc))

            # 1. TOTVS
            totvs_html = (
                "<html><body>"
                '<p class="job-opportunity__subtitle">Remoto | São Paulo - SP</p>'
                '<div data-cy="mobile-regime">CLT</div>'
                "</body></html>"
            )
            with patch.object(totvs, "get_text", return_value=totvs_html) as gt:
                row1 = {"native_id": "totvs:1", "url": "https://totvs.example/1", "work_model": "", "city": "", "state": "", "contract_types": []}
                _, ok1 = totvs._enrich(dict(row1))
                _, ok2 = totvs._enrich(dict(row1))
            self.assertTrue(ok1)
            self.assertTrue(ok2)
            self.assertEqual(gt.call_count, 1)

            # 2. Quickin
            quickin_html = (
                "<html><body><h1>Engenheiro Python</h1><h5>CLT, São Paulo - SP, Remoto</h5>"
                "<p>Descrição completa da vaga de Python com muitos detalhes importantes.</p></body></html>"
            )
            q_url = "https://jobs.quickin.io/infovagas/jobs/abc123456789"
            with patch.object(quickin, "get_text", return_value=quickin_html) as gt:
                q1 = quickin._fetch_detail(q_url, "Engenheiro Python")
                q2 = quickin._fetch_detail(q_url, "Engenheiro Python")
            self.assertIsNotNone(q1)
            self.assertIsNotNone(q2)
            self.assertEqual(q2["title"], q1["title"])
            self.assertEqual(q2["work_model"], "remote")
            self.assertEqual(gt.call_count, 1)

            # 3. Recrut.AI
            recrut_html = (
                '<html><head><script type="application/ld+json">'
                '{"@type":"JobPosting","title":"Analista de Dados","datePosted":"2026-12-01",'
                '"description":"Descrição completa","hiringOrganization":{"name":"Petlove"},'
                '"jobLocationType":"TELECOMMUTE","employmentType":"CLT"}'
                "</script></head><body></body></html>"
            )
            r_url = "https://petlove.jobs.recrut.ai/job/ABC123"
            with patch.object(recrut_ai, "get_text", return_value=recrut_html) as gt:
                r1 = recrut_ai._parse_detail("petlove", "Petlove", r_url)
                r2 = recrut_ai._parse_detail("petlove", "Petlove", r_url)
            self.assertIsNotNone(r1)
            self.assertIsNotNone(r2)
            self.assertEqual(r2["title"], "Analista de Dados")
            self.assertEqual(gt.call_count, 1)

            # 4. Compleo
            compleo_html = (
                '<html><head><script id="__NEXT_DATA__" type="application/json">'
                + json.dumps({
                    "props": {
                        "pageProps": {
                            "jobViewData": {
                                "pk": "JOB:999",
                                "title": "Dev Fullstack",
                                "isAvailableOnCareersSite": True,
                                "location": {
                                    "city": {"label": "Curitiba", "uf": "PR"},
                                    "country": {"label": "Brasil"},
                                },
                                "workingModel": {"label": "Remoto"},
                                "employmentType": {"label": "CLT"},
                                "openingDate": "2026-12-01",
                                "description": "Descrição privada",
                            }
                        }
                    }
                })
                + "</script></head><body></body></html>"
            )
            c_url = "https://jobs.compleo.app/mootit/jobdetail/999"
            with patch.object(compleo, "get_text", return_value=compleo_html) as gt:
                c1 = compleo._compleo_row("mootit", c_url, "Moot It")
                c2 = compleo._compleo_row("mootit", c_url, "Moot It")
            self.assertIsNotNone(c1)
            self.assertIsNotNone(c2)
            self.assertEqual(c2["title"], "Dev Fullstack")
            self.assertEqual(gt.call_count, 1)


class InHireSeedHygieneTests(unittest.TestCase):
    def test_seed_has_no_percent_encoded_2f_duplicates_but_keeps_2future(self):
        seed = json.loads((ROOT / "busca_vagas" / "inhire_tenants_seed.json").read_text(encoding="utf-8"))
        slugs = {entry["slug"] for entry in seed}
        self.assertIn("2future", slugs)
        for bad in (
            "2fadvbox", "2fcactus", "2fcielo", "2fcobli", "2flabwarebrasil",
            "2fmagazineluiza", "2fpeers", "2fradix", "2fseazone", "2fseventh",
            "2fsharepeoplehub", "2fv360", "2fvintglobal", "2fwestwing",
        ):
            self.assertNotIn(bad, slugs)


if __name__ == "__main__":
    unittest.main()
