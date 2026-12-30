# -*- coding: utf-8 -*-
"""Multi-portal ETL: collect, normalize, classify, store and export."""
# General collection can be triggered manually through the GitHub workflow.
# Rendered career pages are verified by their adapters before publication.
# Telegram alerts run only after the public snapshot passes validation.
import argparse
import concurrent.futures
import gzip
import json
import math
import os
import sys
import tempfile
import time
from collections import Counter
from datetime import date
from pathlib import Path

import classify
import glassdoor
import storage
from sources import (
    REGISTRY,
    gupy as gupy_source,
    recrutei as recrutei_source,
    smartrecruiters_brazil,
    solides as solides_source,
)
from sources import _detail_cache as detail_cache
from sources import _errors as source_errors

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DB_PATH = HERE / "data" / "jobs.db"
JSON_PATH = ROOT / "docs" / "data" / "vagas.json"
GLASSDOOR_MANIFEST_PATH = HERE / "data" / "glassdoor_profiles.json"
GLASSDOOR_CACHE_PATH = HERE / "data" / "glassdoor_cache.json"

# Every registered source is expected to expose public vacancies unless it is
# explicitly documented as a feed that can legitimately be empty. Keep this
# allowlist small: empty required feeds are integration failures and must not
# replace the last valid snapshot.
# docusign: quarentena reversível desde 2026-12-28. A API Jibe
# (careers.docusign.com/api/jobs) redireciona para a página institucional
# www.docusign.com/lp/careers-update, onde a DocuSign informa indisponibilidade
# da página de carreiras por outage de terceiro; os hosts Jibe/iCIMS também
# não responderam e nenhuma API pública substituta foi evidenciada. O coletor
# fica intacto: reativar removendo daqui e de OPTIONAL_EMPTY_SOURCES em
# dynamic_portals.py quando a API voltar a responder JSON. Enquanto pausada,
# o snapshot anterior é preservado e a fonte sai do alerta de falha.
# Quarentena reversível (fatia 4, 2026-12-28): 13 boards Quickin/Recrut.AI
# encerrados, revalidados ao vivo em 2026-12-28 com 1 requisição pública
# cada no padrão do coletor -- Quickin alterna 403/404 para board
# inexistente (não é anti-bot) e Recrut.AI responde 404; nenhum respondeu
# vivo ou vazio legítimo. Pausar aqui retira da coleta ativa (registro
# geral, merge dinâmico e smoke dinâmico), preserva as vagas armazenadas
# até a janela normal de publicação e tira do alerta de portais sem
# responder (failed_sources), sem apagar seed nem histórico. Reativar =
# revalidar ao vivo (200 com vagas ou vazio confirmado) e remover o nome
# deste conjunto; se o board voltar vazio legítimo, repor também o
# allow_empty no pipeline (a seed já o mantém, ex.: commcenter).
#   Quickin (jobs.quickin.io/<board>/jobs): infovagas 403, jobi-hub 404,
#     conexgp 403, metrisdho 404, koria 403, bymomagroup 404,
#     fpdhconsultoria 404, soulemure 403, evangelizar 404, dommainc 403.
#   Recrut.AI (<board>.jobs.recrut.ai): bravante 404, novomateus 404,
#     commcenter 404.
QUARANTINED_DEAD_BOARDS = frozenset({
    "infovagas", "jobi-hub", "conexgp", "metrisdho", "koria",
    "bymomagroup", "fpdhconsultoria", "soulemure", "evangelizar",
    "dommainc", "bravante", "novomateus", "commcenter",
})
PAUSED_SOURCES = frozenset(
    {"azify", "assefaz", "cprocco", "atitude", "docusign"} | QUARANTINED_DEAD_BOARDS
)

ALLOW_EMPTY_SOURCES = frozenset({
    "fiotec", "saleco",
    # Compleo is a multi-company ATS: an individual employer may legitimately
    # have no open roles, which should clear its old vacancies from the index.
    "providerit", "beq", "emphasys", "mootit", "slmandic", "frigelar",
    "grupokyly", "ctdoagro", "grupolagoa", "lncarreira", "rhvital",
    "grupobembarato", "faisrh", "excelenciarh", "grandy", "agiliza",
    "slmandic.slmandichospitais", "harpiait",
    # Compleo boards added by the 2026-12-11 enumeration (seed externa em
    # compleo_boards_seed.json): same multi-company rationale as above.
    "adaptworks", "adere", "agroconsult", "atenajobs", "exedconsulting",
    "finchsolucoes", "gruposynoro", "huntrh", "ibptech",
    "incluperecursoshumanos", "lince", "llcrewing", "lp2consultoria",
    "macedoerocha", "mperfetto", "projeart", "rumosolucoes", "stautrh",
    "superhar", "wayon",
    # Compleo legado ({tenant}.compleo.com.br) mesclado ao fluxo Compleo
    # atual em 2026-12-12 (pattern legacy na seed compleo_boards_seed.json,
    # allow_empty): mesmo racional multi-empresa acima; tenant que zerar
    # limpa a fonte em vez de falhar ou preservar snapshot velho.
    "grupoultra", "imec", "pro7", "grupoguiarh", "onthejobrh", "hiring",
    "handsrh", "rcsoftware", "comecarh", "eneva", "sow",
    "pinheirosupermercado", "wkrecursoshumanos", "holden", "grupodombosco",
    "grupoconeleste", "damyller", "vortigodigital",
    "lepusrecrutamentoeselecaoti", "ctfmgacc",
    # Recrut.AI boards validated live with no vacancies on 2026-12-11
    # (allow_empty na seed recrutai_boards_seed.json). commcenter saiu
    # daqui na quarentena de 2026-12-28 (board encerrado, 404): pausado
    # não é vazio legítimo; a seed mantém o allow_empty do coletor.
    "carreirassolareviva", "clin", "gcb", "mdcnossostalentos",
    # Workday tenants validated with only 1-2 Brazilian vacancies on
    # 2026-12-12 (allow_empty na seed workday_boards_seed.json): a week
    # with no Brazilian vacancy clears the source instead of failing it
    # or preserving a stale snapshot.
    "genesys", "fico", "transocean-brazil", "workday-fiserv",
    "houlihan-lokey", "spectris-pms", "trafigura", "fis", "goto",
    "expanscience",
    # Workday tenants validated with only 1-2 Brazilian vacancies in the
    # 2026-12-29 re-enumeration (allow_empty na seed): same rationale.
    "qiagen", "resmed", "tate-and-lyle", "dow", "elementis", "arxada",
    "csg", "volaris-group", "wri-brasil", "elekta", "expedia-group",
    # Oracle global boards validated with <=5 Brazilian vacancies on
    # 2026-12-12 (allow_empty na seed oracle_boards_seed.json, filtro
    # brazil_only): zero Brazilian vacancies is a legitimate state.
    "americantowerbrazil", "ihg", "hoya", "convergint",
    # Elera Renovaveis: unico item e banco de curriculos de 2021,
    # rende 0 apos o corte de idade; fonte prospectiva allow_empty.
    "elerarenovaveis",
    # Eightfold tenants validated with only 1-2 Brazilian vacancies on
    # 2026-12-12 (allow_empty na seed eightfold_boards_seed.json): a
    # week with no Brazilian vacancy clears the source instead of
    # failing it or preserving a stale snapshot.
    "ericsson", "morganstanley", "paypal", "amdocs", "britishcouncil",
    "infineon", "nvidia",
    # Rippling tenants validated with only 1 Brazilian vacancy on
    # 2026-12-12 (allow_empty na seed rippling_boards_seed.json): a
    # week with no Brazilian vacancy clears the source instead of
    # failing it or preserving a stale snapshot.
    "sunco-lighting", "caliza", "wingz", "argyle", "rallyware",
    "well-done-chemical", "ip-house",
    # Boards validados ao vivo vazios em 2026-12-12 (investigação dos
    # portais sem resposta): responderam 200 com catálogo vazio
    # confirmado, então zero vagas limpa a fonte em vez de gerar
    # UNEXPECTED_EMPTY e preservar snapshot velho. allow_empty também
    # nas seeds Oracle/Mindsight/Quickin e no coletor Convagas.
    "arcorbrasil", "bancooriginal", "entera", "indiq", "overlabs",
    "rhville", "voerh",
    # Trakstar tenants validated with only 1 Brazilian vacancy on
    # 2026-12-15 (allow_empty na seed trakstar_boards_seed.json): a
    # week with no Brazilian vacancy clears the source instead of
    # failing it or preserving a stale snapshot.
    "zeitview", "vida-shoes", "edclub",
    # Fiserv (Phenom, careers.fiserv.com): filtro de país no servidor via
    # widget refineSearch; em 2026-12-28 a agregação da faceta reportou
    # Brazil: 0 num catálogo global de 411 vagas, então zero vagas BR limpa
    # a fonte em vez de falhar. O coletor só aceita zero com a agregação
    # Brazil: 0 explícita e falha se a varredura passar do orçamento de
    # páginas registrado. A fonte workday-fiserv segue separada, acima.
    "fiserv",
    # Benway (fonte agregada pelo sitemap-vagas.xml, 2026-12-29): zero
    # vagas após corte de frescor/filtros, com sitemap íntegro e sem
    # falhas, é vazio legítimo e limpa a fonte; sitemap ilegível ou
    # falha de detalhe sinaliza erro e preserva o snapshot.
    "benway",
})
NONEMPTY_SOURCES = frozenset(
    {name for name, _fetch in REGISTRY if name not in ALLOW_EMPTY_SOURCES}
    | PAUSED_SOURCES
)

CHECKPOINT_SCHEMA_VERSION = 1
CHECKPOINT_ENV = "JOBS_COLLECTION_CHECKPOINT_DIR"


def load_glassdoor_cache():
    """Load optional public Glassdoor data without blocking vacancy ETL."""
    manifest_path = Path(
        os.environ.get("GLASSDOOR_MANIFEST_PATH") or GLASSDOOR_MANIFEST_PATH
    )
    cache_path = Path(os.environ.get("GLASSDOOR_CACHE_PATH") or GLASSDOOR_CACHE_PATH)
    try:
        return glassdoor.load_cache(cache_path, manifest_path)
    except Exception as error:
        print(f"  aviso: cache Glassdoor ignorado: {str(error)[:180]}")
        return None

def sources_to_preserve(failed_sources):
    """Return unavailable sources whose last valid rows must remain eligible."""
    failed = {
        str(source).strip()
        for source in (failed_sources or [])
        if str(source).strip()
    }
    # A failed Gupy search must not make cached jobs look current. The source
    # only returns to the snapshot after a successful public MCP collection.
    failed.discard("gupy")
    return sorted(failed | PAUSED_SOURCES)


def greenhouse_health_from_metrics(source_metrics):
    """Return Greenhouse board health without coupling callers to metric layout."""
    return next(
        (
            metric.get("health")
            for metric in source_metrics or []
            if metric.get("name") == "greenhouse"
        ),
        None,
    )


def smartrecruiters_health_from_metrics(source_metrics):
    """Return SmartRecruiters company health from collection metrics."""
    return next(
        (
            metric.get("health")
            for metric in source_metrics or []
            if metric.get("name") == "smartrecruiters_brazil"
        ),
        None,
    )


def persist_smartrecruiters_seed(source_metrics):
    """Persist SmartRecruiters seed candidates after rows are stored.

    ``fetch`` writes no state; this is the only seed write and the caller
    invokes it after ``storage.upsert``, so no state is recorded before
    the vacancies are persisted and a dry-run (which returns earlier)
    writes nothing.
    """
    health = smartrecruiters_health_from_metrics(source_metrics)
    if not health:
        return 0
    return smartrecruiters_brazil.persist_seed_candidates(health)


def selected_registry(names):
    if not names:
        return [
            (name, fetch)
            for name, fetch in REGISTRY
            if name not in PAUSED_SOURCES
        ]
    wanted = {part.strip().lower() for part in names.split(",") if part.strip()}
    selected = [
        (name, fetch)
        for name, fetch in REGISTRY
        if name in wanted and name not in PAUSED_SOURCES
    ]
    missing = wanted - {name for name, _ in selected}
    if missing:
        paused = missing & PAUSED_SOURCES
        if paused:
            raise SystemExit(f"Paused source(s): {', '.join(sorted(paused))}")
        raise SystemExit(f"Unknown source(s): {', '.join(sorted(missing))}")
    return selected


def _env_int(name, default, minimum=1, maximum=16):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


_ROW_TEXT_FIELDS = (
    "company", "area", "seniority", "work_model", "city", "state", "country",
    "market", "salary_currency", "published_date", "expires_date", "description",
    "source_status", "source_type", "source_publication_type",
)
_ROW_LIST_FIELDS = ("skills", "contract_types", "levels", "categories")


def _validate_source_rows(name, rows):
    """Keep valid rows while quarantining malformed records individually."""
    valid = []
    dropped = 0
    try:
        iterator = iter(rows)
    except TypeError:
        return [], 1

    for row in iterator:
        if not isinstance(row, dict):
            dropped += 1
            continue
        item = dict(row)
        title, url = item.get("title"), item.get("url")
        if not isinstance(title, str) or not title.strip():
            dropped += 1
            continue
        if not isinstance(url, str) or not url.strip():
            dropped += 1
            continue

        source = item.get("source")
        if source is None or (isinstance(source, str) and not source.strip()):
            source = name
        elif not isinstance(source, str) or source.strip().casefold() != name.casefold():
            dropped += 1
            continue
        item["source"] = name
        item["title"] = title.strip()
        item["url"] = url.strip()
        item["native_id"] = item.get("native_id") or ""
        item["company"] = item.get("company") or ""

        malformed = False
        for field in _ROW_TEXT_FIELDS:
            value = item.get(field)
            if value is not None and not isinstance(value, str):
                malformed = True
                break
        native_id = item.get("native_id")
        if native_id is not None and (
            isinstance(native_id, bool) or not isinstance(native_id, (str, int))
        ):
            malformed = True
        for field in ("salary_min", "salary_max"):
            value = item.get(field)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                malformed = True
        for field in _ROW_LIST_FIELDS:
            value = item.get(field)
            if value is None:
                item[field] = []
            elif isinstance(value, str):
                item[field] = [value] if value.strip() else []
            elif isinstance(value, (list, tuple, set)) and all(
                isinstance(part, str) for part in value
            ):
                item[field] = sorted(value) if isinstance(value, set) else list(value)
            else:
                malformed = True
        for field in ("pcd", "blind_selection"):
            value = item.get(field)
            if value is not None and not isinstance(value, (bool, int)):
                malformed = True
        if malformed:
            dropped += 1
            continue
        try:
            json.dumps(item, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            dropped += 1
            continue
        valid.append(item)
    return valid, dropped


def _collect_source(index, name, fetch):
    started = time.perf_counter()
    source_health = None
    try:
        fetched = fetch()
        if fetched is None:
            fetched = []
        if isinstance(fetched, dict):
            raise TypeError("the adapter returned an object instead of a job list")
        source_health = (
            getattr(fetched, "greenhouse_health", None)
            or getattr(fetched, "smartrecruiters_health", None)
            or getattr(fetched, "browserless_health", None)
        )
        fetched = list(fetched)
        valid, dropped = _validate_source_rows(name, fetched)
        error = (
            f"discarded {dropped} malformed vacancy row(s)"
            if dropped else ""
        )
        error_category = source_errors.INVALID_ROWS if dropped else ""
        if name in NONEMPTY_SOURCES and not valid:
            empty_error = "returned zero vacancies; preserving the last valid snapshot"
            error = f"{error}; {empty_error}" if error else empty_error
            error_category = source_errors.UNEXPECTED_EMPTY
        return {
            "index": index,
            "name": name,
            "rows": valid,
            "dropped": dropped,
            "seconds": time.perf_counter() - started,
            "error": error,
            "error_category": error_category,
            "health": source_health,
        }
    except Exception as error:  # noqa: BLE001 - isolation boundary: one source never stops the run
        # Some adapters can return a useful partial result while reporting
        # board-level failures (notably Greenhouse). Preserve those rows and
        # mark the source unhealthy so storage keeps the last valid snapshot
        # for boards that were temporarily blocked.
        partial = getattr(error, "rows", None) or []
        source_health = (
            getattr(error, "greenhouse_health", None)
            or getattr(error, "smartrecruiters_health", None)
            or getattr(error, "browserless_health", None)
            or getattr(partial, "greenhouse_health", None)
            or getattr(partial, "smartrecruiters_health", None)
            or getattr(partial, "browserless_health", None)
        )
        valid_partial, dropped = _validate_source_rows(name, partial)
        detail = str(error)[:180]
        if dropped:
            detail = f"{detail}; discarded {dropped} malformed partial row(s)"[:180]
        return {
            "index": index,
            "name": name,
            "rows": valid_partial,
            "dropped": dropped,
            "seconds": time.perf_counter() - started,
            "error": detail,
            "error_category": source_errors.classify_error(error),
            "health": source_health,
        }


def _checkpoint_path(checkpoint_dir, name):
    """Return a safe per-source checkpoint path."""
    safe_name = "".join(
        character if character.isalnum() or character in "-_." else "_"
        for character in str(name)
    )
    return Path(checkpoint_dir) / f"{safe_name}.json.gz"


def _read_checkpoint(checkpoint_dir, name):
    """Load one successful source result, ignoring corrupt or stale files."""
    if not checkpoint_dir:
        return None
    path = _checkpoint_path(checkpoint_dir, name)
    try:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            payload = json.load(source)
    except (OSError, EOFError, json.JSONDecodeError, TypeError, ValueError):
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != CHECKPOINT_SCHEMA_VERSION
        or payload.get("source") != name
        or payload.get("status") != "ok"
        or not isinstance(payload.get("rows"), list)
    ):
        return None
    rows, dropped = _validate_source_rows(name, payload["rows"])
    if dropped:
        return None
    if name in NONEMPTY_SOURCES and not rows:
        return None
    return {
        "rows": rows,
        "dropped": int(payload.get("dropped") or 0),
        "seconds": float(payload.get("seconds") or 0.0),
        "health": payload.get("health"),
    }


def _write_checkpoint(checkpoint_dir, name, result):
    """Atomically persist a successful source result for a later retry."""
    if not checkpoint_dir or result.get("error"):
        return
    path = _checkpoint_path(checkpoint_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    sanitized_rows = [
        {key: value for key, value in row.items() if key != "description"}
        if isinstance(row, dict)
        else row
        for row in (result.get("rows") or [])
    ]
    payload = {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "status": "ok",
        "source": name,
        "rows": sanitized_rows,
        "dropped": result.get("dropped") or 0,
        "seconds": result.get("seconds") or 0.0,
        "health": result.get("health"),
    }
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as target:
            temporary = Path(target.name)
            with gzip.GzipFile(fileobj=target, mode="wb", mtime=0) as compressed:
                compressed.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError) as error:
        # A checkpoint is an optimization. Never turn a successful collection
        # into a failed one because a cache volume is unavailable.
        print(f"  aviso: checkpoint de {name} não foi salvo: {error}")
        if temporary:
            temporary.unlink(missing_ok=True)


def _browserless_usage_text(source_metrics):
    """``btg: ok, 1/50 chamadas, 12,3s`` por fonte que usou o Browserless."""
    parts = []
    for item in source_metrics or []:
        health = item.get("health")
        usage = health.get("browserless") if isinstance(health, dict) else None
        if not isinstance(usage, dict):
            continue
        status = str(usage.get("status") or "desconhecido")
        reason = str(usage.get("reason") or "")
        label = status if not reason or reason == status else f"{status}/{reason}"
        seconds = f"{float(usage.get('seconds') or 0):.1f}".replace(".", ",")
        parts.append(
            f"{item.get('name')}: {label}, "
            f"{int(usage.get('calls') or 0)}/{int(usage.get('max_calls') or 0)} "
            f"chamadas, {seconds}s"
        )
    return "; ".join(parts)


def collect(registry, checkpoint_dir=None, persist_checkpoints=True):
    """Collect sources concurrently and resume completed sources from checkpoints.

    With ``persist_checkpoints=False`` (dry-run/simulation) checkpoints
    may be read but none is written, so the run records no state.
    """
    if not registry:
        return [], [], []
    checkpoint_dir = checkpoint_dir or os.environ.get(CHECKPOINT_ENV, "").strip()
    checkpoint_dir = Path(checkpoint_dir) if checkpoint_dir else None
    results = [None] * len(registry)
    pending = []
    for index, (name, fetch) in enumerate(registry):
        cached = _read_checkpoint(checkpoint_dir, name)
        if cached is None:
            pending.append((index, name, fetch))
            continue
        results[index] = {
            "index": index,
            "name": name,
            "rows": cached["rows"],
            "dropped": cached["dropped"],
            "seconds": cached["seconds"],
            "error": "",
            "health": cached.get("health"),
            "resumed": True,
        }
        print(
            f"  [{name:14}] retomada do checkpoint: {len(cached['rows']):>6} vagas"
        )

    if not pending:
        rows = [row for result in results for row in result["rows"]]
        failed = []
        metrics = [
            {
                "name": result["name"],
                "status": "ok",
                "jobs": len(result["rows"]),
                "dropped": result["dropped"],
                "seconds": result["seconds"],
                "health": result.get("health"),
                "resumed": True,
            }
            for result in results
        ]
        return rows, failed, metrics

    workers = min(len(pending), _env_int("JOBS_SOURCE_WORKERS", 5, maximum=8))
    print(f"  concorrência entre fontes: {workers}")
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(_collect_source, index, name, fetch): index
            for index, name, fetch in pending
        }
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            results[result["index"]] = result
            if persist_checkpoints:
                _write_checkpoint(checkpoint_dir, result["name"], result)
            browserless_usage = _browserless_usage_text([result])
            if browserless_usage:
                print(f"  [{result['name']:14}] Browserless: {browserless_usage}")
            if result["error"]:
                category = source_errors.label(result.get("error_category"))
                print(
                    f"  [{result['name']:14}] FALHA [{category}] {result['error']} "
                    f"({result['seconds']:.1f}s)"
                )
                continue
            suffix = f" · {result['dropped']} inválidas descartadas" if result["dropped"] else ""
            status = "ok" if result["rows"] else "vazio"
            print(
                f"  [{result['name']:14}] {status:5} {len(result['rows']):>6} vagas "
                f"({result['seconds']:.1f}s){suffix}"
            )

    rows = [row for result in results for row in result["rows"]]
    failed = [result["name"] for result in results if result["error"]]
    metrics = [
        {
            "name": result["name"],
            "status": "falha" if result["error"] else ("ok" if result["rows"] else "vazio"),
            "error_category": (result.get("error_category") or "") if result["error"] else "",
            "jobs": len(result["rows"]),
            "dropped": result["dropped"],
            "seconds": result["seconds"],
            "resumed": bool(result.get("resumed")),
            "health": result.get("health"),
        }
        for result in results
    ]
    return rows, failed, metrics



def normalize_market(rows):
    """Normalize source-specific geography before publication."""
    for row in rows:
        source = str(row.get("source") or "").strip().casefold()
        market = str(row.get("market") or "").strip().casefold()
        if source == "yellowipe":
            row["market"] = "Global - Portugal"
            continue
        if source == "senior" and market == "global":
            row["market"] = "BR"
            continue
        location = str(row.get("city") or "").strip().casefold()
        if location in {"brazil", "brasil"}:
            row["market"] = "BR"
    return rows


def infer_work_models(rows):
    """Infer a missing Brazilian modality once, before writing the database."""
    inferred = 0
    remote_locations = {"br", "brasil", "brazil", "remoto", "remote", "home office"}
    for row in rows:
        if str(row.get("source") or "").strip().casefold() == "linkedin":
            continue
        if str(row.get("work_model") or "").strip():
            continue
        location = str(row.get("city") or "").strip().casefold()
        country = str(row.get("country") or "").strip().casefold()
        market = str(row.get("market") or "").strip().casefold()
        is_brazil = country in {"br", "brasil", "brazil"} or market == "br"
        if not is_brazil:
            continue
        if location in remote_locations:
            row["work_model"] = "remote"
        elif location:
            row["work_model"] = "on-site"
        else:
            continue
        inferred += 1
    return inferred

def dedupe_native(rows):
    unique = {}
    for row in rows:
        key = f"{row['source']}:{row.get('native_id') or row.get('url')}"
        unique[key] = row
    return list(unique.values())

def sanitize_future_publication_dates(rows, today=None):
    """Clear impossible portal dates without discarding the vacancy.

    A portal can expose a clock-skewed or malformed publication date in the
    future. Keeping that value would make the integrity validator reject the
    entire snapshot. Clearing only the invalid field preserves the row and
    lets storage use its first-seen date as the safe fallback.
    """
    today = today or storage.local_today().isoformat()
    corrected = Counter()
    for row in rows:
        published = str(row.get("published_date") or "").strip()
        date_prefix = published[:10]
        if (
            len(date_prefix) == 10
            and date_prefix[4] == "-"
            and date_prefix[7] == "-"
            and date_prefix > today
        ):
            source = str(row.get("source") or "desconhecida").strip() or "desconhecida"
            corrected[source] += 1
            row["published_date"] = ""
    return dict(sorted(corrected.items()))



def discard_unknown_market(rows):
    """Exclude vacancies whose market could not be identified."""
    kept = [
        row for row in rows
        if str(row.get("market") or "").strip() not in {"", "Não informado"}
    ]
    return kept, len(rows) - len(kept)

def active_feed_sources_for_prune(rows, failed, selected_sources=None):
    """Retain the existing history policy using rows before the age filter."""
    returned = {row.get("source") for row in rows}
    return {
        source for source in storage.ACTIVE_PUBLIC_FEED_SOURCES
        if (source in returned and source not in failed)
        or (selected_sources is not None and source not in selected_sources)
    }


def discard_old_publications(rows, cutoff, today=None, max_age_months=2):
    """Drop rows whose normalized publication date is older than the cutoff.

    Rows without a portal-supplied date are retained here. The database uses
    their first-seen date as the fallback and expires them after two months.
    Gupy rows require public evidence from either its candidate MCP search or
    the legacy explicit publication fields, plus a publication date inside the
    strict calendar-month window. A future application deadline is not a
    substitute for current publication.
    """
    today = today or storage.local_today().isoformat()
    gupy_cutoff = storage.months_ago(
        date.fromisoformat(today), max(0, max_age_months)
    ).isoformat()
    feed_cutoff = storage.active_feed_cutoff(today)
    kept, dropped = [], 0
    for row in rows:
        published = str(row.get("published_date") or "")[:10]
        if row.get("source") == "gupy":
            verified = gupy_source.is_verified_public_listing(row)
            if not verified or not published or published < gupy_cutoff:
                dropped += 1
            else:
                kept.append(row)
            continue
        if (
            published
            and published < (feed_cutoff if row.get("source") in storage.ACTIVE_PUBLIC_FEED_SOURCES else cutoff)
        ):
            dropped += 1
        else:
            kept.append(row)
    return kept, dropped


def partition_publication_rows(rows, cutoff, today=None, max_age_months=2):
    """Retain collected feed rows for history while filtering public eligibility."""
    eligible, dropped = discard_old_publications(rows, cutoff, today, max_age_months)
    eligible_ids = {id(row) for row in eligible}
    persisted = [
        row for row in rows
        if id(row) in eligible_ids or row.get("source") in storage.ACTIVE_PUBLIC_FEED_SOURCES
    ]
    return persisted, eligible, dropped


def _detail_reuse_text(detail_stats):
    """``senior 3.100 de 3.232 (96%)`` for each source that used the detail cache."""
    parts = []
    for source, stats in sorted((detail_stats or {}).items()):
        hits, misses = int(stats.get("hits", 0)), int(stats.get("misses", 0))
        looked_up = hits + misses
        if not looked_up:
            continue
        share = round(100 * hits / looked_up)
        parts.append(
            f"{source} {hits:,} de {looked_up:,} ({share}%)".replace(",", ".")
        )
    return ", ".join(parts)


def write_actions_summary(source_metrics, phases, total_jobs, failed, volume_alerts=None,
                          detail_stats=None):
    """Expose timing and source health in the GitHub Actions run summary."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    ordered = sorted(source_metrics, key=lambda item: item["seconds"], reverse=True)
    volume_alerts = volume_alerts or []
    categories = {
        item.get("name"): source_errors.label(item.get("error_category"))
        for item in source_metrics
    }
    failed_text = ", ".join(
        f"{name} ({categories[name]})" if categories.get(name) else name
        for name in failed
    ) if failed else "nenhuma"
    by_category = Counter(categories.get(name) or "sem categoria" for name in failed)
    lines = [
        "## Atualização do Portal Todas as Vagas",
        "",
        f"- **Vagas consolidadas:** {total_jobs:,}".replace(",", "."),
        f"- **Fontes com falha:** {failed_text}",
    ]
    if by_category:
        lines.append(
            "- **Falhas por categoria:** "
            + ", ".join(f"{name} {count}" for name, count in sorted(by_category.items()))
        )
    detail_reuse = _detail_reuse_text(detail_stats)
    if detail_reuse:
        lines.append(f"- **Detalhes reaproveitados do cache:** {detail_reuse}")
    browserless_usage = _browserless_usage_text(source_metrics)
    if browserless_usage:
        lines.append(f"- **Browserless (fallback BTG/The Muse):** {browserless_usage}")
    lines += [
        f"- **Fontes com queda de volume:** "
        f"{', '.join(a['source'] for a in volume_alerts) if volume_alerts else 'nenhuma'}",
        f"- **Tempo total do pipeline Python:** {phases.get('total', 0):.1f}s",
        "",
    ]
    if volume_alerts:
        lines.extend([
            "### Queda de volume (abaixo de 50% da mediana de 7 dias)",
            "",
            "| Fonte | Vagas agora | Mediana recente | Execuções na base |",
            "|---|---:|---:|---:|",
        ])
        lines.extend(
            f"| {a['source']} | {a['jobs']} | {a['baseline']:g} | {a['runs']} |"
            for a in volume_alerts
        )
        lines.append("")
    lines += [
        "### Tempos por etapa",
        "",
        "| Etapa | Tempo |",
        "|---|---:|",
    ]
    lines.extend(f"| {name} | {seconds:.1f}s |" for name, seconds in phases.items())
    lines.extend([
        "",
        "### Fontes mais demoradas",
        "",
        "| Fonte | Situação | Vagas | Tempo |",
        "|---|---|---:|---:|",
    ])
    lines.extend(
        f"| {item['name']} | {item['status']}"
        f"{' (' + categories[item['name']] + ')' if categories.get(item['name']) else ''}"
        f" | {item['jobs']} | {item['seconds']:.1f}s |"
        for item in ordered
    )
    try:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write("\n".join(lines) + "\n")
    except OSError as error:
        print(f"  aviso: não foi possível gravar o resumo da execução: {error}")


def main(before_persist=None):
    """Run the public ETL, optionally extending rows before descriptions are dropped."""
    pipeline_started = time.perf_counter()
    phases = {}
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="collect without writing files")
    parser.add_argument("--sources", default=os.environ.get("JOBS_SOURCES", ""),
                        help="comma-separated source names for a partial run")
    parser.add_argument("--fresh-days", type=int, default=3,
                        help="keep jobs seen in this many recent collection dates")
    parser.add_argument("--max-age-months", type=int, default=2,
                        help="discard jobs published more than this many months ago")
    args = parser.parse_args()

    os.environ["JOBS_MAX_AGE_MONTHS"] = str(max(0, args.max_age_months))
    registry = selected_registry(args.sources)
    selected_sources = {name for name, _ in registry}
    print("=" * 72)
    print(f"  Radar de Vagas — coleta de {len(registry)} fontes públicas")
    print("=" * 72)
    stage_started = time.perf_counter()
    cached_details = detail_cache.start(str(DB_PATH))
    if detail_cache.is_active():
        print(
            f"  cache de detalhes: {cached_details} entradas válidas "
            f"(TTL {detail_cache.ttl_days():g} dias)"
        )
    rows, failed, source_metrics = collect(
        registry,
        checkpoint_dir=os.environ.get(CHECKPOINT_ENV, "").strip(),
        persist_checkpoints=not args.dry_run,
    )
    phases["Coleta das fontes"] = time.perf_counter() - stage_started
    stage_started = time.perf_counter()
    rows = normalize_market(rows)
    rows = dedupe_native(rows)
    active_feed_sources = active_feed_sources_for_prune(
        rows, failed, selected_sources if args.sources else None
    )
    collection_today = storage.local_today().isoformat()
    future_publications = sanitize_future_publication_dates(
        rows, today=collection_today
    )
    if future_publications:
        print(
            "  datas de publicação futuras corrigidas: "
            + ", ".join(
                f"{source} ({count})"
                for source, count in future_publications.items()
            )
        )
    max_age_days = storage.publication_max_age_days(collection_today)
    publication_cutoff = storage.publication_cutoff(
        today=collection_today,
        max_age_months=max(0, args.max_age_months),
        max_age_days=max_age_days,
    )
    rows, eligible_rows, old_dropped = partition_publication_rows(
        rows,
        publication_cutoff,
        today=collection_today,
        max_age_months=max(0, args.max_age_months),
    )
    counts = Counter(row["source"] for row in eligible_rows)
    print("-" * 72)
    print(f"  coletadas: {len(rows)} vagas · fontes: {len(registry)-len(failed)}/{len(registry)}")
    window = (
        f"{max_age_days} dias (sexta a segunda)"
        if max_age_days is not None
        else f"{max(0, args.max_age_months)} meses"
    )
    print(
        f"  corte: publicadas desde {publication_cutoff} · janela: {window} · "
        f"Gupy: corte estrito de {max(0, args.max_age_months)} meses · "
        f"{old_dropped} antigas/inverificáveis excluídas do catálogo"
    )
    print(f"  por portal: {dict(sorted(counts.items()))}")
    if failed:
        print(f"  fontes indisponíveis: {', '.join(failed)}")

    if PAUSED_SOURCES:
        print(
            "  fontes pausadas (vagas armazenadas preservadas até a janela normal): "
            + ", ".join(sorted(PAUSED_SOURCES))
        )

    if not rows:
        raise SystemExit("No jobs were collected; refusing to overwrite the public snapshot")

    work_models_inferred = infer_work_models(rows)
    for row in rows:
        classify.classify(row)
    rows, unknown_market_dropped = discard_unknown_market(rows)
    eligible_ids = {id(row) for row in eligible_rows}
    eligible_rows = [row for row in rows if id(row) in eligible_ids]
    phases["Normalização e classificação"] = time.perf_counter() - stage_started
    print(
        f"  mercado não informado: {unknown_market_dropped} vagas descartadas · "
        f"{work_models_inferred} modalidades inferidas antes da gravação"
    )

    if args.dry_run:
        sample = dict(rows[0])
        sample.pop("description", None)
        print(f"  amostra pública: {sample}")
        print("  dry-run: nenhum arquivo foi alterado")
        phases["total"] = time.perf_counter() - pipeline_started
        detail_stats = detail_cache.summary()
        detail_cache.stop()
        write_actions_summary(
            source_metrics, phases, len(rows), failed, detail_stats=detail_stats
        )
        return

    stage_started = time.perf_counter()
    if before_persist:
        before_persist(eligible_rows)
    conn = storage.connect(str(DB_PATH))
    before = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    linkedin_work_models_reset = 0
    if "linkedin" in selected_sources and "linkedin" not in failed:
        linkedin_work_models_reset = storage.upsert_linkedin_snapshot(
            conn, rows, today=collection_today
        )
    else:
        storage.upsert(conn, rows, today=collection_today)
    successful_metrics = [metric for metric in source_metrics
                          if metric.get("name") in selected_sources
                          and metric.get("name") not in failed
                          and metric.get("status") in ("ok", "vazio")
                          and metric.get("dropped") == 0]
    successful_sources = {metric["name"] for metric in successful_metrics}
    suppress_sources = {
        metric["name"] for metric in successful_metrics
        if metric["name"] in ALLOW_EMPTY_SOURCES and metric.get("jobs") == 0
    }
    # A complete Benway sitemap replaces the entire catalog, even when
    # nonempty. Suppress history first, then restore only observed jobs.
    if "benway" in successful_sources:
        suppress_sources.add("benway")
    storage.reconcile_snapshot_suppression(conn, suppress_sources, rows, successful_sources)
    if "smartrecruiters_brazil" in selected_sources:
        # Seed state is written only now, after the vacancies are stored;
        # dry-run returned above and never reaches this point.
        persist_smartrecruiters_seed(source_metrics)
    # Health is tracked per source, separately from row retention. Paused
    # sources were not attempted on purpose: they are not failures, must
    # not enter failed_sources or the outage warning, and any stale
    # failure timestamp from before the pause is cleared. Their stored
    # rows stay preserved through paused_sources in export_snapshot.
    storage.update_source_health(
        conn,
        attempted_sources=set(selected_sources),
        failed_sources=set(failed),
        observed_at=storage.utc_now_iso(),
        paused_sources=set(PAUSED_SOURCES),
    )
    # Silent degradation: a source that "succeeds" with far fewer jobs than
    # its recent median. Compared before recording this run's sample.
    healthy_sources = set(selected_sources) - set(failed) - set(PAUSED_SOURCES)
    volume_observed_at = storage.utc_now_iso()
    volume_alerts = storage.source_volume_alerts(
        conn, counts, healthy_sources, observed_at=volume_observed_at
    )
    storage.record_source_volumes(
        conn, counts, healthy_sources, observed_at=volume_observed_at
    )
    detail_stats = detail_cache.summary()
    detail_stored = detail_cache.persist(conn)
    detail_cache.stop()
    for source, stats in detail_stats.items():
        print(
            f"  detalhes {source}: {stats.get('hits', 0)} reaproveitados, "
            f"{stats.get('misses', 0)} buscados, {stats.get('stored', 0)} guardados"
        )
    if detail_stored:
        print(f"  cache de detalhes: {detail_stored} entradas gravadas")
    for alert in volume_alerts:
        print(
            f"::warning title=Queda de volume::{alert['source']}: {alert['jobs']} vagas "
            f"(mediana de {alert['baseline']:g} em {alert['runs']} execuções recentes)"
        )
    recrutei_repaired = 0
    if "recrutei" in selected_sources and "recrutei" not in failed:
        candidates = conn.execute(
            """
            SELECT job_uid, url, city, work_model
            FROM jobs
            WHERE source = 'recrutei'
              AND (
                  LOWER(TRIM(COALESCE(city, ''))) IN (
                      'brasil', 'brazil', 'não informado', 'nao informado'
                  )
                  OR LOWER(TRIM(COALESCE(city, ''))) LIKE 'publicada %'
              )
            """
        ).fetchall()
        repairs = recrutei_source.repair_historical_rows([
            {
                "job_uid": job_uid,
                "url": url,
                "city": city,
                "work_model": work_model,
            }
            for job_uid, url, city, work_model in candidates
        ])
        recrutei_repaired = storage.apply_source_repairs(conn, repairs)
    senior_markets_repaired = storage.rewrite_source_market(
        conn,
        "senior",
        "global",
        "BR",
    )
    yellowipe_markets_repaired = storage.rewrite_source_market_all(
        conn,
        "yellowipe",
        "Global - Portugal",
    )
    solides_urls_repaired = storage.rewrite_source_urls(
        conn,
        "solides",
        solides_source.canonical_url,
    )
    totvs_removed = 0
    if "totvs" in selected_sources and "totvs" not in failed:
        totvs_removed = storage.purge_source_rows_not_in_uids(
            conn,
            "totvs",
            [
                f"totvs:{row.get('native_id') or row['url']}"
                for row in rows
                if row["source"] == "totvs"
            ],
        )
    modality_inferred = storage.infer_missing_work_models(conn)
    greenhouse_removed = 0
    greenhouse_health = greenhouse_health_from_metrics(source_metrics)
    if "greenhouse" in selected_sources and greenhouse_health:
        # Reconcile board-by-board. A partial source failure must not prevent
        # healthy boards (such as ilia) from removing jobs that disappeared,
        # while failed boards keep their last valid rows for a later retry.
        greenhouse_removed = storage.reconcile_greenhouse_boards(
            conn, greenhouse_health
        )
    if "greenhouse" in selected_sources and "greenhouse" not in failed:
        greenhouse_removed += storage.purge_greenhouse_non_brazil(
            conn,
            [
                f"greenhouse:{row.get('native_id') or row['url']}"
                for row in rows
                if row["source"] == "greenhouse"
            ],
        )
    is_partial = bool(args.sources)
    pruned = storage.prune(
        conn,
        keep_days=120,
        today=collection_today,
        max_age_months=max(0, args.max_age_months),
        active_feed_sources=active_feed_sources,
        max_age_days=max_age_days,
        selected_sources=selected_sources if is_partial else None,
        # A partial/incomplete SmartRecruiters scan keeps its previous
        # rows in history for the explicit extra retention window; the
        # public display limit below is unchanged.
        partial_catalog_sources=(
            {"smartrecruiters_brazil"}
            if "smartrecruiters_brazil" in failed
            else None
        ),
    )
    vacuum_result = storage.maybe_vacuum(conn)
    if vacuum_result["vacuumed"]:
        print(
            f"  compactação SQLite (VACUUM): {vacuum_result['freelist_pages']}/"
            f"{vacuum_result['page_count']} páginas livres "
            f"({vacuum_result['freelist_ratio']:.1%})"
        )
    after = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    snapshot_failed_sources = sorted(set(failed) - set(PAUSED_SOURCES))
    count, size_mb = storage.export_snapshot(
        conn,
        str(JSON_PATH),
        fresh_days=max(1, args.fresh_days),
        today=collection_today,
        max_age_months=max(0, args.max_age_months),
        max_age_days=max_age_days,
        source_counts=dict(sorted(counts.items())),
        active_feed_sources=active_feed_sources,
        failed_sources=snapshot_failed_sources,
        paused_sources=sorted(PAUSED_SOURCES),
        glassdoor_cache=load_glassdoor_cache(),
        selected_sources=selected_sources if is_partial else None,
    )
    conn.close()
    phases["Banco e fotografia pública"] = time.perf_counter() - stage_started
    phases["total"] = time.perf_counter() - pipeline_started
    print(f"  base histórica: {after} vagas ({after-before+pruned:+d} nesta execução; {pruned} removidas; {greenhouse_removed} Greenhouse reconciliadas; {totvs_removed} TOTVS obsoletas/inválidas; {solides_urls_repaired} links Sólides corrigidos; {senior_markets_repaired} mercados Senior corrigidos; {yellowipe_markets_repaired} mercados YellowIpe corrigidos; {recrutei_repaired} localizações Recrutei reparadas; {modality_inferred} modalidades inferidas; {linkedin_work_models_reset} rótulos LinkedIn antigos limpos)")
    print(f"  base pública: {count} vagas · {size_mb:.2f} MB · {JSON_PATH.relative_to(ROOT)}")
    print(
        "  tempos: "
        + " · ".join(f"{name}: {seconds:.1f}s" for name, seconds in phases.items())
    )
    write_actions_summary(
        source_metrics, phases, count, failed, volume_alerts, detail_stats=detail_stats
    )
    print("=" * 72)


if __name__ == "__main__":
    main()
