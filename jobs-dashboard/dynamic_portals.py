# -*- coding: utf-8 -*-
"""Registro e utilitários compartilhados para validação e mesclagem de portais dinâmicos.

Centraliza as tabelas de fontes usadas por ``merge_dynamic_portals.py`` e
``validate_dynamic_portals.py``, evitando divergências silenciosas quando um
adaptador dinâmico é adicionado ou ajustado.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from sources import (
    benway,
    bradesco,
    digisystem,
    experian,
    ey,
    geekhunter,
    heineken,
    journy,
    levva,
    ntconsult,
    pwc,
    quickin,
    requested_careers,
    requested_portals_03092026,
    requested_portals_27082026,
    requested_portals_28082026,
    requested_portals_29082026,
    rippling,
    trakstar,
    sankhya_senior,
    skeelo,
    smartrecruiters_brazil,
    spassu,
    wellfound,
    workable,
    workable_brazil,
)

TargetEntry = tuple[str, Callable[[], list[dict[str, Any]]]]

SHARED_CORE_TARGETS: tuple[TargetEntry, ...] = (
    ("experian", experian.fetch),
    ("spassu", spassu.fetch),
    ("levva", levva.fetch),
    ("infovagas", quickin.fetch),
    ("digisystem", digisystem.fetch),
    ("docusign", requested_careers.fetch_docusign),
    ("smartrecruiters_brazil", smartrecruiters_brazil.fetch),
    ("dbccompany", requested_careers.fetch_dbccompany),
    ("boschgroup", requested_careers.fetch_boschgroup),
    ("sankhya", sankhya_senior.fetch_sankhya),
    ("senior", sankhya_senior.fetch_senior),
    ("bradesco", bradesco.fetch),
    ("nttdata", geekhunter.fetch_ntt_data),
)

BATCH_TARGETS: tuple[TargetEntry, ...] = (
    requested_portals_27082026.TARGETS
    + requested_portals_28082026.TARGETS
    + requested_portals_29082026.TARGETS
    + requested_portals_03092026.TARGETS
)

SHARED_TARGETS: tuple[TargetEntry, ...] = SHARED_CORE_TARGETS + BATCH_TARGETS

MERGE_ONLY_TARGETS: tuple[TargetEntry, ...] = (
    ("ntconsult", ntconsult.fetch),
)

VALIDATION_ONLY_TARGETS: tuple[TargetEntry, ...] = (
    ("pwc", pwc.fetch),
    ("journy", journy.fetch),
    ("skeelo", skeelo.fetch),
    # Rippling genérico: um target por tenant da seed, validado no
    # smoke dinâmico como a Skeelo (mesma plataforma, fonte própria);
    # a coleta diária é pelo registro geral/pipeline.
    # Trakstar genérico: mesmo padrão (Sensedia segue na fonte própria).
) + rippling.TARGETS + trakstar.TARGETS + (
    ("heineken", heineken.fetch),
    ("wellfound", wellfound.fetch),
    ("recargapay", workable.fetch),
    ("workable_brazil", workable_brazil.fetch),
    # Benway: fonte agregada pelo sitemap, coleta no pipeline e
    # validação isolada; zero após frescor/filtros é vazio legítimo.
    ("benway", benway.fetch),
    ("ey", ey.fetch),
)

MERGE_TARGETS: tuple[TargetEntry, ...] = (
    SHARED_CORE_TARGETS + MERGE_ONLY_TARGETS + BATCH_TARGETS
)

VALIDATION_SOURCES: tuple[TargetEntry, ...] = (
    SHARED_TARGETS + VALIDATION_ONLY_TARGETS
)

# Fontes registradas sem vagas ativas no momento: permanecem monitoradas pelo
# pipeline geral, mas não devem bloquear smoke tests ou merges parciais.
# docusign entrou em 2026-12-28 em quarentena reversível (outage de terceiro
# na página de carreiras, ver PAUSED_SOURCES em pipeline.py): o validador e o
# merge dinâmico pulam a execução e preservam o histórico até a reativação.
OPTIONAL_EMPTY_SOURCES: frozenset[str] = frozenset({"fiotec", "saleco", "docusign"})

# Fontes allow_empty do validador: tenants Rippling/Trakstar validados
# com só 1 vaga BR podem zerar legitimamente; o smoke registra 0 vagas
# em vez de falhar (diferente de OPTIONAL_EMPTY_SOURCES, que nem executa).
VALIDATION_ALLOW_EMPTY_SOURCES: frozenset[str] = frozenset(
    name for name, config in rippling.TENANTS.items() if config["allow_empty"]
) | frozenset(
    name for name, config in trakstar.TENANTS.items() if config["allow_empty"]
) | frozenset({"benway"})


def parse_source_names(raw: str | None) -> list[str] | None:
    """Split a comma-separated CLI --sources argument."""
    if raw is None:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


def select_targets(
    targets: Sequence[TargetEntry],
    source_names: Iterable[str] | None = None,
) -> tuple[TargetEntry, ...]:
    """Select requested targets preserving target order; None means full scan."""
    if source_names is None:
        return tuple(targets)

    requested = {str(name).strip() for name in source_names if str(name).strip()}
    if not requested:
        raise ValueError("informe pelo menos um identificador em --sources")

    available = {name for name, _fetch in targets}
    unknown = requested - available
    if unknown:
        raise ValueError(f"fonte(s) desconhecida(s): {', '.join(sorted(unknown))}")

    return tuple((name, fetch) for name, fetch in targets if name in requested)


def parse_shard_spec(spec: str | None) -> tuple[int, int] | None:
    """Parse an INDEX/TOTAL shard specification (1-based inclusive)."""
    if spec is None or not str(spec).strip():
        return None
    parts = [part.strip() for part in str(spec).split("/")]
    if len(parts) != 2:
        raise ValueError(f"formato de shard inválido ({spec!r}); use INDICE/TOTAL, ex.: 1/4")
    try:
        shard_index = int(parts[0])
        shard_total = int(parts[1])
    except ValueError as error:
        raise ValueError(
            f"formato de shard inválido ({spec!r}); use inteiros em INDICE/TOTAL"
        ) from error
    if shard_total < 1 or shard_index < 1 or shard_index > shard_total:
        raise ValueError(
            f"shard fora dos limites ({shard_index}/{shard_total}); "
            "exige 1 <= INDICE <= TOTAL"
        )
    return shard_index, shard_total


def shard_targets(
    targets: Sequence[TargetEntry],
    shard_index: int,
    shard_total: int,
) -> tuple[TargetEntry, ...]:
    """Distribute targets across shards via deterministic round-robin."""
    if shard_total < 1 or shard_index < 1 or shard_index > shard_total:
        raise ValueError(
            f"shard fora dos limites ({shard_index}/{shard_total}); "
            "exige 1 <= INDICE <= TOTAL"
        )
    zero_based = shard_index - 1
    return tuple(
        target
        for position, target in enumerate(targets)
        if position % shard_total == zero_based
    )


def validate_portal_rows(name: str, rows: Any) -> int:
    """Verify minimum structural integrity of rows returned by one portal adapter."""
    if not rows:
        raise RuntimeError("a fonte retornou zero vagas")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("a fonte retornou um registro que não é objeto")
        native_id = str(row.get("native_id") or "").strip()
        title = str(row.get("title") or "").strip()
        url = str(row.get("url") or "").strip()
        if not native_id or not title or not url:
            raise RuntimeError("há vaga sem native_id, título ou URL")
        if native_id in seen:
            raise RuntimeError(f"native_id duplicado: {native_id}")
        seen.add(native_id)
        if row.get("source") != name:
            raise RuntimeError(
                f"registro {native_id} está marcado como {row.get('source')!r}"
            )
    return len(seen)


def source_uids(rows: Iterable[dict[str, Any]], source: str) -> list[str]:
    """Compute canonical storage UIDs for rows belonging to ``source``."""
    return [
        f"{source}:{row.get('native_id') or row['url']}"
        for row in rows
        if row.get("source") == source
    ]


def atomic_copy_replace(source_path: Path, target_path: Path) -> None:
    """Replace target_path via a temporary file in target_path.parent (avoids EXDEV)."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, staged_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    os.close(fd)
    staged = Path(staged_name)
    try:
        shutil.copy2(source_path, staged)
        os.replace(staged, target_path)
    except Exception:  # noqa: BLE001 - limpa arquivo temporário antes de propagar erro
        staged.unlink(missing_ok=True)
        raise
