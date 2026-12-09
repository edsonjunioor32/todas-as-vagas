# -*- coding: utf-8 -*-
"""Executa o pipeline público e gera o índice de aderência antes de descartar descrições."""
import json
import os
from pathlib import Path

import fit_requirements
import pipeline
from validate_fit import quarantine_pii_terms, validate_entry

ROOT = Path(__file__).resolve().parents[1]
FIT_JSON = ROOT / "docs" / "data" / "fit.json"


def _public_metadata(job):
    location = str(job.get("city") or job.get("state") or job.get("country") or "").strip()
    return {
        "t": str(job.get("title") or "")[:180],
        "e": str(job.get("company") or "")[:140],
        "l": location[:120],
        "w": str(job.get("work_model") or "")[:40],
        "d": str(job.get("published_date") or "")[:40],
    }


def _carry_forward_cached_entries(payload, jobs):
    """Preserve valid prior fit entries for active jobs whose descriptions were omitted (cache/checkpoint)."""
    fallback_env = os.environ.get("FIT_FALLBACK_PATH", "").strip()
    if not fallback_env or not jobs:
        return 0
    fallback_path = Path(fallback_env).expanduser()
    if not fallback_path.is_file() or fallback_path.stat().st_size == 0:
        return 0
    try:
        previous = json.loads(fallback_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    prev_terms = previous.get("terms")
    prev_jobs = previous.get("jobs")
    if not isinstance(prev_terms, list) or not isinstance(prev_jobs, dict) or not prev_jobs:
        return 0

    current_entries = payload.setdefault("jobs", {})
    current_terms = payload.setdefault("terms", [])
    term_index = {
        fit_requirements.normalize(term): idx
        for idx, term in enumerate(current_terms)
    }

    def remap_term(prev_idx):
        if not isinstance(prev_idx, int) or isinstance(prev_idx, bool) or not 0 <= prev_idx < len(prev_terms):
            return None
        label = prev_terms[prev_idx]
        key = fit_requirements.normalize(label)
        if not key:
            return None
        if key not in term_index:
            term_index[key] = len(current_terms)
            current_terms.append(label)
        return term_index[key]

    carried = 0
    for job in jobs:
        url = str(job.get("url") or "").strip().replace("http://", "https://", 1)
        if not url or url in current_entries:
            continue
        prev_entry = prev_jobs.get(url)
        if not isinstance(prev_entry, dict):
            continue
        if validate_entry(url, prev_entry, len(prev_terms)) is not None:
            continue
        rebuilt = {"q": prev_entry.get("q", 0)}
        for key in ("m", "p", "c", "x"):
            indices = []
            for idx in prev_entry.get(key) or []:
                mapped = remap_term(idx)
                if mapped is not None and mapped not in indices:
                    indices.append(mapped)
            rebuilt[key] = indices
        if not any(rebuilt[k] for k in ("m", "p", "c", "x")):
            continue
        current_entries[url] = rebuilt
        carried += 1

    if carried:
        payload["count"] = len(current_entries)
    return carried


def _attach_public_metadata_in_memory(payload, jobs):
    entries = payload.get("jobs") or {}
    for job in jobs:
        url = str(job.get("url") or "").strip().replace("http://", "https://", 1)
        if url in entries and isinstance(entries[url], dict):
            entries[url].update(_public_metadata(job))
    max_raw_mb = fit_requirements.DEFAULT_MAX_RAW_MB
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    size_mb = len(text.encode("utf-8")) / 1_048_576
    if size_mb > max_raw_mb:
        # These fields duplicate information already present in vagas.json and
        # are not needed to decode requirements. Drop only this optional
        # enrichment so catalogue growth cannot block the whole publication.
        optional_fields = ("t", "e", "l", "w", "d")
        for entry in entries.values():
            if isinstance(entry, dict):
                for field in optional_fields:
                    entry.pop(field, None)
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        size_mb = len(text.encode("utf-8")) / 1_048_576
        print(
            f"  aviso: metadados auxiliares removidos do fit.json para manter o índice "
            f"dentro do limite ({size_mb:.1f} MB)"
        )
    if size_mb > max_raw_mb:
        raise RuntimeError(
            f"fit index sem metadados excedeu limite de segurança: {size_mb:.1f} MB "
            f"(máximo {max_raw_mb:.1f} MB)"
        )
    return text, size_mb


def _write_fit_atomic(text):
    FIT_JSON.parent.mkdir(parents=True, exist_ok=True)
    temp = FIT_JSON.with_suffix(FIT_JSON.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, FIT_JSON)


def _quarantine_limits():
    try:
        max_rows = max(0, int(os.environ.get("FIT_MAX_QUARANTINED_ROWS", "50")))
    except (TypeError, ValueError):
        max_rows = 50
    try:
        max_ratio = min(1.0, max(0.0, float(os.environ.get("FIT_MAX_QUARANTINE_RATIO", "0.02"))))
    except (TypeError, ValueError):
        max_ratio = 0.02
    return max_rows, max_ratio


def _record_quarantine(rejected):
    print(f"  fit quarantine: {len(rejected)} entradas inválidas removidas")
    for item in rejected:
        print(f"  fit quarantine: {item['url']} — {item['reason']}")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    lines = [
        "",
        "### Entradas do índice de aderência em quarentena",
        "",
        f"Foram removidas **{len(rejected)}** entradas inválidas; o catálogo principal não foi alterado.",
        "",
        "| URL | Motivo |",
        "|---|---|",
    ]
    lines.extend(
        f"| {item['url'].replace('|', '%7C')} | {item['reason'].replace('|', '%7C')} |"
        for item in rejected
    )
    try:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write("\n".join(lines) + "\n")
    except OSError as error:
        print(f"  aviso: não foi possível registrar a quarentena no resumo: {error}")


def quarantine_invalid_entries(payload):
    """Remove isolated invalid fit entries while preserving the main catalog."""
    entries = payload.get("jobs") or {}
    terms = payload.get("terms") or []
    if not isinstance(entries, dict) or not isinstance(terms, list):
        raise RuntimeError("fit index inválido antes da quarentena")
    valid, rejected = {}, []
    for url, entry in entries.items():
        reason = validate_entry(url, entry, len(terms))
        if reason:
            rejected.append({"url": str(url), "reason": reason})
        else:
            valid[url] = entry
    if not rejected:
        return payload, []
    max_rows, max_ratio = _quarantine_limits()
    ratio = len(rejected) / len(entries) if entries else 1.0
    if not valid:
        raise RuntimeError("todas as entradas do fit.json foram rejeitadas; publicação bloqueada")
    if len(rejected) > max_rows:
        raise RuntimeError(
            f"quarentena do fit excedeu o limite: {len(rejected)} entradas (máximo {max_rows})"
        )
    if ratio > max_ratio:
        raise RuntimeError(
            f"proporção de quarentena do fit excedeu o limite: {ratio:.2%} (máximo {max_ratio:.2%})"
        )
    updated = dict(payload)
    updated["jobs"] = valid
    updated["count"] = len(valid)
    _record_quarantine(rejected)
    return updated, rejected


def _fallback_fit_count(fallback_path: Path) -> int:
    if not fallback_path.is_file() or fallback_path.stat().st_size == 0:
        return 0
    try:
        data = json.loads(fallback_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    jobs = data.get("jobs")
    try:
        return int(
            data.get("count")
            if data.get("count") is not None
            else (len(jobs) if isinstance(jobs, dict) else 0)
        )
    except (TypeError, ValueError):
        return 0


def export_fit_index(jobs):
    try:
        fit_requirements.export_fit_index(jobs, FIT_JSON)
        payload = json.loads(FIT_JSON.read_text(encoding="utf-8"))
        carried = _carry_forward_cached_entries(payload, jobs)
        payload, pii_quarantine = quarantine_pii_terms(payload)
        if any(pii_quarantine.values()):
            print(
                "  fit quarantine: itens com aparência de PII removidos "
                f"(termos={pii_quarantine['terms']}, referências={pii_quarantine['references']}, "
                f"vagas do índice={pii_quarantine['entries']}); valores omitidos"
            )
        text, size_mb = _attach_public_metadata_in_memory(payload, jobs)
        payload, rejected = quarantine_invalid_entries(payload)
        if rejected:
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            size_mb = len(text.encode("utf-8")) / 1_048_576
        count = payload["count"]
        if count == 0:
            fallback_env = os.environ.get("FIT_FALLBACK_PATH", "").strip()
            if fallback_env and _fallback_fit_count(Path(fallback_env).expanduser()) > 0:
                raise RuntimeError(
                    "extração produziu índice de aderência vazio com fallback válido disponível"
                )
        _write_fit_atomic(text)
        suffix = f" ({carried} preservadas do cache)" if carried else ""
        print(f"  índice de aderência: {count} vagas{suffix} · {size_mb:.2f} MB · {FIT_JSON.relative_to(ROOT)}")
    except Exception as error:
        fallback = Path(os.environ.get("FIT_FALLBACK_PATH", "")).expanduser()
        if not fallback.is_file() or fallback.stat().st_size == 0:
            raise
        FIT_JSON.parent.mkdir(parents=True, exist_ok=True)
        FIT_JSON.write_bytes(fallback.read_bytes())
        message = (
            "índice de aderência preservado da última versão válida; "
            f"a coleta principal continuará: {type(error).__name__}: {str(error)[:240]}"
        )
        print(f"  AVISO: {message}")
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as summary:
                summary.write(f"\n> **Aviso:** {message}\n")


def main():
    pipeline.main(before_persist=export_fit_index)


if __name__ == "__main__":
    main()
