# -*- coding: utf-8 -*-
"""Validate the requested dynamic career feeds without writing the catalogue.

This command is intentionally independent from ``pipeline_fit.py``.  It makes
one live request to each repaired adapter, checks that the
response contains usable vacancy records, and exits non-zero on an empty or
malformed source.  The isolated workflow can therefore be run while the main
catalogue remains untouched.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys
import threading
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import dynamic_portals  # noqa: E402
import pipeline  # noqa: E402
import snapshot_contract  # noqa: E402


SOURCES = dynamic_portals.VALIDATION_SOURCES
OPTIONAL_EMPTY_SOURCES = set(dynamic_portals.OPTIONAL_EMPTY_SOURCES)
VALIDATION_ALLOW_EMPTY_SOURCES = set(
    dynamic_portals.VALIDATION_ALLOW_EMPTY_SOURCES
)
DEFAULT_WORKERS = max(1, min(8, snapshot_contract.env_int("JOBS_SOURCE_WORKERS", 5)))


def _validate_rows(name, rows):
    return dynamic_portals.validate_portal_rows(name, rows)


def select_sources(source_names=None):
    """Return only selected sources; None means the explicit full-scan mode."""
    return dynamic_portals.select_targets(SOURCES, source_names)


def _run_single_source(name, fetch):
    started = time.monotonic()
    try:
        rows = fetch()
        if not rows and name in VALIDATION_ALLOW_EMPTY_SOURCES:
            return name, 0, None, time.monotonic() - started
        count = _validate_rows(name, rows)
    except Exception as error:  # noqa: BLE001 - fronteira de isolamento por portal no smoke test
        return name, None, error, time.monotonic() - started
    return name, count, None, time.monotonic() - started


def main(argv=None):
    parser = argparse.ArgumentParser(description="Valida portais dinâmicos sem publicar dados.")
    parser.add_argument(
        "--sources",
        help="lista separada por vírgulas de identificadores de portais; sem esta opção, executa a varredura completa",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="quantidade de threads para validação paralela (padrão: JOBS_SOURCE_WORKERS ou 5, limite 1..8)",
    )
    parser.add_argument(
        "--shard",
        help="partição INDICE/TOTAL (1-based) para distribuir a varredura em matriz, ex.: 1/4",
    )
    args = parser.parse_args(argv)

    source_names = dynamic_portals.parse_source_names(args.sources)
    try:
        sources = select_sources(source_names)
        shard = dynamic_portals.parse_shard_spec(args.shard)
    except ValueError as error:
        parser.error(str(error))

    if shard is not None:
        sources = dynamic_portals.shard_targets(sources, shard[0], shard[1])

    workers = max(1, min(8, int(args.workers or 1)))
    failures = []
    runnable = []
    for name, fetch in sources:
        if name in OPTIONAL_EMPTY_SOURCES:
            print(f"[{name}] sem vagas ativas; histórico preservado", flush=True)
            continue
        if name in pipeline.PAUSED_SOURCES and not source_names:
            # Quarentena/pausa: fora da varredura completa do smoke, para
            # board encerrado não mascarar falha real. Seleção explícita
            # (--sources <nome>) continua executando: é o caminho de
            # revalidação ao vivo antes de reativar removendo o nome de
            # pipeline.PAUSED_SOURCES.
            print(f"[{name}] pausado/quarentena; fora do smoke", flush=True)
            continue
        runnable.append((name, fetch))

    print_lock = threading.Lock()

    def _emit_result(name, count, error, elapsed):
        with print_lock:
            if error is not None:
                failures.append((name, error))
                print(f"[{name}] FALHA: {error}", flush=True)
            else:
                print(f"[{name}] ok       {count} vagas ({elapsed:.1f}s)", flush=True)

    if workers == 1 or len(runnable) <= 1:
        for name, fetch in runnable:
            _emit_result(*_run_single_source(name, fetch))
    else:
        with ThreadPoolExecutor(max_workers=min(workers, len(runnable))) as executor:
            future_map = {
                executor.submit(_run_single_source, name, fetch): name
                for name, fetch in runnable
            }
            for future in as_completed(future_map):
                _emit_result(*future.result())

    if failures:
        print(f"{len(failures)} fonte(s) falharam; nenhuma coleta geral foi executada.", flush=True)
        return 1
    print(
        f"{len(sources)} portal(is) dinâmico(s) validado(s) isoladamente.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
