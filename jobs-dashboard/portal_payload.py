# -*- coding: utf-8 -*-
"""Lightweight portal index + on-demand detail chunks derived from vagas.json."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import json
import math
import os
from pathlib import Path
import re
from typing import Any

import snapshot_contract

PORTAL_INDEX_SCHEMA_VERSION = 1
PORTAL_DETAILS_SCHEMA_VERSION = 1
DEFAULT_DETAIL_CHUNK_SIZE = 2000
PORTAL_INDEX_FILENAME = "portal-index.json"
PORTAL_DETAILS_DIRNAME = "portal-details"

DEFAULT_MAX_PORTAL_INDEX_RAW_MB = 12.0
DEFAULT_MAX_PORTAL_INDEX_GZIP_MB = 3.0
DEFAULT_MAX_PORTAL_CHUNK_RAW_KB = 1024.0

INDEX_DENSE_COLUMNS: tuple[str, ...] = (
    "title",
    "src",
    "cmp",
    "area",
    "sen",
    "wm",
    "mk",
    "co",
    "city",
    "pub",
    "seen",
    "ct",
    "np",
)
INDEX_INTERNED_COLUMNS: tuple[str, ...] = ("city", "ct", "pub", "seen")
DETAIL_COLUMNS: tuple[str, ...] = ("url", "sk", "exp", "smin", "smax", "cur")
FORBIDDEN_KEYS = snapshot_contract.FORBIDDEN_KEYS

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CHUNK_FILE_RE = re.compile(r"^chunk-(\d+)\.json$")
_SAFE_SUBDIR_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def chunk_filename(chunk_index: int) -> str:
    return f"chunk-{chunk_index:03d}.json"


def _require_non_bool_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} inválido: {value!r}")
    return value


def _resolve_safe_details_dir(base: Path, raw_name: Any) -> Path:
    name = str(raw_name or "").strip()
    if not _SAFE_SUBDIR_RE.fullmatch(name):
        raise ValueError(f"details_dir inválido/inseguro: {raw_name!r}")
    base_resolved = base.resolve()
    target = (base_resolved / name).resolve()
    if not target.is_relative_to(base_resolved) or target == base_resolved:
        raise ValueError(f"details_dir fora do diretório permitido: {raw_name!r}")
    return target


def _atomic_write_bytes(target: Path, payload_bytes: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload_bytes)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _to_activity_ms(value: Any, cap_ms: int) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    if _DATE_ONLY_RE.match(text):
        text = f"{text}T12:00:00+00:00"
    parsed = snapshot_contract.parse_iso_utc(text)
    if parsed is None:
        return 0
    ts_ms = int(parsed.timestamp() * 1000)
    return min(ts_ms, cap_ms)


def _canonical_order(snapshot: dict[str, Any]) -> list[int]:
    count = int(snapshot.get("count") or 0)
    jobs = snapshot.get("jobs") or {}
    pub = jobs.get("pub") or []
    seen = jobs.get("seen") or []
    titles = jobs.get("title") or []
    ref_dt = snapshot_contract.parse_iso_utc(snapshot.get("generated_at")) or datetime.now(timezone.utc)
    cap_ms = int(ref_dt.timestamp() * 1000)

    def sort_key(idx: int) -> tuple[int, str, int]:
        activity = _to_activity_ms(pub[idx] if idx < len(pub) else "", cap_ms)
        if not activity:
            activity = _to_activity_ms(seen[idx] if idx < len(seen) else "", cap_ms)
        title = str(titles[idx] if idx < len(titles) else "").casefold()
        return (-activity, title, idx)

    return sorted(range(count), key=sort_key)


def _intern_column(values: list[Any]) -> tuple[list[str], list[int]]:
    table: list[str] = []
    lookup: dict[str, int] = {}
    encoded: list[int] = []
    for raw in values:
        text = "" if raw is None else str(raw)
        code = lookup.get(text)
        if code is None:
            code = len(table)
            lookup[text] = code
            table.append(text)
        encoded.append(code)
    return table, encoded


def _compact_glassdoor(
    jobs: dict[str, Any],
    order: list[int],
) -> tuple[dict[str, list[Any]], dict[str, list[Any]], dict[str, list[Any]]]:
    n = len(order)
    cmp_col = jobs.get("cmp") or []
    gdr = jobs.get("gdr")
    gdc = jobs.get("gdc")
    gdu = jobs.get("gdu")
    gdt = jobs.get("gdt")
    has_gd = all(isinstance(col, list) and len(col) >= n for col in (gdr, gdc, gdu, gdt))

    company_glassdoor: dict[str, list[Any]] = {}
    glassdoor_overrides: dict[str, list[Any]] = {}
    if has_gd:
        for new_idx, orig_idx in enumerate(order):
            tuple_val = [
                gdr[orig_idx],
                gdc[orig_idx],
                gdu[orig_idx] or "",
                gdt[orig_idx] or "",
            ]
            cmp_key = str(cmp_col[orig_idx])
            existing = company_glassdoor.get(cmp_key)
            if tuple_val == [None, None, "", ""]:
                if existing is not None:
                    glassdoor_overrides[str(new_idx)] = tuple_val
                continue
            if existing is None:
                company_glassdoor[cmp_key] = tuple_val
            elif existing != tuple_val:
                glassdoor_overrides[str(new_idx)] = tuple_val

    gfr = jobs.get("gfr")
    gfu = jobs.get("gfu")
    gft = jobs.get("gft")
    has_fallback = all(isinstance(col, list) and len(col) >= n for col in (gfr, gfu, gft))
    glassdoor_fallback: dict[str, list[Any]] = {}
    if has_fallback:
        for new_idx, orig_idx in enumerate(order):
            fb_val = [
                gfr[orig_idx],
                gfu[orig_idx] or "",
                gft[orig_idx] or "",
            ]
            if fb_val != [None, "", ""]:
                glassdoor_fallback[str(new_idx)] = fb_val

    return company_glassdoor, glassdoor_overrides, glassdoor_fallback


def _cleanup_orphan_chunks(details_dir: Path, keep_count: int) -> None:
    if not details_dir.is_dir():
        return
    for entry in details_dir.iterdir():
        if not entry.is_file():
            continue
        match = _CHUNK_FILE_RE.match(entry.name)
        if match and int(match.group(1)) >= keep_count:
            entry.unlink(missing_ok=True)


def _write_detail_chunks(
    details_dir: Path,
    reordered_details: dict[str, list[Any]],
    count: int,
    chunk_size: int,
) -> tuple[int, int, int, int]:
    chunk_count = math.ceil(count / chunk_size) if count > 0 else 0
    max_chunk_raw_bytes = 0
    max_chunk_gzip_bytes = 0
    total_details_raw_bytes = 0
    for chunk_idx in range(chunk_count):
        start = chunk_idx * chunk_size
        end = min(count, start + chunk_size)
        chunk_payload: dict[str, Any] = {
            "schema_version": PORTAL_DETAILS_SCHEMA_VERSION,
            "chunk_index": chunk_idx,
            "start": start,
            "count": end - start,
        }
        for col_name in DETAIL_COLUMNS:
            chunk_payload[col_name] = reordered_details[col_name][start:end]
        chunk_bytes = json.dumps(
            chunk_payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        chunk_gzip = len(gzip.compress(chunk_bytes, compresslevel=6))
        total_details_raw_bytes += len(chunk_bytes)
        max_chunk_raw_bytes = max(max_chunk_raw_bytes, len(chunk_bytes))
        max_chunk_gzip_bytes = max(max_chunk_gzip_bytes, chunk_gzip)
        _atomic_write_bytes(details_dir / chunk_filename(chunk_idx), chunk_bytes)
    _cleanup_orphan_chunks(details_dir, chunk_count)
    return chunk_count, max_chunk_raw_bytes, max_chunk_gzip_bytes, total_details_raw_bytes


def build_portal_payload(
    snapshot: dict[str, Any],
    data_dir: Path | str,
    *,
    chunk_size: int = DEFAULT_DETAIL_CHUNK_SIZE,
) -> dict[str, Any]:
    """Build portal-index.json and portal-details/chunk-NNN.json atomically."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("jobs"), dict):
        raise ValueError("snapshot inválido: jobs ausente")
    if chunk_size <= 0:
        raise ValueError("chunk_size deve ser positivo")

    count = _require_non_bool_int(snapshot.get("count", 0), "count")
    structure_error = snapshot_contract.validate_snapshot_structure(snapshot, count)
    if structure_error:
        raise ValueError(f"snapshot inválido para portal payload: {structure_error}")

    out_dir = Path(data_dir)
    details_dir = out_dir / PORTAL_DETAILS_DIRNAME
    details_dir.mkdir(parents=True, exist_ok=True)

    jobs = snapshot["jobs"]
    dictionaries = snapshot.get("dict") or {}
    order = _canonical_order(snapshot)

    def reorder(col_name: str, default: Any = "") -> list[Any]:
        col = jobs.get(col_name)
        if not isinstance(col, list):
            return [default] * count
        return [col[i] for i in order]

    portal_dict = {key: list(values) for key, values in dictionaries.items()}
    interned_cols: dict[str, list[int]] = {}
    for col_name in INDEX_INTERNED_COLUMNS:
        table, encoded = _intern_column(reorder(col_name, ""))
        portal_dict[col_name] = table
        interned_cols[col_name] = encoded

    company_glassdoor, glassdoor_overrides, glassdoor_fallback = _compact_glassdoor(jobs, order)

    reordered_details = {
        col_name: reorder(col_name, None if col_name in ("smin", "smax") else (0 if col_name == "cur" else ""))
        for col_name in DETAIL_COLUMNS
    }
    chunk_count, max_chunk_raw_bytes, max_chunk_gzip_bytes, total_details_raw_bytes = _write_detail_chunks(
        details_dir, reordered_details, count, chunk_size
    )

    jobs_section: dict[str, Any] = {}
    for col_name in INDEX_DENSE_COLUMNS:
        if col_name in interned_cols:
            jobs_section[col_name] = interned_cols[col_name]
        else:
            jobs_section[col_name] = reorder(col_name, 1 if col_name == "np" else "")
    jobs_section["pcd"] = [idx for idx, val in enumerate(reorder("pcd", 0)) if val]
    jobs_section["blind"] = [idx for idx, val in enumerate(reorder("blind", 0)) if val]

    index_payload: dict[str, Any] = {
        "schema_version": PORTAL_INDEX_SCHEMA_VERSION,
        "source_schema_version": int(snapshot.get("schema_version") or snapshot_contract.SNAPSHOT_SCHEMA_VERSION),
        "generated_at": snapshot.get("generated_at") or "",
        "count": count,
        "companies": snapshot.get("companies") or len(portal_dict.get("company") or []),
        "fresh_days": int(snapshot.get("fresh_days") or snapshot_contract.DEFAULT_FRESH_DAYS),
        "failed_sources": list(snapshot.get("failed_sources") or []),
        "paused_sources": list(snapshot.get("paused_sources") or []),
        "source_warning_after_hours": int(
            snapshot.get("source_warning_after_hours") or snapshot_contract.SOURCE_WARNING_AFTER_HOURS
        ),
        "source_last_success_at": dict(snapshot.get("source_last_success_at") or {}),
        "source_failure_started_at": dict(snapshot.get("source_failure_started_at") or {}),
        "detail_chunk_size": chunk_size,
        "detail_chunk_count": chunk_count,
        "details_dir": PORTAL_DETAILS_DIRNAME,
        "dict": portal_dict,
        "company_glassdoor": company_glassdoor,
        "jobs": jobs_section,
    }
    if glassdoor_overrides:
        index_payload["glassdoor_overrides"] = glassdoor_overrides
    if glassdoor_fallback:
        index_payload["glassdoor_fallback"] = glassdoor_fallback

    index_bytes = json.dumps(
        index_payload, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    index_gzip_bytes = len(gzip.compress(index_bytes, compresslevel=6))
    _atomic_write_bytes(out_dir / PORTAL_INDEX_FILENAME, index_bytes)

    return {
        "count": count,
        "chunk_count": chunk_count,
        "chunk_size": chunk_size,
        "index_raw_bytes": len(index_bytes),
        "index_gzip_bytes": index_gzip_bytes,
        "max_chunk_raw_bytes": max_chunk_raw_bytes,
        "max_chunk_gzip_bytes": max_chunk_gzip_bytes,
        "total_details_raw_bytes": total_details_raw_bytes,
    }


def sync_portal_payload(source_dir: Path | str, target_dir: Path | str) -> None:
    """Copy portal-index.json and portal-details/ atomically between directories."""
    src = Path(source_dir)
    dst = Path(target_dir)
    src_index = src / PORTAL_INDEX_FILENAME
    if not src_index.is_file():
        raise ValueError(f"arquivo ausente para sincronização: {src_index}")

    src_details = src / PORTAL_DETAILS_DIRNAME
    dst_details = dst / PORTAL_DETAILS_DIRNAME
    dst_details.mkdir(parents=True, exist_ok=True)

    keep_count = 0
    if src_details.is_dir():
        chunk_files = sorted(
            entry for entry in src_details.iterdir()
            if entry.is_file() and _CHUNK_FILE_RE.match(entry.name)
        )
        for entry in chunk_files:
            _atomic_write_bytes(dst_details / entry.name, entry.read_bytes())
        keep_count = len(chunk_files)
    _cleanup_orphan_chunks(dst_details, keep_count)
    _atomic_write_bytes(dst / PORTAL_INDEX_FILENAME, src_index.read_bytes())


def _check_forbidden_keys(mapping: dict[str, Any], label: str) -> None:
    found = FORBIDDEN_KEYS & set(mapping)
    if found:
        raise ValueError(f"{label} contém campos privados proibidos: {', '.join(sorted(found))}")


def _validate_glassdoor_maps(index_data: dict[str, Any]) -> None:
    for section in ("company_glassdoor", "glassdoor_overrides"):
        mapping = index_data.get(section)
        if mapping is None:
            continue
        if not isinstance(mapping, dict):
            raise ValueError(f"{PORTAL_INDEX_FILENAME}: {section} deve ser objeto")
        for key, entry in mapping.items():
            if not isinstance(entry, list) or len(entry) != 4:
                raise ValueError(f"{PORTAL_INDEX_FILENAME}: {section}[{key!r}] inválido")
            url = str(entry[2] or "").strip()
            if url and not url.startswith("https://"):
                raise ValueError(f"{PORTAL_INDEX_FILENAME}: URL Glassdoor insegura em {section}[{key!r}]")
    fb_mapping = index_data.get("glassdoor_fallback")
    if fb_mapping is not None:
        if not isinstance(fb_mapping, dict):
            raise ValueError(f"{PORTAL_INDEX_FILENAME}: glassdoor_fallback deve ser objeto")
        for key, entry in fb_mapping.items():
            if not isinstance(entry, list) or len(entry) != 3:
                raise ValueError(f"{PORTAL_INDEX_FILENAME}: glassdoor_fallback[{key!r}] inválido")
            url = str(entry[1] or "").strip()
            if url and not url.startswith("https://"):
                raise ValueError(f"{PORTAL_INDEX_FILENAME}: URL fallback insegura em {key!r}")


def _validate_index_data(index_data: Any, expected_count: int) -> tuple[int, int]:
    if not isinstance(index_data, dict):
        raise ValueError(f"{PORTAL_INDEX_FILENAME} deve ser objeto JSON")
    _check_forbidden_keys(index_data, PORTAL_INDEX_FILENAME)

    if index_data.get("schema_version") != PORTAL_INDEX_SCHEMA_VERSION:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME} schema_version inválido: {index_data.get('schema_version')!r}"
        )
    count = _require_non_bool_int(index_data.get("count"), "count")
    if count != expected_count:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME} count={count} diverge de vagas.json ({expected_count})"
        )

    dictionaries = index_data.get("dict")
    if not isinstance(dictionaries, dict):
        raise ValueError(f"{PORTAL_INDEX_FILENAME}: dict ausente ou inválido")
    required_dicts = snapshot_contract.REQUIRED_DICTIONARIES | set(INDEX_INTERNED_COLUMNS)
    missing_dicts = required_dicts - set(dictionaries)
    if missing_dicts:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME}: dicionários ausentes: {', '.join(sorted(missing_dicts))}"
        )

    jobs = index_data.get("jobs")
    if not isinstance(jobs, dict):
        raise ValueError(f"{PORTAL_INDEX_FILENAME}: jobs ausente ou inválido")
    _check_forbidden_keys(jobs, f"{PORTAL_INDEX_FILENAME}.jobs")

    for col_name in INDEX_DENSE_COLUMNS:
        col = jobs.get(col_name)
        if not isinstance(col, list) or len(col) != expected_count:
            actual = len(col) if isinstance(col, list) else "não-lista"
            raise ValueError(
                f"{PORTAL_INDEX_FILENAME}: coluna {col_name} tem {actual} itens; esperado {expected_count}"
            )

    for sparse_col in ("pcd", "blind"):
        entries = jobs.get(sparse_col)
        if not isinstance(entries, list):
            raise ValueError(f"{PORTAL_INDEX_FILENAME}: {sparse_col} deve ser lista")
        for idx in entries:
            val = _require_non_bool_int(idx, f"{sparse_col} índice")
            if not 0 <= val < expected_count:
                raise ValueError(f"{PORTAL_INDEX_FILENAME}: índice inválido em {sparse_col}: {idx!r}")

    _validate_glassdoor_maps(index_data)

    chunk_size = _require_non_bool_int(index_data.get("detail_chunk_size"), "detail_chunk_size")
    if chunk_size <= 0:
        raise ValueError(f"{PORTAL_INDEX_FILENAME}: detail_chunk_size inválido: {chunk_size!r}")
    expected_chunks = math.ceil(expected_count / chunk_size) if expected_count > 0 else 0
    declared_chunks = _require_non_bool_int(index_data.get("detail_chunk_count"), "detail_chunk_count")
    if declared_chunks != expected_chunks:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME}: detail_chunk_count={declared_chunks}; esperado {expected_chunks}"
        )
    return chunk_size, expected_chunks


def _validate_details_chunks(
    details_dir: Path,
    details_dir_name: str,
    expected_count: int,
    chunk_size: int,
    expected_chunks: int,
) -> tuple[int, int, int]:
    if expected_chunks > 0 and not details_dir.is_dir():
        raise ValueError(f"diretório de detalhes ausente: {details_dir}")

    if details_dir.is_dir():
        extra_files = []
        for entry in details_dir.iterdir():
            if not entry.is_file():
                continue
            match = _CHUNK_FILE_RE.match(entry.name)
            if match and int(match.group(1)) >= expected_chunks:
                extra_files.append(entry.name)
        if extra_files:
            raise ValueError(
                f"chunks órfãos encontrados em {details_dir_name}: {', '.join(sorted(extra_files)[:10])}"
            )

    max_chunk_raw_bytes = 0
    max_chunk_gzip_bytes = 0
    total_details_raw_bytes = 0
    seen_rows = 0
    for chunk_idx in range(expected_chunks):
        chunk_path = details_dir / chunk_filename(chunk_idx)
        if not chunk_path.is_file():
            raise ValueError(f"chunk de detalhe ausente: {chunk_path}")
        c_raw = chunk_path.read_bytes()
        c_gz = len(gzip.compress(c_raw, compresslevel=6))
        total_details_raw_bytes += len(c_raw)
        max_chunk_raw_bytes = max(max_chunk_raw_bytes, len(c_raw))
        max_chunk_gzip_bytes = max(max_chunk_gzip_bytes, c_gz)
        try:
            c_data = json.loads(c_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"{chunk_path.name} inválido: {error}") from error
        if not isinstance(c_data, dict):
            raise ValueError(f"{chunk_path.name} deve ser objeto JSON")
        _check_forbidden_keys(c_data, chunk_path.name)
        if c_data.get("schema_version") != PORTAL_DETAILS_SCHEMA_VERSION:
            raise ValueError(f"{chunk_path.name}: schema_version inválido")
        if _require_non_bool_int(c_data.get("chunk_index"), f"{chunk_path.name}.chunk_index") != chunk_idx:
            raise ValueError(f"{chunk_path.name}: chunk_index divergente")
        expected_start = chunk_idx * chunk_size
        expected_len = min(chunk_size, expected_count - expected_start)
        chunk_start = _require_non_bool_int(c_data.get("start"), f"{chunk_path.name}.start")
        chunk_len = _require_non_bool_int(c_data.get("count"), f"{chunk_path.name}.count")
        if chunk_start != expected_start or chunk_len != expected_len:
            raise ValueError(
                f"{chunk_path.name}: janela start/count inválida ({chunk_start}/{chunk_len})"
            )
        for col_name in DETAIL_COLUMNS:
            col = c_data.get(col_name)
            if not isinstance(col, list) or len(col) != expected_len:
                raise ValueError(f"{chunk_path.name}: coluna {col_name} com tamanho inválido")
        for url in c_data["url"]:
            if not str(url).startswith("https://"):
                raise ValueError(f"{chunk_path.name}: URL inválida {url!r}")
        seen_rows += expected_len

    if seen_rows != expected_count:
        raise ValueError(f"chunks cobrem {seen_rows} vagas; esperado {expected_count}")
    return max_chunk_raw_bytes, max_chunk_gzip_bytes, total_details_raw_bytes


def validate_portal_payload(
    data_dir: Path | str,
    *,
    expected_count: int,
    max_index_raw_mb: float | None = None,
    max_index_gzip_mb: float | None = None,
    max_chunk_raw_kb: float | None = None,
) -> dict[str, Any]:
    """Validate contract, privacy and payload size budgets for the portal payload."""
    base = Path(data_dir)
    index_path = base / PORTAL_INDEX_FILENAME
    if not index_path.is_file():
        raise ValueError(f"arquivo ausente: {index_path}")

    raw_bytes = index_path.read_bytes()
    gzip_bytes = len(gzip.compress(raw_bytes, compresslevel=6))
    try:
        index_data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{PORTAL_INDEX_FILENAME} inválido: {error}") from error

    chunk_size, expected_chunks = _validate_index_data(index_data, expected_count)
    details_dir_name = str(index_data.get("details_dir") or PORTAL_DETAILS_DIRNAME)
    details_dir = _resolve_safe_details_dir(base, details_dir_name)
    max_chunk_raw_bytes, max_chunk_gzip_bytes, total_details_raw_bytes = _validate_details_chunks(
        details_dir, details_dir_name, expected_count, chunk_size, expected_chunks
    )

    cap_raw_mb = (
        max_index_raw_mb
        if max_index_raw_mb is not None
        else snapshot_contract.env_float("MAX_PORTAL_INDEX_RAW_MB", DEFAULT_MAX_PORTAL_INDEX_RAW_MB)
    )
    cap_gzip_mb = (
        max_index_gzip_mb
        if max_index_gzip_mb is not None
        else snapshot_contract.env_float("MAX_PORTAL_INDEX_GZIP_MB", DEFAULT_MAX_PORTAL_INDEX_GZIP_MB)
    )
    cap_chunk_kb = (
        max_chunk_raw_kb
        if max_chunk_raw_kb is not None
        else snapshot_contract.env_float("MAX_PORTAL_DETAIL_CHUNK_RAW_KB", DEFAULT_MAX_PORTAL_CHUNK_RAW_KB)
    )

    raw_mb = len(raw_bytes) / 1_048_576
    gzip_mb = gzip_bytes / 1_048_576
    max_chunk_kb = max_chunk_raw_bytes / 1024
    if cap_raw_mb > 0 and raw_mb > cap_raw_mb:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME} excedeu orçamento bruto: {raw_mb:.2f} MB > {cap_raw_mb:.2f} MB"
        )
    if cap_gzip_mb > 0 and gzip_mb > cap_gzip_mb:
        raise ValueError(
            f"{PORTAL_INDEX_FILENAME} excedeu orçamento gzip: {gzip_mb:.2f} MB > {cap_gzip_mb:.2f} MB"
        )
    if cap_chunk_kb > 0 and max_chunk_kb > cap_chunk_kb:
        raise ValueError(
            f"chunk de detalhe excedeu orçamento bruto: {max_chunk_kb:.1f} KB > {cap_chunk_kb:.1f} KB"
        )

    return {
        "count": expected_count,
        "chunk_count": expected_chunks,
        "chunk_size": chunk_size,
        "index_raw_bytes": len(raw_bytes),
        "index_gzip_bytes": gzip_bytes,
        "max_chunk_raw_bytes": max_chunk_raw_bytes,
        "max_chunk_gzip_bytes": max_chunk_gzip_bytes,
        "total_details_raw_bytes": total_details_raw_bytes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera e valida payload leve do portal a partir de vagas.json")
    parser.add_argument("--snapshot", default=str(Path(__file__).resolve().parents[1] / "docs" / "data" / "vagas.json"))
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_DETAIL_CHUNK_SIZE)
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args(argv)

    snapshot_path = Path(args.snapshot)
    output_dir = Path(args.output_dir) if args.output_dir else snapshot_path.parent
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    built = build_portal_payload(snapshot, output_dir, chunk_size=args.chunk_size)
    metrics = (
        validate_portal_payload(output_dir, expected_count=int(snapshot.get("count") or 0))
        if args.validate
        else built
    )
    vagas_raw = snapshot_path.stat().st_size
    vagas_gz = len(gzip.compress(snapshot_path.read_bytes(), compresslevel=6))
    print(
        f"vagas.json: {vagas_raw / 1_048_576:.2f} MB bruto ({vagas_gz / 1_048_576:.2f} MB gzip) | "
        f"portal-index.json: {metrics['index_raw_bytes'] / 1_048_576:.2f} MB bruto "
        f"({metrics['index_gzip_bytes'] / 1_048_576:.2f} MB gzip) | "
        f"{metrics['chunk_count']} chunks (max {metrics['max_chunk_raw_bytes'] / 1024:.1f} KB bruto / "
        f"{metrics['max_chunk_gzip_bytes'] / 1024:.1f} KB gzip)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
