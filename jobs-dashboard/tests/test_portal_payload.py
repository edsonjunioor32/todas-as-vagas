# -*- coding: utf-8 -*-
"""Testes do payload leve do portal (portal-index.json + portal-details/)."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))

import glassdoor  # noqa: E402
import portal_payload  # noqa: E402
import storage  # noqa: E402
import validate_snapshot  # noqa: E402


def _sample_snapshot(count: int = 5) -> dict:
    companies = ["Acme", "Beta", "Gamma"]
    sources = ["gupy", "inhire"]
    return {
        "schema_version": 4,
        "generated_at": "2026-12-13T12:00:00+00:00",
        "generated_date": "2026-12-13",
        "fresh_days": 3,
        "max_age_months": 2,
        "publication_cutoff": storage.publication_cutoff("2026-12-13", 2),
        "count": count,
        "companies": len(companies),
        "failed_sources": [],
        "paused_sources": [],
        "source_warning_after_hours": 24,
        "source_last_success_at": {"gupy": "2026-12-13T12:00:00+00:00"},
        "source_failure_started_at": {},
        "dict": {
            "source": sources,
            "company": companies,
            "area": ["TI e Desenvolvimento"],
            "seniority": ["Pleno"],
            "work_model": ["remote", "hybrid"],
            "market": ["BR"],
            "country": ["BR"],
            "currency": ["BRL"],
        },
        "jobs": {
            "title": [f"Cargo {i}" for i in range(count)],
            "src": [i % len(sources) for i in range(count)],
            "cmp": [i % len(companies) for i in range(count)],
            "area": [0] * count,
            "sen": [0] * count,
            "wm": [i % 2 for i in range(count)],
            "mk": [0] * count,
            "co": [0] * count,
            "city": ["São Paulo, SP" if i % 2 == 0 else "Curitiba, PR" for i in range(count)],
            "pub": [f"2026-12-{(10 + (i % 4)):02d}" for i in range(count)],
            "seen": ["2026-12-13"] * count,
            "exp": [""] * count,
            "url": [f"https://example.com/jobs/{i}" for i in range(count)],
            "np": [1] * count,
            "sk": [f"Python · SQL {i}" for i in range(count)],
            "smin": [5000.0 if i == 0 else None for i in range(count)],
            "smax": [8000.0 if i == 0 else None for i in range(count)],
            "cur": [0] * count,
            "pcd": [1 if i % 2 == 0 else 0 for i in range(count)],
            "blind": [1 if i == 1 else 0 for i in range(count)],
            "ct": ["CLT" if i % 2 == 0 else "PJ" for i in range(count)],
            "status": ["published"] * count,
            "type": ["vacancy_type_effective"] * count,
            "publication_type": ["external"] * count,
            "gdr": [4.4 if (i % 3) == 0 else None for i in range(count)],
            "gdc": [150 if (i % 3) == 0 else None for i in range(count)],
            "gdu": [
                "https://www.glassdoor.com.br/Avaliacoes/Acme-E1.htm" if (i % 3) == 0 else None
                for i in range(count)
            ],
            "gdt": ["2026-12-12" if (i % 3) == 0 else None for i in range(count)],
            "gfr": [None] * count,
            "gfu": [None] * count,
            "gft": [None] * count,
        },
    }


class PortalPayloadTests(unittest.TestCase):
    def test_build_and_validate_splits_chunks_sorts_recent_first_and_dedupes_glassdoor(self):
        snapshot = _sample_snapshot(5)
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            metrics = portal_payload.build_portal_payload(snapshot, data_dir, chunk_size=2)
            self.assertEqual(metrics["count"], 5)
            self.assertEqual(metrics["chunk_count"], 3)

            validated = portal_payload.validate_portal_payload(data_dir, expected_count=5)
            self.assertEqual(validated["chunk_count"], 3)

            index_data = json.loads((data_dir / "portal-index.json").read_text(encoding="utf-8"))
            self.assertEqual(index_data["schema_version"], 1)
            self.assertEqual(index_data["detail_chunk_size"], 2)
            self.assertEqual(index_data["detail_chunk_count"], 3)
            # Mais recente (2026-12-13 -> original index 3) deve vir primeiro no chunk-000
            self.assertEqual(index_data["jobs"]["title"][0], "Cargo 3")
            self.assertIn("city", index_data["dict"])
            self.assertIn("pub", index_data["dict"])
            self.assertIn("ct", index_data["dict"])
            self.assertIn("seen", index_data["dict"])
            self.assertNotIn("url", index_data["jobs"])
            self.assertNotIn("status", index_data["jobs"])
            # Glassdoor deduplicado por empresa (cmp=0 -> Acme)
            self.assertEqual(
                index_data["company_glassdoor"]["0"],
                [4.4, 150, "https://www.glassdoor.com.br/Avaliacoes/Acme-E1.htm", "2026-12-12"],
            )

            chunk0 = json.loads((data_dir / "portal-details" / "chunk-000.json").read_text(encoding="utf-8"))
            self.assertEqual(chunk0["start"], 0)
            self.assertEqual(chunk0["count"], 2)
            self.assertEqual(chunk0["url"][0], "https://example.com/jobs/3")

    def test_rebuild_removes_orphan_chunks_when_count_shrinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            portal_payload.build_portal_payload(_sample_snapshot(5), data_dir, chunk_size=2)
            self.assertTrue((data_dir / "portal-details" / "chunk-002.json").is_file())

            portal_payload.build_portal_payload(_sample_snapshot(2), data_dir, chunk_size=2)
            self.assertFalse((data_dir / "portal-details" / "chunk-002.json").exists())
            self.assertFalse((data_dir / "portal-details" / "chunk-001.json").exists())
            portal_payload.validate_portal_payload(data_dir, expected_count=2)

    def test_validate_rejects_budget_overflow_and_private_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            portal_payload.build_portal_payload(_sample_snapshot(4), data_dir, chunk_size=2)
            with self.assertRaisesRegex(ValueError, "orçamento bruto"):
                portal_payload.validate_portal_payload(
                    data_dir, expected_count=4, max_index_raw_mb=0.0001
                )
            with self.assertRaisesRegex(ValueError, "chunk de detalhe"):
                portal_payload.validate_portal_payload(
                    data_dir, expected_count=4, max_chunk_raw_kb=0.01
                )

            chunk0_path = data_dir / "portal-details" / "chunk-000.json"
            chunk0 = json.loads(chunk0_path.read_text(encoding="utf-8"))
            chunk0["description"] = "segredo"
            chunk0_path.write_text(json.dumps(chunk0), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "campos privados proibidos"):
                portal_payload.validate_portal_payload(data_dir, expected_count=4)

    def test_glassdoor_update_snapshot_file_rebuilds_portal_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            snapshot_path = data_dir / "vagas.json"
            snapshot = _sample_snapshot(3)
            snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
            cache = {
                "profiles": {},
                "catalog_profiles": {
                    "beta": {
                        "company_names": ["Beta"],
                        "rating": 4.1,
                        "review_count": 88,
                        "url": "https://www.glassdoor.com.br/Avaliacoes/Beta-E99.htm",
                        "checked_at": "2026-12-13",
                    }
                },
            }
            changed, _ = glassdoor.update_snapshot_file(snapshot_path, cache)
            self.assertTrue(changed)
            self.assertTrue((data_dir / "portal-index.json").is_file())
            index_data = json.loads((data_dir / "portal-index.json").read_text(encoding="utf-8"))
            self.assertEqual(index_data["company_glassdoor"]["1"][0], 4.1)

    def test_validate_snapshot_enforces_portal_payload_when_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            snapshot_path = data_dir / "vagas.json"
            snapshot = _sample_snapshot(3)
            snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

            stderr = io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", snapshot_path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": "", "REQUIRE_PORTAL_PAYLOAD": "1"},
                clear=False,
            ), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    validate_snapshot.main()
            self.assertIn("payload leve do portal inválido", stderr.getvalue())

            portal_payload.build_portal_payload(snapshot, data_dir, chunk_size=2)
            stdout = io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", snapshot_path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": "", "REQUIRE_PORTAL_PAYLOAD": "1"},
                clear=False,
            ), contextlib.redirect_stdout(stdout):
                validate_snapshot.main()
            self.assertIn("portal-index:", stdout.getvalue())

    def test_validate_rejects_path_traversal_details_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            portal_payload.build_portal_payload(_sample_snapshot(2), data_dir, chunk_size=2)
            index_path = data_dir / "portal-index.json"
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
            for bad_dir in ("../fora", "/etc", "a/b"):
                index_data["details_dir"] = bad_dir
                index_path.write_text(json.dumps(index_data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "details_dir"):
                    portal_payload.validate_portal_payload(data_dir, expected_count=2)

    def test_glassdoor_unchanged_snapshot_still_builds_missing_portal_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            snapshot_path = data_dir / "vagas.json"
            snapshot = _sample_snapshot(2)
            cache = {"profiles": {}, "catalog_profiles": {}}
            enriched, _ = glassdoor.enrich_snapshot(snapshot, cache)
            snapshot_path.write_text(json.dumps(enriched), encoding="utf-8")
            changed, _ = glassdoor.update_snapshot_file(snapshot_path, cache)
            self.assertFalse(changed)
            self.assertTrue((data_dir / "portal-index.json").is_file())
            portal_payload.validate_portal_payload(data_dir, expected_count=2)

    def test_sync_portal_payload_copies_index_and_prunes_stale_chunks(self):
        with tempfile.TemporaryDirectory() as src_tmp, tempfile.TemporaryDirectory() as dst_tmp:
            src_dir = Path(src_tmp)
            dst_dir = Path(dst_tmp)
            portal_payload.build_portal_payload(_sample_snapshot(5), dst_dir, chunk_size=2)
            self.assertTrue((dst_dir / "portal-details" / "chunk-002.json").is_file())

            portal_payload.build_portal_payload(_sample_snapshot(2), src_dir, chunk_size=2)
            portal_payload.sync_portal_payload(src_dir, dst_dir)
            self.assertFalse((dst_dir / "portal-details" / "chunk-002.json").exists())
            portal_payload.validate_portal_payload(dst_dir, expected_count=2)


if __name__ == "__main__":
    unittest.main()
