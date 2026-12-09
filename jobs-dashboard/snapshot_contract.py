# -*- coding: utf-8 -*-
"""Single source of truth for the public v4 catalog snapshot contract."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

UTC = timezone.utc
LOCAL_TIMEZONE = ZoneInfo("America/Fortaleza")

SNAPSHOT_SCHEMA_VERSION = 4
SOURCE_WARNING_AFTER_HOURS = 24
DEFAULT_FRESH_DAYS = 3
DEFAULT_MAX_AGE_MONTHS = 2
MIN_GUARDED_SNAPSHOT_COUNT = 10000
MIN_ALLOWED_SNAPSHOT_RATIO = 0.5

REQUIRED_COLUMNS_ORDER: tuple[str, ...] = (
    "title", "src", "cmp", "area", "sen", "wm", "mk", "co", "city",
    "pub", "seen", "exp", "url", "np", "sk", "smin", "smax", "cur",
    "pcd", "blind", "ct", "status", "type", "publication_type",
)
REQUIRED_COLUMNS: frozenset[str] = frozenset(REQUIRED_COLUMNS_ORDER)

GLASSDOOR_COLUMNS_ORDER: tuple[str, ...] = ("gdr", "gdc", "gdu", "gdt")
GLASSDOOR_COLUMNS: frozenset[str] = frozenset(GLASSDOOR_COLUMNS_ORDER)

GLASSDOOR_FALLBACK_COLUMNS_ORDER: tuple[str, ...] = ("gfr", "gfu", "gft")
GLASSDOOR_FALLBACK_COLUMNS: frozenset[str] = frozenset(GLASSDOOR_FALLBACK_COLUMNS_ORDER)

REQUIRED_DICTIONARIES_ORDER: tuple[str, ...] = (
    "source", "company", "area", "seniority",
    "work_model", "market", "country", "currency",
)
REQUIRED_DICTIONARIES: frozenset[str] = frozenset(REQUIRED_DICTIONARIES_ORDER)

FORBIDDEN_KEYS: frozenset[str] = frozenset({
    "description", "descricao", "requirements", "requisitos", "email", "phone",
})
PRIVATE_KEYS: frozenset[str] = FORBIDDEN_KEYS

GUPY_TALENT_POOL_TYPE = "vacancy_type_talent_pool"
GUPY_PUBLIC_EVIDENCE_PAIRS: tuple[tuple[str, str], ...] = (
    ("published", "external"),
    ("public_search", "candidate_mcp"),
)
GUPY_TALENT_POOL_RE = re.compile(
    r"\b(?:banco\s+(?:de\s+)?talentos?|talent\s+pool)\b", re.I
)


def local_today() -> date:
    return datetime.now(LOCAL_TIMEZONE).date()


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_iso_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return as_utc(parsed)


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def is_unsafe_snapshot_drop(
    previous_count: Any,
    current_count: Any,
    *,
    min_guarded: int = MIN_GUARDED_SNAPSHOT_COUNT,
    min_ratio: float = MIN_ALLOWED_SNAPSHOT_RATIO,
) -> bool:
    try:
        previous = int(previous_count or 0)
        current = int(current_count or 0)
    except (TypeError, ValueError):
        return False
    return previous >= min_guarded and current < previous * min_ratio


def is_gupy_public_evidence(
    status: Any,
    publication_type: Any,
    job_type: Any,
    title: Any,
) -> bool:
    status_norm = str(status or "").strip().casefold()
    pub_norm = str(publication_type or "").strip().casefold()
    type_norm = str(job_type or "").strip().casefold()
    title_str = str(title or "")
    if (status_norm, pub_norm) not in GUPY_PUBLIC_EVIDENCE_PAIRS:
        return False
    if not type_norm or type_norm == GUPY_TALENT_POOL_TYPE:
        return False
    return not GUPY_TALENT_POOL_RE.search(title_str)


def validate_snapshot_structure(data: dict[str, Any], count: int) -> str | None:
    """Validate structural keys, column lengths, forbidden keys, and dictionaries."""
    if FORBIDDEN_KEYS & set(data):
        keys = ", ".join(sorted(FORBIDDEN_KEYS & set(data)))
        return f"fotografia contém campos privados na raiz: {keys}"

    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return "jobs ausente ou inválido"
    if FORBIDDEN_KEYS & set(jobs):
        keys = ", ".join(sorted(FORBIDDEN_KEYS & set(jobs)))
        return f"fotografia contém campos privados nas colunas: {keys}"

    missing_columns = REQUIRED_COLUMNS - set(jobs)
    if missing_columns:
        return "colunas ausentes: " + ", ".join(sorted(missing_columns))

    for name in REQUIRED_COLUMNS_ORDER:
        values = jobs.get(name)
        if not isinstance(values, list) or len(values) != count:
            actual = len(values) if isinstance(values, list) else "não-lista"
            return f"coluna {name} tem {actual} itens; esperado: {count}"

    dictionaries = data.get("dict")
    if not isinstance(dictionaries, dict):
        return "dict ausente ou inválido"
    missing_dictionaries = REQUIRED_DICTIONARIES - set(dictionaries)
    if missing_dictionaries:
        return "dicionários ausentes: " + ", ".join(sorted(missing_dictionaries))
    return None
