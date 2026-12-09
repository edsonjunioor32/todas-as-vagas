# -*- coding: utf-8 -*-
"""Testes de regressão da Fase 3 para o hardening da base privada de descrições."""
from __future__ import annotations

import http.client
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import collector_descriptions as cd  # noqa: E402
import description_crawler  # noqa: E402
import description_quality  # noqa: E402
import description_report  # noqa: E402
import description_store  # noqa: E402
import inhire_descriptions  # noqa: E402


LONG_DESC = "Responsabilidades e requisitos completos da oportunidade de engenharia. " * 12


class _FakeHttpResponse:
    def __init__(self, payload: bytes, *, status: int = 200, content_type: str = "application/json") -> None:
        self._buffer = io.BytesIO(payload)
        self.status = status
        self.headers = {"Content-Type": content_type}

    def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class Phase3PrivateDescriptionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "descriptions.sqlite3"
        self.connection = description_store.connect(self.db_path)

    def tearDown(self) -> None:
        self.connection.close()
        self.tmp.cleanup()

    def test_collector_cache_retains_entries_within_ttl_across_runs(self) -> None:
        """Cache de unmatched não pode expirar em 0s por clamp de _after()."""
        url = "https://himalayas.app/companies/acme/jobs/backend"
        registry = [(
            "himalayas",
            lambda: [{"source": "himalayas", "native_id": url, "url": url, "description": LONG_DESC}],
        )]
        first = cd.ingest(
            self.connection, registry, min_chars=120, refresh_after_days=30, dry_run=False
        )
        self.assertEqual(first["cached_unmatched"], 1)

        # Retroage seen_at em 1 dia (ainda bem dentro dos 14 dias de TTL)
        one_day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
        self.connection.execute(
            "UPDATE collector_description_cache SET seen_at = ?", (one_day_ago,)
        )
        self.connection.commit()

        # Segunda execução sem a vaga no manifesto ainda: cache DEVE sobreviver!
        second = cd.ingest(
            self.connection, [("himalayas", lambda: [])], min_chars=120, refresh_after_days=30, dry_run=False
        )
        self.assertEqual(second["cache_pruned"], 0)
        self.assertEqual(second["cache_waiting"], 1)

        # Quando passar do TTL (>14 dias), deve expirar
        expired = (datetime.now(timezone.utc) - timedelta(days=cd.CACHE_TTL_DAYS + 1)).replace(microsecond=0).isoformat()
        self.connection.execute(
            "UPDATE collector_description_cache SET seen_at = ?", (expired,)
        )
        self.connection.commit()
        third = cd.ingest(
            self.connection, [("himalayas", lambda: [])], min_chars=120, refresh_after_days=30, dry_run=False
        )
        self.assertEqual(third["cache_pruned"], 1)
        self.assertEqual(third["cache_waiting"], 0)

    def test_collector_should_replace_preserves_usable_stale_or_robots_description(self) -> None:
        """Descrição utilizável (>=300 chars) em status stale/robots_denied não pode ser sobrescrita por resumo curto."""
        self.assertFalse(cd.should_replace({"status": "stale", "size": 1200}, "Resumo curto da API" * 10))
        self.assertFalse(cd.should_replace({"status": "robots_denied", "size": 900}, "Resumo curto da API" * 10))
        self.assertFalse(cd.should_replace({"status": "gone", "size": 500}, "Resumo curto da API" * 10))
        # Linha vazia continua sendo preenchida normalmente
        self.assertTrue(cd.should_replace({"status": "http_404", "size": 0}, "Descrição da API" * 15))
        # Linha curta (<300 chars) continua podendo ser melhorada por texto mais longo
        self.assertTrue(cd.should_replace({"status": "stale", "size": 150}, "Descrição muito mais completa " * 20))

    def test_collector_match_does_not_collide_across_hosts_with_same_path(self) -> None:
        """Mesmo path em hosts diferentes dentro da mesma fonte não pode colidir."""
        jobs = [
            {
                "source": "himalayas",
                "native_id": "https://empresa-a.example/vaga/1",
                "title": "Dev A",
                "company": "Empresa A",
                "url": "https://empresa-a.example/vaga/1",
            },
        ]
        description_store.sync_manifest(self.connection, jobs, seen_at=description_store.utc_now())
        index = cd.load_index(self.connection, {"himalayas"})

        wrong_host = {
            "source": "himalayas",
            "native_id": "other-id",
            "url": "https://empresa-b.example/vaga/1",
        }
        self.assertIsNone(cd.match(index, wrong_host))

    def test_description_quality_recognizes_accented_ptbr_sections_and_blocked_url(self) -> None:
        """Seções PT-BR com acento devem ser reconhecidas sem alterar character_count, e blocked_url é blocked."""
        text = (
            "Atribuições do cargo:\n"
            + ("Atuar no desenvolvimento de soluções escaláveis de engenharia. " * 12)
            + "\nQualificações e Experiência:\n"
            + ("Vivência em Python, SQL e arquitetura distribuída. " * 12)
            + "\nBenefícios e Localização:\nRemoto no Brasil."
        )
        assessment = description_quality.assess_row(
            {"status": "fetched", "description": text, "checked_at": description_store.utc_now()}
        )
        self.assertEqual(assessment.level, "complete_candidate")
        self.assertGreaterEqual(assessment.section_count, 4)

        # Singular com acento também conta
        singular_text = (
            "Atribuição principal:\n"
            + ("Responsável pela sustentação de sistemas críticos corporativos. " * 12)
            + "\nQualificação necessária:\n"
            + ("Experiências anteriores em ambientes de alta disponibilidade. " * 12)
        )
        singular_assessment = description_quality.assess_row(
            {"status": "fetched", "description": singular_text, "checked_at": description_store.utc_now()}
        )
        self.assertEqual(singular_assessment.level, "complete_candidate")
        self.assertGreaterEqual(singular_assessment.section_count, 2)

        blocked_url = description_quality.assess_row(
            {"status": "blocked_url", "description": "", "error": "host interno bloqueado"}
        )
        self.assertEqual(blocked_url.level, "blocked")

    def test_page_parser_handles_script_inside_nav_and_void_tag_with_job_class(self) -> None:
        """</script> dentro de <nav> não pode zerar skip_depth e <img class='job-description'> não vaza job_depth."""
        html_doc = """
        <html><body>
          <nav><script>var x = 1;</script><a href="/login">MENU_VAZADO</a></nav>
          <img class="job-description" src="banner.png" alt="banner">
          <p>TEXTO_FORA_DO_CONTAINER_DA_VAGA</p>
          <div class="job-description">Descrição legítima da vaga com detalhes reais.</div>
        </body></html>
        """
        parser = description_crawler.PageParser()
        parser.feed(html_doc)
        parser.close()
        body_text = " ".join(parser.body_parts)
        job_text = " ".join(parser.job_parts)
        self.assertNotIn("MENU_VAZADO", body_text)
        self.assertNotIn("TEXTO_FORA_DO_CONTAINER_DA_VAGA", job_text)
        self.assertIn("Descrição legítima", job_text)

    def test_description_store_due_clause_consistency_stale_backoff_and_robots_respect(self) -> None:
        """pending_jobs() e stats() compartilham DUE_WHERE_CLAUSE; stale respeita backoff; robots_denied com texto respeita backoff."""
        jobs = [
            {
                "source": "portal",
                "native_id": "stale-due",
                "title": "Stale vencido",
                "company": "Emp",
                "url": "https://example.com/stale-due",
            },
            {
                "source": "portal",
                "native_id": "stale-wait",
                "title": "Stale em backoff",
                "company": "Emp",
                "url": "https://example.com/stale-wait",
            },
            {
                "source": "portal",
                "native_id": "robots-with-text",
                "title": "Robots com texto antigo",
                "company": "Emp",
                "url": "https://example.com/robots-with-text",
            },
            {
                "source": "portal",
                "native_id": "old-parser-empty",
                "title": "Parser antigo vazio",
                "company": "Emp",
                "url": "https://example.com/old-parser-empty",
            },
        ]
        seen_at, _ = description_store.sync_manifest(self.connection, jobs)
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(days=5)).replace(microsecond=0).isoformat()
        very_old = "2020-01-01T00:00:00+00:00"
        recent = description_store.utc_now()

        # stale-due: checked_at recente (hoje), mas next_attempt_at vencido -> DEVE entrar no pending!
        self.connection.execute(
            "UPDATE job_descriptions SET description = ?, status = 'stale', checked_at = ?, next_attempt_at = ?, parser_version = ? WHERE native_id = 'stale-due'",
            (LONG_DESC, recent, past, description_store.PARSER_VERSION),
        )
        # stale-wait: checked_at antigo, mas em backoff futuro -> NÃO deve entrar ainda
        self.connection.execute(
            "UPDATE job_descriptions SET description = ?, status = 'stale', checked_at = ?, next_attempt_at = ?, parser_version = ? WHERE native_id = 'stale-wait'",
            (LONG_DESC, very_old, future, description_store.PARSER_VERSION),
        )
        # robots-with-text: tem texto salvo e checked_at antigo, mas robots_denied em backoff futuro -> NÃO deve burlar backoff!
        self.connection.execute(
            "UPDATE job_descriptions SET description = ?, status = 'robots_denied', checked_at = ?, next_attempt_at = ?, parser_version = ? WHERE native_id = 'robots-with-text'",
            (LONG_DESC, very_old, future, description_store.PARSER_VERSION),
        )
        # old-parser-empty: vazio com parser antigo e next_attempt_at futuro -> DEVE entrar em pending E stats!
        self.connection.execute(
            "UPDATE job_descriptions SET description = '', status = 'no_description', checked_at = ?, next_attempt_at = ?, parser_version = 'description-crawler-v1' WHERE native_id = 'old-parser-empty'",
            (recent, future),
        )
        self.connection.commit()

        pending_ids = [
            row["native_id"]
            for row in description_store.pending_jobs(self.connection, seen_at=seen_at)
        ]
        self.assertIn("stale-due", pending_ids)
        self.assertIn("old-parser-empty", pending_ids)
        self.assertNotIn("stale-wait", pending_ids)
        self.assertNotIn("robots-with-text", pending_ids)

        summary = description_store.stats(self.connection, seen_at=seen_at)
        self.assertEqual(summary["backlog_due_by_status"], {"no_description": 1, "stale": 1})

    def test_connect_creates_seen_pending_index_and_avoids_redundant_schema_write(self) -> None:
        """connect() cria idx_job_descriptions_seen_pending e não reescreve schema/user_version se já migrado."""
        idx = self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND name = 'idx_job_descriptions_seen_pending'"
        ).fetchone()
        self.assertIsNotNone(idx)
        data_version_before = self.connection.execute("PRAGMA data_version").fetchone()[0]
        second = description_store.connect(self.db_path)
        second.close()
        data_version_after = self.connection.execute("PRAGMA data_version").fetchone()[0]
        self.assertEqual(data_version_before, data_version_after)

    def test_quality_metrics_for_jobs_chunks_over_1000_uids_and_reads_http_status(self) -> None:
        """quality_metrics_for_jobs() faz chunking (>1000 UIDs) e inclui http_status/error para stale."""
        jobs = [
            {
                "source": "portal",
                "native_id": f"job-{i}",
                "title": f"Vaga {i}",
                "company": "Empresa",
                "url": f"https://example.com/jobs/{i}",
            }
            for i in range(1050)
        ]
        description_store.sync_manifest(self.connection, jobs)
        # Marca job-0 como stale + http_status 404 (gone) e job-1 como stale + http_status 503 (blocked)
        self.connection.execute(
            "UPDATE job_descriptions SET description = ?, status = 'stale', http_status = 404, error = 'HTTP 404' WHERE native_id = 'job-0'",
            (LONG_DESC,),
        )
        self.connection.execute(
            "UPDATE job_descriptions SET description = ?, status = 'stale', http_status = 503, error = 'HTTP 503' WHERE native_id = 'job-1'",
            (LONG_DESC,),
        )
        self.connection.commit()

        uids = [f"portal:job-{i}" for i in range(1050)]
        metrics = description_crawler.quality_metrics_for_jobs(self.connection, uids)
        self.assertEqual(metrics["quality"].get("gone"), 1)
        self.assertEqual(metrics["quality"].get("blocked"), 1)
        self.assertEqual(metrics["quality"].get("pending"), 1048)

    def test_interleave_by_host_round_robins_within_priority_tiers(self) -> None:
        """_interleave_by_host() distribui hosts em round-robin preservando prioridade (inhire -> vazios -> refresh)."""
        rows = [
            {"job_uid": "inhire:1", "source": "inhire", "description": "", "url": "https://a.inhire.app/1"},
            {"job_uid": "inhire:2", "source": "inhire", "description": "", "url": "https://a.inhire.app/2"},
            {"job_uid": "inhire:3", "source": "inhire", "description": "", "url": "https://b.inhire.app/1"},
            {"job_uid": "gupy:1", "source": "gupy", "description": "", "url": "https://x.gupy.io/1"},
            {"job_uid": "gupy:2", "source": "gupy", "description": "", "url": "https://x.gupy.io/2"},
            {"job_uid": "gupy:3", "source": "gupy", "description": "", "url": "https://y.gupy.io/1"},
            {"job_uid": "ref:1", "source": "gupy", "description": "ok", "url": "https://z.gupy.io/1"},
        ]
        ordered = description_crawler._interleave_by_host(rows)
        uids = [row["job_uid"] for row in ordered]
        # Tier 0 (inhire vazios): alterna a.inhire.app e b.inhire.app antes do segundo a.inhire.app
        self.assertEqual(uids[:3], ["inhire:1", "inhire:3", "inhire:2"])
        # Tier 1 (outros vazios): alterna x.gupy.io e y.gupy.io
        self.assertEqual(uids[3:6], ["gupy:1", "gupy:3", "gupy:2"])
        # Tier 2 (refresh): vem depois de todos os vazios
        self.assertEqual(uids[6:], ["ref:1"])

    def test_decode_catalog_only_rewrites_leading_http_scheme(self) -> None:
        """decode_catalog() não altera http:// que apareça em query strings."""
        payload = {
            "count": 1,
            "dict": {"source": ["gupy"], "company": ["Acme"]},
            "jobs": {
                "src": [0],
                "cmp": [0],
                "title": ["Eng"],
                "url": ["https://acme.gupy.io/jobs/1?next=http://legacy.example/cb"],
            },
        }
        rows = description_crawler.decode_catalog(payload)
        self.assertEqual(
            rows[0]["url"],
            "https://acme.gupy.io/jobs/1?next=http://legacy.example/cb",
        )

    def test_inhire_tenant_cache_reuses_resolved_tenant_and_handles_http_exception(self) -> None:
        """fetch_description(..., tenant_cache=cache) resolve o tenant só 1 vez e trata http.client.HTTPException."""
        tenant_cache: dict[str, str] = {}
        calls: list[str] = []
        responses = [
            _FakeHttpResponse(json.dumps({"subdomain": {"tenantId": "tenant-123"}}).encode("utf-8")),
            _FakeHttpResponse(json.dumps({"description": LONG_DESC}).encode("utf-8")),
            _FakeHttpResponse(json.dumps({"description": LONG_DESC}).encode("utf-8")),
        ]

        def fake_urlopen(request, timeout=0):
            calls.append(request.full_url)
            return responses.pop(0)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            r1 = inhire_descriptions.fetch_description(
                "https://objective.inhire.app/vagas/11111111-1111-1111-1111-111111111111",
                timeout=10,
                user_agent="test-agent",
                tenant_cache=tenant_cache,
            )
            r2 = inhire_descriptions.fetch_description(
                "https://objective.inhire.app/vagas/22222222-2222-2222-2222-222222222222",
                timeout=10,
                user_agent="test-agent",
                tenant_cache=tenant_cache,
            )
        self.assertEqual(r1.status, "fetched")
        self.assertEqual(r2.status, "fetched")
        self.assertEqual(len(calls), 3)  # 1 resolve + 2 job-posts
        self.assertEqual(tenant_cache.get("objective"), "tenant-123")

        with mock.patch(
            "urllib.request.urlopen",
            side_effect=http.client.IncompleteRead(b"partial"),
        ):
            r3 = inhire_descriptions.fetch_description(
                "https://objective.inhire.app/vagas/33333333-3333-3333-3333-333333333333",
                timeout=10,
                user_agent="test-agent",
                tenant_cache=tenant_cache,
            )
        self.assertEqual(r3.status, "network_error")

    def test_description_report_streams_rows_and_sets_busy_timeout(self) -> None:
        """description_report.build_report() faz streaming sem .fetchall() e _read_only_connection() define busy_timeout."""
        jobs = [
            {
                "source": "gupy",
                "native_id": "1",
                "title": "Dev",
                "company": "Acme",
                "url": "https://acme.gupy.io/jobs/1",
            }
        ]
        seen_at, _ = description_store.sync_manifest(self.connection, jobs)
        description_store.record_success(
            self.connection,
            {"job_uid": "gupy:1"},
            LONG_DESC,
            content_kind="jsonld",
        )

        # Verifica _read_only_connection() tem busy_timeout > 0
        ro = description_report._read_only_connection(self.db_path)
        try:
            busy_timeout = ro.execute("PRAGMA busy_timeout").fetchone()[0]
            self.assertGreaterEqual(int(busy_timeout), 30000)
            report = description_report.build_report(ro, seen_at=seen_at, sample_limit=0)
            self.assertEqual(report["total"], 1)
            self.assertEqual(report["with_description"], 1)
            self.assertEqual(report["description_bytes"], len(LONG_DESC.strip().encode("utf-8")))
            self.assertEqual(report["samples"], {})
        finally:
            ro.close()

        # Garante que build_report não usa .fetchall() nem ORDER BY quando sample_limit == 0
        source_code = Path(description_report.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".fetchall()", source_code)

    def test_crawler_does_not_double_count_non_decisive_inhire_failure(self) -> None:
        """Falha não decisiva do InHire seguida de falha no fetch_page só conta 1 em inhire_api_failed_attempts."""
        catalog_path = Path(self.tmp.name) / "vagas.json"
        catalog = {
            "count": 1,
            "dict": {"source": ["inhire"], "company": ["Objective"]},
            "jobs": {
                "src": [0],
                "cmp": [0],
                "title": ["Pessoa Desenvolvedora"],
                "url": ["https://objective.inhire.app/vagas/11111111-1111-1111-1111-111111111111"],
            },
        }
        catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
        captured = io.StringIO()
        argv = [
            "description_crawler.py",
            "--db", str(self.db_path),
            "--catalog", str(catalog_path),
            "--min-interval", "0",
            "--ignore-robots",
            "--disable-obscura-fallback",
        ]
        with (
            mock.patch.object(sys, "argv", argv),
            mock.patch.object(
                inhire_descriptions,
                "fetch_description",
                return_value=inhire_descriptions.InhireDescriptionResult(
                    status="http_503", http_status=503, error="HTTP 503"
                ),
            ),
            mock.patch.object(
                description_crawler,
                "fetch_page",
                side_effect=description_crawler.FetchError("http_503", "HTTP 503", http_status=503),
            ),
            mock.patch("sys.stdout", captured),
        ):
            description_crawler.main()
        output = captured.getvalue()
        metrics_line = [
            line for line in output.splitlines() if line.startswith("DESCRIPTION_CRAWLER_METRICS ")
        ][-1]
        metrics = json.loads(metrics_line.split("DESCRIPTION_CRAWLER_METRICS ", 1)[1])
        self.assertEqual(metrics["inhire_api_failed_attempts"], 1)


if __name__ == "__main__":
    unittest.main()
