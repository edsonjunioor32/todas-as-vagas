import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import storage  # noqa: E402
import validate_snapshot  # noqa: E402


def snapshot_with_preserved_jobs(count=2):
    today = "2026-09-26"
    columns = {
        "title": [f"Vaga {i}" for i in range(count)],
        "src": [0] * count,
        "cmp": [0] * count,
        "area": [0] * count,
        "sen": [0] * count,
        "wm": [0] * count,
        "mk": [0] * count,
        "co": [0] * count,
        "city": [""] * count,
        "pub": [today] * count,
        "seen": [today] * count,
        "exp": [""] * count,
        "url": [f"https://example.com/jobs/{i}" for i in range(count)],
        "np": [""] * count,
        "sk": [""] * count,
        "smin": [None] * count,
        "smax": [None] * count,
        "cur": [0] * count,
        "pcd": [False] * count,
        "blind": [False] * count,
        "ct": [""] * count,
        "status": ["published"] * count,
        "type": ["vacancy_type_effective"] * count,
        "publication_type": ["external"] * count,
    }
    return {
        "count": count,
        "generated_date": today,
        "max_age_months": 2,
        "publication_cutoff": storage.publication_cutoff(today, 2),
        "collected_count": 0,
        "preserved_count": count,
        "jobs": columns,
        "dict": {
            "source": ["example"],
            "company": ["Example"],
            "area": [""],
            "seniority": [""],
            "work_model": ["remote"],
            "market": ["BR"],
            "country": ["BR"],
            "currency": [""],
        },
    }


def snapshot_with_source_metadata(source, health_at):
    snapshot = snapshot_with_preserved_jobs(count=1)
    snapshot["dict"]["source"] = [source]
    snapshot["source_counts"] = {source: 1}
    snapshot["collected_source_counts"] = {source: 1}
    snapshot["collected_count"] = 1
    snapshot["preserved_count"] = 0
    snapshot["source_last_success_at"] = {source: health_at}
    snapshot["failed_sources"] = []
    return snapshot


class PreservedSnapshotTests(unittest.TestCase):
    def test_snapshot_enforces_source_specific_age_limits(self):
        for source, published, accepted in [
            ("dbccompany", "2026-03-26", True),
            ("dbccompany", "2026-03-25", False),
            ("example", "2026-07-25", True),
            ("example", "2026-07-24", False),
        ]:
            with self.subTest(source=source, published=published), tempfile.TemporaryDirectory() as directory:
                snapshot = snapshot_with_preserved_jobs(count=1)
                snapshot["dict"]["source"] = [source]
                snapshot["jobs"]["pub"] = [published]
                path = Path(directory) / "vagas.json"
                path.write_text(json.dumps(snapshot), encoding="utf-8")
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                    os.environ, {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": ""}, clear=False
                ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    if accepted:
                        validate_snapshot.main()
                    else:
                        with self.assertRaises(SystemExit):
                            validate_snapshot.main()
                message = stdout.getvalue() if accepted else stderr.getvalue()
                self.assertIn("2026-07-25", message)
                self.assertIn("2026-03-26", message)

    def test_source_present_before_cannot_disappear_without_confirmation(self):
        previous = snapshot_with_source_metadata(
            "gupy", "2026-09-25T12:00:00+00:00"
        )
        current = snapshot_with_source_metadata(
            "linkedin", "2026-09-26T12:00:00+00:00"
        )
        current["source_last_success_at"]["gupy"] = previous[
            "source_last_success_at"
        ]["gupy"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            previous_path = Path(directory) / "previous-vagas.json"
            path.write_text(json.dumps(current), encoding="utf-8")
            previous_path.write_text(json.dumps(previous), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {
                    "MIN_PUBLIC_JOBS": "1",
                    "PREVIOUS_SNAPSHOT_PATH": str(previous_path),
                },
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    validate_snapshot.main()

        self.assertIn("gupy", stderr.getvalue())
        self.assertIn("sem confirmação", stderr.getvalue())

    def test_source_disappearance_is_allowed_when_failure_is_explicit(self):
        previous = snapshot_with_source_metadata(
            "gupy", "2026-09-25T12:00:00+00:00"
        )
        current = snapshot_with_source_metadata(
            "linkedin", "2026-09-26T12:00:00+00:00"
        )
        current["source_last_success_at"]["gupy"] = previous[
            "source_last_success_at"
        ]["gupy"]
        current["failed_sources"] = ["gupy"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            previous_path = Path(directory) / "previous-vagas.json"
            path.write_text(json.dumps(current), encoding="utf-8")
            previous_path.write_text(json.dumps(previous), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {
                    "MIN_PUBLIC_JOBS": "1",
                    "PREVIOUS_SNAPSHOT_PATH": str(previous_path),
                },
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 1 vagas", stdout.getvalue())

    def test_source_disappearance_is_allowed_when_health_advanced(self):
        previous = snapshot_with_source_metadata(
            "gupy", "2026-09-25T12:00:00+00:00"
        )
        current = snapshot_with_source_metadata(
            "linkedin", "2026-09-26T12:00:00+00:00"
        )
        current["source_last_success_at"]["gupy"] = "2026-09-26T12:05:00+00:00"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            previous_path = Path(directory) / "previous-vagas.json"
            path.write_text(json.dumps(current), encoding="utf-8")
            previous_path.write_text(json.dumps(previous), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {
                    "MIN_PUBLIC_JOBS": "1",
                    "PREVIOUS_SNAPSHOT_PATH": str(previous_path),
                },
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 1 vagas", stdout.getvalue())

    def test_high_preserved_ratio_warns_but_does_not_block_valid_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot_with_preserved_jobs()), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "MAX_PRESERVED_PUBLIC_RATIO": "0.5", "PREVIOUS_SNAPSHOT_PATH": ""},
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 2 vagas", stdout.getvalue())
        self.assertIn("AVISO", stderr.getvalue())
        self.assertIn("100.00%", stderr.getvalue())

    def test_repeated_application_urls_warn_but_do_not_block_publication(self):
        snapshot = snapshot_with_preserved_jobs()
        snapshot["jobs"]["url"][1] = snapshot["jobs"]["url"][0]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {
                    "MIN_PUBLIC_JOBS": "1",
                    "MAX_DUPLICATE_URL_RATIO": "0.005",
                    "PREVIOUS_SNAPSHOT_PATH": "",
                },
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 2 vagas", stdout.getvalue())
        self.assertIn("AVISO", stderr.getvalue())
        self.assertIn("50.00%", stderr.getvalue())
        self.assertIn("a publicação continuará", stderr.getvalue())

    def test_gupy_past_publication_is_rejected_even_with_future_deadline(self):
        snapshot = snapshot_with_preserved_jobs(count=1)
        snapshot["dict"]["source"] = ["gupy"]
        snapshot["jobs"]["pub"] = ["2026-07-25"]
        snapshot["jobs"]["exp"] = ["2026-12-31"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": ""},
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    validate_snapshot.main()

        self.assertIn("corte estrito de 2 meses", stderr.getvalue())

    def test_gupy_recent_verified_publication_passes_validation(self):
        snapshot = snapshot_with_preserved_jobs(count=1)
        snapshot["dict"]["source"] = ["gupy"]
        snapshot["jobs"]["pub"] = ["2026-07-26"]
        snapshot["jobs"]["exp"] = ["2026-12-31"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": ""},
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 1 vagas", stdout.getvalue())

    def test_gupy_public_candidate_mcp_evidence_passes_validation(self):
        snapshot = snapshot_with_preserved_jobs(count=1)
        snapshot["dict"]["source"] = ["gupy"]
        snapshot["jobs"]["pub"] = ["2026-09-20"]
        snapshot["jobs"]["exp"] = ["2026-12-31"]
        snapshot["jobs"]["status"] = ["public_search"]
        snapshot["jobs"]["publication_type"] = ["candidate_mcp"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": ""},
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 1 vagas", stdout.getvalue())

    def test_partial_execution_preserves_all_sources_and_passes_continuity(self):
        previous = snapshot_with_preserved_jobs(count=2)
        previous["dict"]["source"] = ["gupy", "linkedin"]
        previous["source_counts"] = {"gupy": 1, "linkedin": 1}
        previous["collected_source_counts"] = {"gupy": 1, "linkedin": 1}
        previous["source_last_success_at"] = {
            "gupy": "2026-09-25T12:00:00+00:00",
            "linkedin": "2026-09-25T12:00:00+00:00",
        }

        current = snapshot_with_preserved_jobs(count=2)
        current["dict"]["source"] = ["gupy", "linkedin"]
        current["source_counts"] = {"gupy": 1, "linkedin": 1}
        # Only linkedin was collected in this partial execution
        current["collected_source_counts"] = {"linkedin": 1}
        current["source_last_success_at"] = {
            "gupy": "2026-09-25T12:00:00+00:00",
            "linkedin": "2026-09-26T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            previous_path = Path(directory) / "previous-vagas.json"
            path.write_text(json.dumps(current), encoding="utf-8")
            previous_path.write_text(json.dumps(previous), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {
                    "MIN_PUBLIC_JOBS": "1",
                    "PREVIOUS_SNAPSHOT_PATH": str(previous_path),
                    "CATALOG_COLLECTION_SCOPE": "partial:linkedin",
                },
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                validate_snapshot.main()

        self.assertIn("OK: 2 vagas", stdout.getvalue())

    def test_rejects_forbidden_private_column_inside_jobs(self):
        snapshot = snapshot_with_preserved_jobs(count=1)
        snapshot["jobs"]["description"] = ["texto privado"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vagas.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(validate_snapshot, "SNAPSHOT", path), patch.dict(
                os.environ,
                {"MIN_PUBLIC_JOBS": "1", "PREVIOUS_SNAPSHOT_PATH": ""},
                clear=False,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    validate_snapshot.main()

        self.assertIn("campos privados", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
