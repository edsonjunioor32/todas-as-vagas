# -*- coding: utf-8 -*-
"""Merge only the validated requested career feeds into the existing catalog.

This is deliberately different from the general ETL. It updates only the
dynamic feeds in a copied SQLite database. A failed feed keeps its previous
history, while healthy feeds can still be refreshed and the public snapshot is
replaced only after the catalog integrity guard passes. All other portals and
their history remain untouched.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import classify  # noqa: E402
import dynamic_portals  # noqa: E402
import fit_requirements  # noqa: E402
import pipeline  # noqa: E402
import portal_payload  # noqa: E402
import snapshot_contract  # noqa: E402
import storage  # noqa: E402


DB_PATH = ROOT / "jobs-dashboard" / "data" / "jobs.db"
JSON_PATH = ROOT / "docs" / "data" / "vagas.json"
FIT_PATH = ROOT / "docs" / "data" / "fit.json"
TARGETS = dynamic_portals.MERGE_TARGETS
TARGET_NAMES = {name for name, _ in TARGETS}
# Empty current feeds are kept in the general registry, but do not block a
# partial merge for unrelated portals and are never purged by this job.
OPTIONAL_EMPTY_SOURCES = set(dynamic_portals.OPTIONAL_EMPTY_SOURCES)

# A partial run must never replace a complete public catalog with only its batch.
MIN_GUARDED_SNAPSHOT_COUNT = snapshot_contract.MIN_GUARDED_SNAPSHOT_COUNT
MIN_ALLOWED_SNAPSHOT_RATIO = snapshot_contract.MIN_ALLOWED_SNAPSHOT_RATIO


def ensure_snapshot_not_shrunk(previous_count, new_count):
    """Reject catastrophic partial-publication regressions before replacement."""
    if snapshot_contract.is_unsafe_snapshot_drop(
        previous_count,
        new_count,
        min_guarded=MIN_GUARDED_SNAPSHOT_COUNT,
        min_ratio=MIN_ALLOWED_SNAPSHOT_RATIO,
    ):
        raise RuntimeError(
            "redução insegura do snapshot parcial: "
            f"{int(previous_count or 0)} para {int(new_count or 0)} vagas; publicação abortada"
        )


def collect_rows(persist_checkpoints=True):
    """Collect all targets and isolate failed/empty feeds from healthy ones.

    A partial catalogue (e.g. SmartRecruiters) arrives as a failed source
    with its valid rows, so it is never purged as healthy and its
    previous history is preserved.  This flow never writes the
    SmartRecruiters seed; the main pipeline accumulates it after storing
    rows.  Dry-run passes ``persist_checkpoints=False`` and writes no
    checkpoint state.
    """
    # Fontes pausadas/quarentenadas (pipeline.PAUSED_SOURCES) saem da
    # coleta ativa também no merge parcial: não são tentadas nem contam
    # como ausentes/falhadas; as vagas armazenadas seguem preservadas
    # via paused_sources em export_snapshot.
    active_targets = [
        target for target in TARGETS
        if target[0] not in OPTIONAL_EMPTY_SOURCES
        and target[0] not in pipeline.PAUSED_SOURCES
    ]
    rows, failed, metrics = pipeline.collect(
        active_targets, persist_checkpoints=persist_checkpoints
    )

    rows = pipeline.normalize_market(rows)
    rows = pipeline.dedupe_native(rows)
    today = storage.local_today().isoformat()
    pipeline.sanitize_future_publication_dates(rows, today=today)
    max_age_days = storage.publication_max_age_days(today)
    cutoff = storage.publication_cutoff(
        today=today, max_age_months=2, max_age_days=max_age_days
    )
    rows, _eligible_rows, dropped_old = pipeline.partition_publication_rows(
        rows, cutoff, today=today
    )
    pipeline.infer_work_models(rows)
    for row in rows:
        classify.classify(row)
    rows, dropped_unknown = pipeline.discard_unknown_market(rows)
    counts = Counter(row["source"] for row in rows)
    failed = set(failed)
    empty_success = {
        metric["name"] for metric in metrics
        if metric.get("name") in pipeline.ALLOW_EMPTY_SOURCES
        and metric.get("name") in TARGET_NAMES - OPTIONAL_EMPTY_SOURCES
        and metric.get("name") not in failed
        and metric.get("status") in ("vazio", "ok")
        and metric.get("jobs") == 0 and metric.get("dropped") == 0
    }
    for source in empty_success:
        counts[source] = 0
    missing = sorted(
        (TARGET_NAMES - OPTIONAL_EMPTY_SOURCES - set(pipeline.PAUSED_SOURCES))
        - set(counts)
    )
    if missing:
        failed.update(missing)
    failed = sorted(failed)
    print(
        f"  lote isolado: {len(rows)} vagas · {dropped_old} antigas excluídas do catálogo · "
        f"{dropped_unknown} sem mercado descartadas"
    )
    print(f"  por portal: {dict(sorted(counts.items()))}")
    if failed:
        print(f"  fontes preservadas por falha ou retorno vazio: {', '.join(failed)}")
    return rows, dict(counts), failed


def _source_uids(rows, source):
    return dynamic_portals.source_uids(rows, source)


def _atomic_copy_replace(source_path: Path, target_path: Path) -> None:
    """Replace target_path via a temporary file in target_path.parent (avoids EXDEV)."""
    dynamic_portals.atomic_copy_replace(source_path, target_path)


def merge_fit_index(rows, existing_path=FIT_PATH, output_path=None):
    """Add requirements from the isolated rows without replacing old entries."""
    existing_path = Path(existing_path)
    output_path = Path(output_path or existing_path)
    payload = json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.exists() else {}
    terms = list(payload.get("terms") or [])
    jobs = dict(payload.get("jobs") or {})
    term_index = {fit_requirements.normalize(term): index for index, term in enumerate(terms)}
    taxonomy = fit_requirements.load_taxonomy()

    def code(label):
        key = fit_requirements.normalize(label)
        if key not in term_index:
            term_index[key] = len(terms)
            terms.append(label)
        return term_index[key]

    changed = 0
    for row in rows:
        url = str(row.get("url") or "").strip().replace("http://", "https://", 1)
        description = str(row.get("description") or "")
        if not url or len(fit_requirements.normalize(description)) < fit_requirements.MIN_DESCRIPTION_CHARS:
            continue
        result = fit_requirements.extract_requirements(row, taxonomy)
        if not any(result[name] for name in ("mandatory", "preferred", "context", "manual")):
            continue
        jobs[url] = {
            "m": [code(value) for value in result["mandatory"]],
            "p": [code(value) for value in result["preferred"]],
            "c": [code(value) for value in result["context"]],
            "x": [code(value) for value in result["manual"]],
            "q": result["confidence"],
        }
        changed += 1

    merged = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(jobs),
        "terms": terms,
        "jobs": jobs,
    }
    text = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
    max_bytes = fit_requirements.DEFAULT_MAX_RAW_MB * 1_048_576
    if len(text.encode("utf-8")) > max_bytes:
        raise RuntimeError(
            "índice de aderência excedeu o limite de "
            f"{fit_requirements.DEFAULT_MAX_RAW_MB:.1f} MB"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")
    return changed, len(jobs)


def merge_catalog(rows, collected_counts, db_path=DB_PATH, json_path=JSON_PATH,
                  fit_path=FIT_PATH, dry_run=False, failed_sources=None):
    """Replace only target rows, preserving all other database and snapshot data."""
    db_path = Path(db_path)
    json_path = Path(json_path)
    fit_path = Path(fit_path)
    if not db_path.exists() or not json_path.exists():
        raise RuntimeError("catálogo atual não encontrado para a mesclagem parcial")
    current = json.loads(json_path.read_text(encoding="utf-8"))
    # Paused sources are not failures: drop them even if an older snapshot
    # still lists them in failed_sources. Their rows stay preserved via
    # paused_sources in export_snapshot below.
    previous_failed = {
        str(source).strip() for source in current.get("failed_sources") or []
        if str(source).strip()
    } - set(pipeline.PAUSED_SOURCES)
    failed_this_run = {
        str(source).strip() for source in (failed_sources or []) if str(source).strip()
    }
    row_counts = Counter(
        str(row.get("source") or "").strip()
        for row in rows
        if isinstance(row, dict) and str(row.get("source") or "").strip()
    )
    touched_sources = {
        str(source).strip()
        for source in (set(collected_counts or {}) | set(row_counts))
        if str(source).strip() in TARGET_NAMES - OPTIONAL_EMPTY_SOURCES
    }
    reported_counts = {}
    for source in touched_sources:
        try:
            reported_count = int((collected_counts or {}).get(source) or 0)
        except (TypeError, ValueError):
            reported_count = -1
        reported_counts[source] = reported_count
        actual_count = row_counts.get(source, 0)
        valid_empty = source in pipeline.ALLOW_EMPTY_SOURCES and reported_count == 0
        if (actual_count == 0 and not valid_empty) or reported_count != actual_count:
            failed_this_run.add(source)
    healthy_sources = {
        source for source, count in reported_counts.items()
        if (count > 0 or (count == 0 and source in pipeline.ALLOW_EMPTY_SOURCES))
        and count == row_counts.get(source, 0)
        and source not in failed_this_run
    }
    if not healthy_sources:
        raise RuntimeError(
            "nenhuma fonte dinâmica saudável; catálogo atual mantido sem substituição"
        )
    failed_after = sorted(
        ((previous_failed - healthy_sources) | failed_this_run)
        - set(pipeline.PAUSED_SOURCES)
    )
    previous_collected = dict(current.get("collected_source_counts") or {})
    previous_collected.update(collected_counts)
    merge_today = storage.local_today().isoformat()

    with tempfile.TemporaryDirectory(prefix="partial-vagas-") as temporary:
        temp_dir = Path(temporary)
        temp_db = temp_dir / "jobs.db"
        temp_json = temp_dir / "vagas.json"
        temp_fit = temp_dir / "fit.json"
        shutil.copy2(db_path, temp_db)
        conn = storage.connect(str(temp_db))
        storage.upsert(conn, rows, today=merge_today)
        confirmed_empty = {source for source in healthy_sources if reported_counts[source] == 0}
        storage.reconcile_snapshot_suppression(conn, confirmed_empty, rows, healthy_sources)
        storage.update_source_health(
            conn,
            attempted_sources=touched_sources,
            failed_sources=failed_this_run,
            observed_at=storage.utc_now_iso(),
        )
        removed = {}
        for source in sorted(healthy_sources):
            if source in storage.ACTIVE_PUBLIC_FEED_SOURCES or source in confirmed_empty:
                # Keep the same history retention as the main collection.
                removed[source] = 0
                continue
            removed[source] = storage.purge_source_rows_not_in_uids(
                conn, source, _source_uids(rows, source)
            )
        try:
            public_count, size_mb = storage.export_snapshot(
                conn,
                str(temp_json),
                fresh_days=snapshot_contract.DEFAULT_FRESH_DAYS,
                today=merge_today,
                max_age_months=snapshot_contract.DEFAULT_MAX_AGE_MONTHS,
                max_age_days=storage.publication_max_age_days(merge_today),
                source_counts=dict(sorted(previous_collected.items())),
                failed_sources=failed_after,
                paused_sources=sorted(pipeline.PAUSED_SOURCES),
                glassdoor_cache=pipeline.load_glassdoor_cache(),
                selected_sources=touched_sources,
            )
        finally:
            conn.close()
        ensure_snapshot_not_shrunk(current.get("count"), public_count)
        fit_changed, fit_count = merge_fit_index(rows, fit_path, temp_fit)

        if dry_run:
            print(f"  dry-run: {public_count} vagas públicas · {size_mb:.2f} MB")
            print(f"  removidas apenas dos portais do lote: {removed}")
            print(f"  fontes preservadas por falha: {failed_after}")
            print(f"  índice de aderência: {fit_changed} entradas atualizadas · {fit_count} total")
            return {
                "public_count": public_count, "removed": removed,
                "fit_changed": fit_changed, "fit_count": fit_count,
                "failed_sources": failed_after,
            }

        _atomic_copy_replace(temp_db, db_path)
        _atomic_copy_replace(temp_json, json_path)
        portal_payload.sync_portal_payload(temp_dir, json_path.parent)
        _atomic_copy_replace(temp_fit, fit_path)
        print(f"  snapshot parcial publicado: {public_count} vagas · {size_mb:.2f} MB")
        print(f"  removidas apenas dos portais do lote: {removed}")
        print(f"  fontes preservadas por falha: {failed_after}")
        print(f"  índice de aderência: {fit_changed} entradas atualizadas · {fit_count} total")
        return {
            "public_count": public_count, "removed": removed,
            "fit_changed": fit_changed, "fit_count": fit_count,
            "failed_sources": failed_after,
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    started = time.monotonic()
    rows, counts, failed = collect_rows(
        persist_checkpoints=not args.dry_run
    )
    result = merge_catalog(
        rows, counts, dry_run=args.dry_run, failed_sources=failed
    )
    print(f"  duração total: {time.monotonic() - started:.1f}s")
    return result


if __name__ == "__main__":
    main()

