# -*- coding: utf-8 -*-
"""Testes do contrato público v4 compartilhado e correções de drift UTC/BRT."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import merge_dynamic_portals  # noqa: E402
import preflight_catalog  # noqa: E402
import snapshot_contract  # noqa: E402
import storage  # noqa: E402
import validate_snapshot  # noqa: E402


def _make_valid_v4_snapshot(*, generated_date: str = "2026-12-08") -> dict:
    cutoff = storage.publication_cutoff(today=generated_date, max_age_months=2)
    return {
        "schema_version": 4,
        "generated_at": f"{generated_date}T15:00:00+00:00",
        "generated_date": generated_date,
        "max_age_months": 2,
        "publication_cutoff": cutoff,
        "count": 1,
        "companies": 1,
        "fresh_days": 3,
        "failed_sources": [],
        "source_counts": {"inhire": 1},
        "collected_source_counts": {"inhire": 1},
        "dict": {
            "source": ["inhire"],
            "company": ["Acme"],
            "area": ["TI e Desenvolvimento"],
            "seniority": ["Pleno"],
            "work_model": ["remote"],
            "market": ["BR"],
            "country": ["BR"],
            "currency": ["BRL"],
        },
        "jobs": {
            "title": ["Pessoa Desenvolvedora Python"],
            "src": [0],
            "cmp": [0],
            "area": [0],
            "sen": [0],
            "wm": [0],
            "mk": [0],
            "co": [0],
            "city": ["São Paulo, SP"],
            "pub": [generated_date],
            "seen": [generated_date],
            "exp": [""],
            "url": ["https://acme.inhire.app/vagas/11111111-1111-1111-1111-111111111111"],
            "np": [1],
            "sk": ["Python"],
            "smin": [None],
            "smax": [None],
            "cur": [0],
            "pcd": [0],
            "blind": [0],
            "ct": ["CLT"],
            "status": [""],
            "type": [""],
            "publication_type": [""],
        },
    }


class SnapshotContractTests(unittest.TestCase):
    def test_single_source_of_truth_constants_shared_across_validators(self) -> None:
        self.assertEqual(set(validate_snapshot.REQUIRED_COLUMNS), set(snapshot_contract.REQUIRED_COLUMNS))
        self.assertEqual(set(preflight_catalog.REQUIRED_COLUMNS), set(snapshot_contract.REQUIRED_COLUMNS))
        self.assertEqual(set(validate_snapshot.FORBIDDEN_KEYS), set(snapshot_contract.FORBIDDEN_KEYS))
        self.assertEqual(set(preflight_catalog.PRIVATE_KEYS), set(snapshot_contract.FORBIDDEN_KEYS))
        self.assertEqual(set(preflight_catalog.REQUIRED_DICTIONARIES), set(snapshot_contract.REQUIRED_DICTIONARIES))
        # Contrato v4 mínimo exigido pelos 4 consumidores (site, Telegram, botwhats, agente)
        consumer_columns = {"title", "src", "cmp", "area", "sen", "wm", "mk", "co", "city", "pub", "seen", "url", "np", "sk", "pcd", "ct"}
        self.assertTrue(consumer_columns.issubset(snapshot_contract.REQUIRED_COLUMNS))
        self.assertEqual(snapshot_contract.SNAPSHOT_SCHEMA_VERSION, 4)

    def test_shrinkage_guard_and_gupy_public_evidence_helpers(self) -> None:
        self.assertTrue(snapshot_contract.is_unsafe_snapshot_drop(10000, 4999))
        self.assertFalse(snapshot_contract.is_unsafe_snapshot_drop(10000, 5000))
        self.assertFalse(snapshot_contract.is_unsafe_snapshot_drop(5000, 1000))

        self.assertTrue(snapshot_contract.is_gupy_public_evidence("published", "external", "vacancy_type_effective", "Dev"))
        self.assertTrue(snapshot_contract.is_gupy_public_evidence("public_search", "candidate_mcp", "effective", "Dev"))
        self.assertFalse(snapshot_contract.is_gupy_public_evidence("published", "internal", "effective", "Dev"))
        self.assertFalse(snapshot_contract.is_gupy_public_evidence("published", "external", "vacancy_type_talent_pool", "Dev"))
        self.assertFalse(snapshot_contract.is_gupy_public_evidence("published", "external", "effective", "Banco de Talentos TI"))

    def test_preflight_generated_date_uses_brt_reference_not_utc(self) -> None:
        """Às 01:00 UTC (= 22:00 BRT do dia anterior), generated_date +2 dias em BRT deve ser rejeitada."""
        # 2026-12-09T01:00:00Z == 2026-12-08 22:00 BRT
        now_utc = datetime(2026, 12, 9, 1, 0, tzinfo=timezone.utc)
        snap = _make_valid_v4_snapshot(generated_date="2026-12-08")
        snap["generated_date"] = "2026-12-10"
        with self.assertRaises(preflight_catalog.PreflightError) as ctx:
            preflight_catalog.validate_shape(
                snap,
                Path("vagas.json"),
                minimum_count=1,
                expected_max_age_months=2,
                now=now_utc,
            )
        self.assertIn("generated_date está no futuro", str(ctx.exception))

    def test_validate_snapshot_uses_local_today_when_generated_date_missing(self) -> None:
        """Sem generated_date explícito, validate_snapshot usa storage.local_today() (BRT), não date.today() (UTC)."""
        brt_day = date(2026, 12, 8)  # terça-feira
        snap = _make_valid_v4_snapshot(generated_date=brt_day.isoformat())
        snap.pop("generated_date")
        with tempfile.TemporaryDirectory() as tmp:
            snap_path = Path(tmp) / "vagas.json"
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            with (
                mock.patch.object(validate_snapshot, "SNAPSHOT", snap_path),
                mock.patch.object(storage, "local_today", return_value=brt_day),
                mock.patch.dict("os.environ", {"PREVIOUS_SNAPSHOT_PATH": ""}),
            ):
                # Mesmo se date.today() fosse outro dia (ex.: UTC +1), local_today() vence
                validate_snapshot.main()

    def test_validate_snapshot_security_guards_reject_forbidden_keys_xss_and_http(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snap_path = Path(tmp) / "vagas.json"
            for mutator in (
                lambda d: d.__setitem__("description", "privado"),
                lambda d: d["jobs"].__setitem__("email", ["a@b.com"]),
                lambda d: d["jobs"]["title"].__setitem__(0, "Dev <script>alert(1)</script>"),
                lambda d: d["jobs"]["url"].__setitem__(0, "http://insecure.example/job/1"),
                lambda d: d["jobs"]["pub"].__setitem__(0, "2026-12-15"),
            ):
                snap = _make_valid_v4_snapshot(generated_date="2026-12-08")
                mutator(snap)
                snap_path.write_text(json.dumps(snap), encoding="utf-8")
                with (
                    mock.patch.object(validate_snapshot, "SNAPSHOT", snap_path),
                    mock.patch.dict("os.environ", {"PREVIOUS_SNAPSHOT_PATH": ""}),
                    self.assertRaises(SystemExit),
                ):
                    validate_snapshot.main()

    def test_merge_catalog_pins_single_local_today_across_upsert_and_export(self) -> None:
        """merge_catalog() fixa uma única data BRT por execução para evitar drift na virada da meia-noite."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "jobs.db"
            json_path = tmp_dir / "vagas.json"
            fit_path = tmp_dir / "fit.json"
            conn = storage.connect(str(db_path))
            conn.close()
            json_path.write_text(json.dumps(_make_valid_v4_snapshot()), encoding="utf-8")
            fit_path.write_text(json.dumps({"schema_version": 1, "terms": [], "jobs": {}, "count": 0}), encoding="utf-8")

            rows = [{
                "source": "experian",
                "native_id": "exp-1",
                "title": "Engenheiro",
                "company": "Experian",
                "url": "https://experian.example/jobs/1",
                "published_date": "2026-12-08",
                "market": "BR",
                "country": "BR",
                "work_model": "remote",
                "area": "TI e Desenvolvimento",
                "seniority": "Pleno",
            }]
            calls = []
            # Simula relógio cruzando a meia-noite se local_today() for chamado >1 vez
            days = iter([date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 9)])

            def fake_local_today():
                value = next(days)
                calls.append(value)
                return value

            with (
                mock.patch.object(merge_dynamic_portals.storage, "local_today", side_effect=fake_local_today),
                mock.patch.object(merge_dynamic_portals.pipeline, "load_glassdoor_cache", return_value=None),
            ):
                merge_dynamic_portals.merge_catalog(
                    rows,
                    {"experian": 1},
                    db_path=db_path,
                    json_path=json_path,
                    fit_path=fit_path,
                    dry_run=False,
                )
            self.assertEqual(len(calls), 1, f"local_today() deveria ser chamado só 1 vez; chamadas={calls}")
            exported = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(exported["generated_date"], "2026-12-08")


if __name__ == "__main__":
    unittest.main()
