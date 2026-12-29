# -*- coding: utf-8 -*-
"""Cache de notas para as empresas do catálogo de vagas.

Extraído de ``glassdoor.py`` em 16/11/2026 sem mudança de comportamento;
``glassdoor`` reexporta estes nomes para manter a compatibilidade.
"""
from __future__ import annotations

import copy
import re
import time
from datetime import (
    date,
    datetime,
    timedelta,
)

from glassdoor_common import (
    GlassdoorError,
    _CATALOG_RESOLUTION_SOURCES,
    _CATALOG_RESOLUTION_STATUSES,
    _iso_date,
    _local_date,
    _rating,
    _review_count,
    _safe_error,
    _utc_iso,
    CACHE_PRUNE_ABSENT_DAYS,
    CATALOG_REFRESH_QUOTA_DIVISOR,
    canonical_company_profile_url,
    company_key,
    DEFAULT_BACKOFF_SECONDS,
    DEFAULT_CATALOG_BATCH_SIZE,
    DEFAULT_CATALOG_BROWSERLESS_MAX_CALLS,
    DEFAULT_CATALOG_PROFILE_DELAY_SECONDS,
    DEFAULT_CATALOG_TIME_BUDGET_SECONDS,
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    GlassdoorConfigurationError,
    MAX_CATALOG_BATCH_SIZE,
    MAX_CATALOG_BROWSERLESS_MAX_CALLS,
    MAX_CATALOG_OFFSET,
    ProfileDataUnavailable,
    RATED_REFRESH_TTL_DAYS,
    SYSTEMIC_FAILURE_STREAK_LIMIT,
    SYSTEMIC_PROBE_BASE_DELAY_SECONDS,
    SYSTEMIC_PROBE_MAX_ATTEMPTS,
    SYSTEMIC_PROBE_MAX_DELAY_SECONDS,
)
from glassdoor_profiles import (
    MalformedProfilePayload,
    _browserless_endpoint,
    _browserless_token,
    browserless_enabled,
    fetch_profile,
    omkar_enabled,
    resolve_catalog_profile_via_browserless,
)


# Sufixos jurídicos que o Glassdoor costuma omitir ("Wiz, Inc." -> "Wiz").
_LEGAL_SUFFIX_RE = re.compile(
    r"[\s,.\-]+(?:ltda|limitada|s\.?\s?/?\s?a|eireli|epp|me|inc|incorporated|llc|"
    r"ltd|limited|gmbh|ag|corp|corporation|co|plc|b\.?\s?v|s\.?\s?r\.?\s?l|"
    r"s\.?\s?l|oy|ab|sas|spa|pte)\.?\s*$",
    re.IGNORECASE,
)
# Textos do portal ou títulos de vaga que chegam no campo de empresa.
_INVALID_COMPANY_RE = re.compile(
    r"\bvagas?\b|homologa[cç][aã]o|processo seletivo|banco de talentos|"
    r"\b\d+\s*(?:-\s*)?(?:month|months|meses|m[eê]s)\b|\bftc\b|"
    r"p[aá]gina de carreiras?|trabalhe conosco|"
    r"junte-se (?:a n[óo]s|[àa] nossa equipe|ao nosso time)|"
    r"fa[çc]a parte do nosso time",
    re.IGNORECASE,
)
MAX_COMPANY_NAME_LENGTH = 120

# Recrutadoras verificadas cujas vagas são de clientes anonimizados:
# consultar/publicar a nota da recrutadora nas vagas do cliente seria
# nota errada. Conjunto fechado e exato (chave normalizada); só entra
# nome verificado empresa a empresa. "BM Vagas" e "Vagas Consultoria"
# já caíam no \bvagas?\b; a Efficace, nome real da segunda, precisa
# da marca explícita para não consumir consulta nem exibir nota.
_RECRUITER_COMPANY_KEYS = frozenset({
    "bm vagas",
    "vagas consultoria",
    "efficace pessoas negocios",
})

# Cache negativo com TTL por causa: ausência definitiva não consome lote
# toda semana, erro transitório volta em poucos dias e nome inválido nunca
# consome consulta. ``None`` significa "não revisitar automaticamente".
FAILURE_TTL_DAYS: dict[str, int | None] = {
    "no_exact_profile": 60,
    "multiple_exact_profiles": 60,
    "different_company": 60,
    "no_rating": 60,
    "invalid_company_name": None,
    "network_error": 3,
    "rate_limited": 1,
    "omkar_unavailable": 1,
    "resolver_error": 3,
    "browserless_search_error": 3,
    # Indisponibilidade sistêmica confirmada (pausa + sondagens sem sucesso,
    # ou recuperação após a pausa): a empresa não falhou sozinha, volta à
    # fila na próxima execução, sem o TTL de 3 dias do erro de rede isolado.
    "provider_unavailable": 0,
    # Erro genérico de parsing/configuração: não é rede, não alimenta a
    # trava sistêmica e revisita em uma semana.
    "unexpected_error": 7,
    "unknown_legacy": 7,
    # Nem chegou a consultar: volta à fila na próxima execução.
    "browserless_disabled": 0,
    "browserless_misconfigured": 0,
    "browserless_budget_exhausted": 0,
    "resolver_not_configured": 0,
    "browserless_not_allowed": 0,
}
_FAILURE_REASONS = frozenset(FAILURE_TTL_DAYS)
_SYSTEMIC_FAILURE_REASONS = frozenset({
    "network_error", "omkar_unavailable", "resolver_error", "browserless_search_error",
})


_NETWORK_ERROR_MARKERS = (
    "timed out",
    "timeout",
    "connection reset",
    "connection aborted",
    "temporary failure in name resolution",
    "name or service not known",
    "network is unreachable",
    "remote end closed",
    "eof occurred",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
)


def classify_failure(error: object) -> str:
    """Classifica a causa da ausência de nota para o TTL do cache negativo.

    ``network_error`` é estreito de propósito: só timeout, erro de conexão
    comprovado, HTTP 5xx ou marcador inequívoco de rede. Exceção genérica
    de parsing/configuração vira ``unexpected_error`` e não alimenta a
    trava de falhas sistêmicas consecutivas.
    """
    if isinstance(error, MalformedProfilePayload):
        return "unexpected_error"
    code = getattr(error, "code", None)
    message = str(error or "").casefold()
    if code == 429 or "429" in message or "rate limit" in message or "too many requests" in message:
        return "rate_limited"
    original = error
    while getattr(original, "primary_error", None) is not None:
        original = original.primary_error
        if isinstance(original, MalformedProfilePayload):
            return "unexpected_error"
    if "omkar_glassdoor_endpoint ausente" in message or "endpoint omkar ausente" in message or "connection refused" in message:
        return "omkar_unavailable"
    if "outro país" in message or "id diferente" in message or "empresa diferente" in message:
        return "different_company"
    if "sem avaliações" in message or "sem média" in message or "não retornou" in message or "sem rating" in message or "nome não confere" in message or "sem perfil" in message or "sem nota" in message:
        return "no_rating"
    if isinstance(error, (TimeoutError, ConnectionError)) or (isinstance(code, int) and code >= 500):
        return "network_error"
    if any(marker in message for marker in _NETWORK_ERROR_MARKERS):
        return "network_error"
    if isinstance(error, ProfileDataUnavailable):
        return "no_rating"
    return "unexpected_error"


def _parse_iso_date(value: object) -> date | None:
    text = _iso_date(value)
    return date.fromisoformat(text) if text else None


def _next_attempt_date(reason: str | None, current: date) -> str | None:
    ttl = FAILURE_TTL_DAYS.get(str(reason or ""), 7)
    if ttl is None:
        return None
    return (current + timedelta(days=ttl)).isoformat()


def _record_failure(entry: dict, reason: str, current: date) -> None:
    entry["failure_reason"] = reason if reason in _FAILURE_REASONS else "unexpected_error"
    entry["next_attempt_date"] = _next_attempt_date(entry["failure_reason"], current)


def legal_suffix_free(name: str) -> str | None:
    """Nome sem sufixos jurídicos finais, ou ``None`` se nada mudou."""
    original = str(name or "").strip()
    cleaned = original
    while True:
        stripped = _LEGAL_SUFFIX_RE.sub("", cleaned).strip(" ,.-")
        if stripped == cleaned:
            break
        cleaned = stripped
    if len(cleaned) < 2 or company_key(cleaned) == company_key(original):
        return None
    return cleaned


# Slogan ou unidade após o nome ("Assaí Atacadista - O atacadista com...").
_SLOGAN_SEPARATOR_RE = re.compile(r"\s+[-–—|]\s+")
# Motivos em que a empresa não chegou a ser consultada; voltam à frente da fila.
_NOT_REALLY_ATTEMPTED_REASONS = frozenset({
    "browserless_disabled",
    "browserless_misconfigured",
    "browserless_budget_exhausted",
    "resolver_not_configured",
})


def alternative_company_name(name: str) -> str | None:
    """Nome sem slogan final e sem sufixo jurídico, ou ``None`` se nada mudou."""
    original = str(name or "").strip()
    base = _SLOGAN_SEPARATOR_RE.split(original, maxsplit=1)[0].strip()
    if len(base) < 3:
        base = original
    cleaned = legal_suffix_free(base) or base
    if company_key(cleaned) == company_key(original):
        return None
    return cleaned


def _queue_attempt_date(entry: dict) -> str:
    """Data usada na fila; tentativas que nem consultaram contam como nunca feitas."""
    if entry.get("resolution_reason") in _NOT_REALLY_ATTEMPTED_REASONS:
        return ""
    return str(entry.get("last_attempted_date") or "")


def invalid_company_name(name: str) -> bool:
    """Nome que é texto do portal ou título de vaga, não uma empresa."""
    text = str(name or "").strip()
    return (
        len(text) > MAX_COMPANY_NAME_LENGTH
        or company_key(text) in _RECRUITER_COMPANY_KEYS
        or bool(_INVALID_COMPANY_RE.search(text))
    )


def _fetch_rating(fetcher, profile, company_name, alternative, **kwargs):
    """Consulta pelo nome do catálogo e, sem nota, repete sem o sufixo jurídico.

    O nome reduzido serve apenas para busca; a resposta deve corresponder
    aos nomes já aprovados para a empresa original e trazer nome original
    ou ID previamente conhecido como evidência da identidade.
    Retorna ``(resultado, usou_nome_limpo)``.
    """
    first_error = None
    result = None
    try:
        result = fetcher(profile, **kwargs)
    except GlassdoorError as error:
        first_error = error
    has_rating = isinstance(result, dict) and _rating(result.get("rating")) is not None
    if has_rating or not alternative or profile.get("url"):
        if first_error is not None:
            raise first_error
        return result, False
    allowed = list(profile.get("company_names") or [company_name])
    retry_profile = {"company_names": allowed, "scraper_company": alternative,
                     "glassdoor_id": profile.get("glassdoor_id"),
                     "_include_verified_company_name": True}
    try:
        retry = fetcher(retry_profile, **kwargs)
    except GlassdoorError:
        retry = None
    if isinstance(retry, dict) and _rating(retry.get("rating")) is not None:
        returned_name = retry.get("company_name")
        expected_id = profile.get("glassdoor_id")
        returned_id = retry.get("glassdoor_id")
        name_matches = bool(returned_name and company_key(returned_name) == company_key(company_name))
        id_matches = (isinstance(expected_id, int) and not isinstance(expected_id, bool)
                      and expected_id > 0 and type(returned_id) is int and returned_id == expected_id)
        if name_matches or id_matches:
            return retry, True
    if first_error is not None:
        raise first_error
    return result, False


def _catalog_cache_metrics(
    raw: object,
    company_name: str,
    aliases: tuple[str, ...] | list[str] | None = None,
) -> dict:
    """Normalize one automatically discovered catalog company entry."""
    source = raw if isinstance(raw, dict) else {}
    status = str(source.get("status") or "").strip().casefold()
    if status not in {"matched", "unavailable"}:
        status = ""
    try:
        resolved_url = canonical_company_profile_url(source.get("resolved_url"))
    except (GlassdoorConfigurationError, TypeError, ValueError):
        resolved_url = None
    resolution_status = str(source.get("resolution_status") or "").strip().casefold()
    if resolution_status not in _CATALOG_RESOLUTION_STATUSES:
        resolution_status = ""
    resolution_source = str(source.get("resolution_source") or "").strip().casefold()
    if resolution_source not in _CATALOG_RESOLUTION_SOURCES:
        resolution_source = None
    resolution_reason = str(source.get("resolution_reason") or "").strip().casefold()
    if resolution_reason not in {
        "resolver_not_configured",
        "no_exact_profile",
        "multiple_exact_profiles",
        "resolver_error",
        "browserless_disabled",
        "browserless_misconfigured",
        "browserless_budget_exhausted",
        "browserless_search_error",
        "browserless_not_allowed",
        "invalid_company_name",
    }:
        resolution_reason = None
    failure_reason = str(source.get("failure_reason") or "").strip().casefold()
    if failure_reason not in _FAILURE_REASONS:
        failure_reason = resolution_reason if resolution_reason in _FAILURE_REASONS else None
    # Aliases legados só são seguros quando possuem a mesma chave exata.
    names: list[str] = []
    seen: set[str] = set()
    raw_names = source.get("company_names") if isinstance(source.get("company_names"), list) else []
    for candidate in [company_name, *(aliases or []), *raw_names]:
        text = str(candidate or "").strip()
        key = company_key(text)
        if text and key == company_key(company_name) and key not in seen:
            seen.add(key)
            names.append(text)
    glassdoor_id = source.get("glassdoor_id")
    return {
        "company_names": names or [company_name],
        "url": None,
        "resolved_url": resolved_url,
        "rating": _rating(source.get("rating")),
        "review_count": _review_count(source.get("review_count")),
        "checked_at": _iso_date(source.get("checked_at")),
        "last_attempted_date": _iso_date(source.get("last_attempted_date")),
        "last_seen_date": _iso_date(source.get("last_seen_date")),
        "status": status,
        "resolution_status": resolution_status,
        "resolution_reason": resolution_reason,
        "resolution_checked_at": _iso_date(source.get("resolution_checked_at")),
        "resolution_source": resolution_source,
        "failure_reason": failure_reason,
        "next_attempt_date": _iso_date(source.get("next_attempt_date")),
        "glassdoor_id": glassdoor_id if isinstance(glassdoor_id, int) and not isinstance(glassdoor_id, bool) else None,
        "source": (
            str(source.get("source") or "").strip().casefold()
            if str(source.get("source") or "").strip().casefold()
            in {"omkar", "direct", "browserless"}
            else None
        ),
    }


def _identity_name(name: str) -> str:
    """Nome de identidade: sem slogan/unidade final e sem sufixo jurídico."""
    return alternative_company_name(name) or name


def _snapshot_company_candidates(
    snapshot: dict | None,
) -> list[tuple[str, str, int, int, tuple[str, ...], tuple[str, ...]]]:
    """Agrupa somente grafias com a mesma chave normalizada exata.

    Remover sufixos ou trechos após hífen pode unir empresas diferentes.
    Retorna (chave, nome, vagas, posição, grafias, chaves_grafias).
    """
    if not isinstance(snapshot, dict):
        return []
    dictionaries = snapshot.get("dict") or {}
    raw_companies = dictionaries.get("company") if isinstance(dictionaries, dict) else []
    if not isinstance(raw_companies, list):
        return []

    jobs = snapshot.get("jobs") or {}
    raw_company_indexes = jobs.get("cmp") if isinstance(jobs, dict) else []
    job_counts: dict[str, int] = {}
    if isinstance(raw_company_indexes, list):
        for raw_index in raw_company_indexes:
            if isinstance(raw_index, bool):
                continue
            try:
                company_index = int(raw_index)
            except (TypeError, ValueError):
                continue
            if not 0 <= company_index < len(raw_companies):
                continue
            key = company_key(raw_companies[company_index])
            if key:
                job_counts[key] = job_counts.get(key, 0) + 1

    grouped: dict[str, dict] = {}
    for position, raw_name in enumerate(raw_companies):
        company_name = str(raw_name or "").strip()
        variant_key = company_key(company_name)
        if not variant_key:
            continue
        identity = company_name
        identity_key = variant_key
        if not identity_key:
            continue
        group = grouped.setdefault(
            identity_key,
            {"name": identity, "position": position, "variants": {}, "jobs": 0},
        )
        if variant_key not in group["variants"]:
            group["variants"][variant_key] = company_name
            group["jobs"] += job_counts.get(variant_key, 0)
        # Nome exibido/consultado: a grafia de identidade mais curta.
        if len(identity) < len(group["name"]):
            group["name"] = identity
        group["position"] = min(group["position"], position)

    return sorted(
        [
            (
                identity_key,
                group["name"],
                group["jobs"],
                group["position"],
                tuple(group["variants"].values()),
                tuple(group["variants"].keys()),
            )
            for identity_key, group in grouped.items()
        ],
        key=lambda item: (item[0], item[3]),
    )


def _snapshot_company_names(snapshot: dict | None) -> list[tuple[str, str]]:
    """Return stable, deduplicated company names from a public snapshot."""
    return [
        (key, company_name)
        for key, company_name, _job_count, _position, _variants, _keys
        in _snapshot_company_candidates(snapshot)
    ]


def resolve_catalog_profile(company_name: str, resolver=None) -> dict:
    """Resolve one catalog name through an injected, network-free adapter.

    The production default is deliberately disabled because this repository
    does not contain a safe Glassdoor profile-search contract.  An adapter may
    return a list of candidate dictionaries with ``company_name`` (or ``name``)
    and ``url``.  Only one candidate with an exact normalized name and an
    approved company-profile URL is accepted.
    """
    if resolver is None:
        return {
            "status": "disabled",
            "reason": "resolver_not_configured",
            "source": "disabled",
        }
    try:
        raw_candidates = resolver(company_name)
    except Exception:
        return {"status": "error", "reason": "resolver_error", "source": "injected"}
    if isinstance(raw_candidates, dict):
        raw_candidates = raw_candidates.get("candidates")
    candidates = raw_candidates if isinstance(raw_candidates, list) else []
    valid: list[dict] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        returned_name = str(
            candidate.get("company_name") or candidate.get("companyName") or candidate.get("name") or ""
        ).strip()
        if company_key(returned_name) != company_key(company_name):
            continue
        try:
            url = canonical_company_profile_url(candidate.get("url"))
        except (GlassdoorConfigurationError, TypeError, ValueError):
            continue
        valid.append({"company_name": returned_name, "url": url})
    if len(valid) == 1:
        return {
            "status": "matched",
            "company_name": valid[0]["company_name"],
            "url": valid[0]["url"],
            "source": "injected",
        }
    if len(valid) > 1:
        return {
            "status": "ambiguous",
            "reason": "multiple_exact_profiles",
            "source": "injected",
        }
    return {
        "status": "missing",
        "reason": "no_exact_profile",
        "source": "injected",
    }


def _coverage_metrics(discovered: list[dict]) -> dict:
    """Cobertura do catálogo: empresas e vagas com/sem nota, por causa."""
    with_rating, without = [], []
    for item in discovered:
        if item["key"] in _RECRUITER_COMPANY_KEYS or _rating(item["entry"].get("rating")) is None:
            without.append(item)
        else:
            with_rating.append(item)
    absence: dict[str, int] = {}
    for item in without:
        entry = item["entry"]
        reason = (
            entry.get("failure_reason")
            or entry.get("resolution_reason")
            or ("never_attempted" if not entry.get("last_attempted_date") else "unknown_legacy")
        )
        absence[str(reason)] = absence.get(str(reason), 0) + 1
    jobs_total = sum(item["job_count"] for item in discovered)
    jobs_with = sum(item["job_count"] for item in with_rating)
    return {
        "companies_total": len(discovered),
        "companies_with_rating": len(with_rating),
        "companies_without_rating": len(without),
        "companies_coverage_pct": round(100 * len(with_rating) / len(discovered), 1) if discovered else 0.0,
        "jobs_total": jobs_total,
        "jobs_with_rating": jobs_with,
        "jobs_without_rating": jobs_total - jobs_with,
        "jobs_coverage_pct": round(100 * jobs_with / jobs_total, 1) if jobs_total else 0.0,
        "absence_by_reason": dict(sorted(absence.items())),
    }


def update_catalog_cache(
    snapshot: dict,
    previous_cache: dict | None,
    *,
    now: date | datetime | None = None,
    batch_size: int = DEFAULT_CATALOG_BATCH_SIZE,
    catalog_offset: int = 0,
    fetcher=fetch_profile,
    resolver=None,
    sleeper=time.sleep,
    profile_delay: float = DEFAULT_CATALOG_PROFILE_DELAY_SECONDS,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = DEFAULT_RETRIES,
    backoff: float = DEFAULT_BACKOFF_SECONDS,
    catalog_browserless_max_calls: int = DEFAULT_CATALOG_BROWSERLESS_MAX_CALLS,
    force: bool = False,
    time_budget_seconds: float = DEFAULT_CATALOG_TIME_BUDGET_SECONDS,
    systemic_failure_limit: int = SYSTEMIC_FAILURE_STREAK_LIMIT,
    systemic_probe_attempts: int = SYSTEMIC_PROBE_MAX_ATTEMPTS,
    systemic_probe_base_delay_seconds: float = SYSTEMIC_PROBE_BASE_DELAY_SECONDS,
    systemic_probe_max_delay_seconds: float = SYSTEMIC_PROBE_MAX_DELAY_SECONDS,
    clock=time.monotonic,
) -> tuple[dict, dict]:
    """Atualiza notas do catálogo em lote resumível priorizado por vagas.

    Fila: empresas sem nota elegíveis pelo TTL da causa da ausência,
    ordenadas por vagas + envelhecimento (dias de espera, teto de 60), para
    quem falhou por rede não esperar atrás de todas as nunca-tentadas e
    empresa pequena não ficar faminta. Até 1/4 do lote reconsulta notas
    vencidas (TTL de ``RATED_REFRESH_TTL_DAYS``). Nome inválido/genérico não
    consome lote. Em 429 o lote para. Ao atingir a sequência de falhas
    sistêmicas, o lote pausa com backoff crescente e sonda a via com a
    próxima empresa da fila; só encerra se as sondagens também falharem, e
    as empresas atingidas na indisponibilidade confirmada voltam à fila na
    próxima execução (``provider_unavailable``, TTL 0), sem o TTL de 3 dias
    do erro de rede isolado. Orçamento de tempo impede estourar o workflow
    e perder a publicação.
    """
    cache = copy.deepcopy(previous_cache or {})
    raw_catalog = cache.get("catalog_profiles")
    catalog_profiles = raw_catalog if isinstance(raw_catalog, dict) else {}
    cache["catalog_profiles"] = catalog_profiles
    # Entradas ausentes também podem ser indexadas; elimine aliases legados
    # que não correspondem à chave antes de devolver o cache.
    for catalog_key, raw_entry in catalog_profiles.items():
        if not isinstance(raw_entry, dict):
            continue
        names = raw_entry.get("company_names")
        if not isinstance(names, list):
            continue
        raw_entry["company_names"] = [name for name in names if company_key(name) == catalog_key]

    canonical_profiles = {}
    for profile in (cache.get("profiles") or {}).values():
        if not isinstance(profile, dict):
            continue
        for alias in profile.get("company_names") or []:
            alias_key = company_key(alias)
            if alias_key:
                canonical_profiles[alias_key] = profile

    today = _local_date(now)
    current_date = today.isoformat()
    discovered: list[dict] = []
    coverage_items: list[dict] = []
    present_keys: set[str] = set()
    for key, company_name, job_count, source_position, variants, variant_keys in (
        _snapshot_company_candidates(snapshot)
    ):
        present_keys.update((key, *variant_keys))
        canonical = next((canonical_profiles[vk] for vk in (key, *variant_keys) if vk in canonical_profiles), None)
        if canonical is not None:
            coverage_items.append({"key": key, "entry": canonical, "job_count": job_count})
            continue
        # Migra entrada legada gravada sob uma grafia para a chave de identidade.
        raw_entry = catalog_profiles.get(key)
        for variant_key in variant_keys:
            if variant_key != key and variant_key in catalog_profiles:
                legacy = catalog_profiles.pop(variant_key)
                if not isinstance(raw_entry, dict) or (
                    _rating((raw_entry or {}).get("rating")) is None
                    and _rating((legacy or {}).get("rating")) is not None
                ):
                    raw_entry = legacy
        entry = _catalog_cache_metrics(raw_entry, company_name, aliases=variants)
        entry["last_seen_date"] = current_date
        catalog_profiles[key] = entry
        discovered.append({
            "key": key,
            "company_name": company_name,
            "job_count": job_count,
            "position": source_position,
            "variants": variants,
            "entry": entry,
        })

    # Poda: empresa fora do snapshot há mais de CACHE_PRUNE_ABSENT_DAYS sai
    # do cache; sem data de referência, carimba hoje e poda no prazo.
    discovered_keys = {item["key"] for item in discovered} | present_keys
    pruned = 0
    for key in list(catalog_profiles):
        if key in discovered_keys:
            continue
        entry = catalog_profiles[key] if isinstance(catalog_profiles[key], dict) else {}
        reference = (
            _parse_iso_date(entry.get("last_seen_date"))
            or _parse_iso_date(entry.get("checked_at"))
            or _parse_iso_date(entry.get("last_attempted_date"))
        )
        if reference is None:
            if isinstance(catalog_profiles[key], dict):
                catalog_profiles[key]["last_seen_date"] = current_date
            continue
        if (today - reference).days > CACHE_PRUNE_ABSENT_DAYS:
            del catalog_profiles[key]
            pruned += 1

    summary = {
        "discovered": len(discovered),
        "unrated": 0,
        "preserved": 0,
        "attempted": 0,
        "skipped": 0,
        "succeeded": 0,
        "failed": 0,
        "resolved": 0,
        "resolution_missing": 0,
        "resolution_ambiguous": 0,
        "resolution_disabled": 0,
        "resolution_errors": 0,
        "omkar_failed": 0,
        "browserless_succeeded": 0,
        "browserless_failed": 0,
        "suffix_retry_succeeded": 0,
        "invalid_names": 0,
        "queued": 0,
        "before_offset": 0,
        "offset": 0,
        "batch_size": 0,
        "queue_eligible": 0,
        "waiting_ttl": 0,
        "refresh_due": 0,
        "refresh_attempted": 0,
        "pruned": pruned,
        "batch_size_requested": int(batch_size),
        "time_budget_exhausted": False,
        "rate_limited_stop": False,
        "omkar_unavailable_stop": False,
        "consecutive_failures_stop": False,
        "stop_reason": "completed",
        "systemic_pauses": 0,
        "systemic_probes": 0,
        "systemic_probe_recoveries": 0,
        "systemic_pause_seconds": 0.0,
        "provider_unavailable_marked": 0,
        "consecutive_failures_final": 0,
        "consecutive_failure_reason": None,
        "duration_seconds": 0.0,
        "errors": {},
    }
    limit = min(max(1, int(batch_size)), MAX_CATALOG_BATCH_SIZE)
    summary["batch_size"] = limit
    offset = min(max(0, int(catalog_offset)), MAX_CATALOG_OFFSET)
    summary["offset"] = offset
    browserless_budget = min(
        max(0, int(catalog_browserless_max_calls)),
        MAX_CATALOG_BROWSERLESS_MAX_CALLS,
    )
    legacy_injected_fetcher = (
        resolver is None
        and fetcher is not fetch_profile
        and not browserless_enabled()
    )

    def _eligible(item: dict) -> bool:
        entry = item["entry"]
        if force:
            return True
        if entry.get("last_attempted_date") == current_date:
            return False
        next_attempt = _parse_iso_date(entry.get("next_attempt_date"))
        if next_attempt is not None:
            return next_attempt <= today
        if entry.get("failure_reason") == "invalid_company_name":
            return False
        last_attempted = _parse_iso_date(entry.get("last_attempted_date"))
        if last_attempted is None:
            return True
        # Entrada legada sem next_attempt_date: aplica o TTL da causa (ou o
        # prazo de legado desconhecido) a partir da última tentativa.
        reason = entry.get("failure_reason") or "unknown_legacy"
        ttl = FAILURE_TTL_DAYS.get(reason, 7)
        if ttl is None:
            return False
        return last_attempted + timedelta(days=ttl) <= today

    unrated: list[dict] = []
    refresh: list[dict] = []
    for item in discovered:
        entry = item["entry"]
        if invalid_company_name(item["company_name"]) and all(
            invalid_company_name(variant) for variant in item["variants"]
        ):
            entry["status"] = "unavailable" if _rating(entry.get("rating")) is None else entry["status"]
            entry["resolution_reason"] = "invalid_company_name"
            _record_failure(entry, "invalid_company_name", today)
            summary["invalid_names"] += 1
            continue
        if _rating(entry.get("rating")) is not None:
            summary["preserved"] += 1
            checked = _parse_iso_date(entry.get("checked_at"))
            due = checked is None or (today - checked).days >= RATED_REFRESH_TTL_DAYS
            if due:
                summary["refresh_due"] += 1
                if _eligible(item):
                    refresh.append(item)
                else:
                    summary["waiting_ttl"] += 1
            continue
        summary["unrated"] += 1
        if _eligible(item):
            unrated.append(item)
        else:
            summary["waiting_ttl"] += 1
            summary["skipped"] += 1

    def _wait_days(item: dict) -> int:
        entry = item["entry"]
        if entry.get("resolution_reason") in _NOT_REALLY_ATTEMPTED_REASONS:
            return 60
        last_attempted = _parse_iso_date(entry.get("last_attempted_date"))
        if last_attempted is None:
            return 60
        return max(0, min(60, (today - last_attempted).days))

    unrated.sort(
        key=lambda item: (
            -(item["job_count"] + _wait_days(item)),
            -item["job_count"],
            _queue_attempt_date(item["entry"]),
            item["company_name"].casefold(),
            item["key"],
            item["position"],
        )
    )
    refresh.sort(
        key=lambda item: (
            item["entry"].get("checked_at") or "",
            -item["job_count"],
            item["company_name"].casefold(),
            item["key"],
        )
    )
    summary["queue_eligible"] = len(unrated) + len(refresh)
    # Até 1/4 do lote para reconsulta; o restante é descoberta. Com o lote
    # padrão de 800: até 200 reconsultas e 600 descobertas por execução.
    refresh_quota = (
        (max(1, limit // CATALOG_REFRESH_QUOTA_DIVISOR)
         if limit >= CATALOG_REFRESH_QUOTA_DIVISOR else 0)
        if unrated and refresh else limit
    )
    ordered = (
        [(item, False) for item in unrated[: max(0, limit - refresh_quota)]]
        + [(item, True) for item in refresh[:refresh_quota]]
        + [(item, False) for item in unrated[max(0, limit - refresh_quota):]]
        + [(item, True) for item in refresh[refresh_quota:]]
    )

    selected = 0
    consecutive_failures = 0
    consecutive_reason: str | None = None
    streak_entries: list[dict] = []
    probing = False
    probes_used = 0
    streak_limit = max(1, int(systemic_failure_limit))
    probe_attempts = min(10, max(0, int(systemic_probe_attempts)))
    probe_base_delay = max(0.0, float(systemic_probe_base_delay_seconds))
    probe_max_delay = max(probe_base_delay, float(systemic_probe_max_delay_seconds))
    started = clock()

    def _mark_outage_entries() -> None:
        # Atingidas durante indisponibilidade confirmada não recebem o TTL
        # de 3 dias do erro isolado: voltam à fila na próxima execução.
        for streak_entry in streak_entries:
            _record_failure(streak_entry, "provider_unavailable", today)
        summary["provider_unavailable_marked"] += len(streak_entries)

    def _reset_streak(*, recovered: bool) -> None:
        nonlocal consecutive_failures, consecutive_reason, probing, probes_used
        if recovered and probing:
            summary["systemic_probe_recoveries"] += 1
            _mark_outage_entries()
        consecutive_failures = 0
        consecutive_reason = None
        probing = False
        probes_used = 0
        streak_entries.clear()

    def _systemic_gate(position: int, reason: str) -> bool:
        """Pausa e sonda a via; retorna True se o lote deve encerrar."""
        nonlocal probing, probes_used
        if consecutive_failures < streak_limit:
            return False
        remaining = len(ordered) - position - 1
        if probes_used < probe_attempts and remaining > 0 and selected < limit:
            delay = min(probe_max_delay, probe_base_delay * (2 ** probes_used))
            if (
                time_budget_seconds
                and clock() - started + delay > float(time_budget_seconds)
            ):
                summary["time_budget_exhausted"] = True
                summary["stop_reason"] = "time_budget"
            else:
                sleeper(delay)
                summary["systemic_pauses"] += 1
                summary["systemic_pause_seconds"] += delay
                probing = True
                return False
        _mark_outage_entries()
        summary["consecutive_failures_stop"] = True
        summary["omkar_unavailable_stop"] = reason == "omkar_unavailable"
        if summary["stop_reason"] == "completed":
            summary["stop_reason"] = "systemic_outage"
        summary["queued"] += remaining
        return True

    for position, (item, is_refresh) in enumerate(ordered):
        if position < offset:
            summary["before_offset"] += 1
            continue
        if selected >= limit:
            if summary["stop_reason"] == "completed":
                summary["stop_reason"] = "batch_limit"
            summary["queued"] += 1
            continue
        if (selected and profile_delay > 0 and not (
            time_budget_seconds and clock() - started > float(time_budget_seconds)
        )):
            sleeper(profile_delay)
        if selected and time_budget_seconds and clock() - started > float(time_budget_seconds):
            summary["time_budget_exhausted"] = True
            if summary["stop_reason"] == "completed":
                summary["stop_reason"] = "time_budget"
            if probing:
                _mark_outage_entries()
                summary["queued"] += len(ordered) - position
                break
            summary["queued"] += 1
            continue
        if probing:
            probes_used += 1
            summary["systemic_probes"] += 1
        selected += 1
        summary["attempted"] += 1
        if is_refresh:
            summary["refresh_attempted"] += 1
        key = item["key"]
        company_name = item["company_name"]
        entry = item["entry"]
        entry["last_attempted_date"] = current_date
        resolved_url = None
        cached_url = entry.get("resolved_url")
        if cached_url:
            try:
                resolved_url = canonical_company_profile_url(cached_url)
            except (GlassdoorConfigurationError, TypeError, ValueError):
                resolved_url = None
        if resolved_url:
            resolution = {"status": "matched", "url": resolved_url, "source": "cache"}
        elif legacy_injected_fetcher:
            resolution = {"status": "matched", "url": None, "source": "injected"}
        elif resolver is not None:
            resolution = resolve_catalog_profile(company_name, resolver)
        elif omkar_enabled() or not browserless_enabled():
            resolution = {"status": "matched", "url": None, "source": "name"}
        elif browserless_budget <= 0:
            resolution = {
                "status": "disabled",
                "reason": "browserless_budget_exhausted",
                "source": "disabled",
            }
        else:
            try:
                _browserless_endpoint()
                _browserless_token()
            except GlassdoorConfigurationError:
                resolution = {
                    "status": "disabled",
                    "reason": "browserless_misconfigured",
                    "source": "disabled",
                }
            else:
                browserless_budget = max(0, browserless_budget - 1)
                resolution = resolve_catalog_profile_via_browserless(
                    company_name,
                    timeout=timeout,
                )
        resolution_status = str(resolution.get("status") or "error").strip().casefold()
        entry["resolution_checked_at"] = current_date
        entry["resolution_status"] = resolution_status
        entry["resolution_reason"] = resolution.get("reason")
        entry["resolution_source"] = resolution.get("source")
        if resolution_status != "matched":
            if _rating(entry.get("rating")) is None:
                entry["status"] = "unavailable"
            reason = str(resolution.get("reason") or "resolver_error")
            _record_failure(entry, reason if reason in _FAILURE_REASONS else "resolver_error", today)
            if resolution_status == "missing":
                summary["resolution_missing"] += 1
            elif resolution_status == "ambiguous":
                summary["resolution_ambiguous"] += 1
            elif resolution_status == "disabled":
                summary["resolution_disabled"] += 1
            else:
                summary["resolution_errors"] += 1
            summary["errors"][key] = _safe_error(resolution.get("reason") or resolution_status)
            if reason in _SYSTEMIC_FAILURE_REASONS:
                consecutive_failures += 1
                consecutive_reason = reason
                streak_entries.append(entry)
                if _systemic_gate(position, reason):
                    break
            else:
                if probing:
                    if _systemic_gate(position, consecutive_reason):
                        break
                else:
                    _reset_streak(recovered=False)
            continue
        resolved_url = resolution.get("url")
        if resolved_url:
            try:
                resolved_url = canonical_company_profile_url(resolved_url)
            except (GlassdoorConfigurationError, TypeError, ValueError) as error:
                if _rating(entry.get("rating")) is None:
                    entry["status"] = "unavailable"
                _record_failure(entry, "resolver_error", today)
                summary["resolution_errors"] += 1
                summary["errors"][key] = _safe_error(error)
                if probing:
                    if _systemic_gate(position, consecutive_reason):
                        break
                else:
                    _reset_streak(recovered=False)
                continue
            entry["resolved_url"] = resolved_url
        summary["resolved"] += 1
        profile = {
            "company_names": list(entry["company_names"]),
            "scraper_company": company_name,
            "glassdoor_id": entry.get("glassdoor_id"),
        }
        if resolved_url:
            profile["url"] = resolved_url
            fallback_enabled = browserless_budget > 0 and browserless_enabled()
            if fallback_enabled:
                try:
                    _browserless_endpoint()
                    _browserless_token()
                except GlassdoorConfigurationError:
                    fallback_enabled = False
            profile["browserless_fallback"] = fallback_enabled
        # Segunda tentativa com a grafia mais longa (razão social/unidade),
        # ainda exigindo correspondência exata com um alias permitido.
        alternative = max(item["variants"], key=len, default=None)
        if alternative and company_key(alternative) == company_key(company_name):
            alternative = alternative_company_name(company_name)
        attempt_source = ""
        failure_counted = False
        try:
            result, via_clean_name = _fetch_rating(
                fetcher,
                profile,
                company_name,
                alternative,
                timeout=timeout,
                retries=retries,
                backoff=backoff,
                sleeper=sleeper,
            )
            if via_clean_name:
                summary["suffix_retry_succeeded"] += 1
            if not isinstance(result, dict):
                raise ProfileDataUnavailable("coletor não retornou métricas")
            attempt_source = str(result.get("source") or "").strip().casefold()
            rating = _rating(result.get("rating"))
            count = _review_count(result.get("review_count"))
            if rating is None:
                if attempt_source == "browserless":
                    summary["browserless_failed"] += 1
                    browserless_budget = max(0, browserless_budget - 1)
                else:
                    summary["omkar_failed"] += 1
                failure_counted = True
                raise ProfileDataUnavailable("coletor não retornou média geral válida")
            entry["rating"] = rating
            if count is not None:
                entry["review_count"] = count
            if isinstance(result.get("glassdoor_id"), int):
                entry["glassdoor_id"] = result["glassdoor_id"]
            if attempt_source in {"omkar", "direct", "browserless"}:
                entry["source"] = attempt_source
            entry["checked_at"] = current_date
            entry["status"] = "matched"
            entry["failure_reason"] = None
            entry["next_attempt_date"] = None
            _reset_streak(recovered=True)
            if attempt_source == "browserless":
                summary["browserless_succeeded"] += 1
                browserless_budget = max(0, browserless_budget - 1)
            summary["succeeded"] += 1
        except Exception as error:  # one optional company never blocks the catalog
            if _rating(entry.get("rating")) is None:
                entry["status"] = "unavailable"
            reason = classify_failure(error)
            _record_failure(entry, reason, today)
            summary["failed"] += 1
            if not failure_counted:
                if getattr(error, "fallback_attempted", False):
                    summary["browserless_failed"] += 1
                    browserless_budget = max(0, browserless_budget - 1)
                elif attempt_source != "browserless":
                    summary["omkar_failed"] += 1
            summary["errors"][key] = _safe_error(error)
            if reason == "rate_limited":
                # Respeita o rate-limit: para o lote, resto fica na fila.
                if probing:
                    _mark_outage_entries()
                summary["rate_limited_stop"] = True
                summary["stop_reason"] = "rate_limited"
                summary["queued"] += len(ordered) - position - 1
                break
            if reason in _SYSTEMIC_FAILURE_REASONS:
                consecutive_failures += 1
                consecutive_reason = reason
                streak_entries.append(entry)
                if _systemic_gate(position, reason):
                    break
            else:
                if probing:
                    if _systemic_gate(position, consecutive_reason):
                        break
                else:
                    _reset_streak(recovered=False)
    summary["duration_seconds"] = round(max(0.0, clock() - started), 3)
    summary["consecutive_failures_final"] = consecutive_failures
    summary["consecutive_failure_reason"] = consecutive_reason
    coverage = _coverage_metrics(discovered + coverage_items)
    coverage["queue_eligible"] = summary["queue_eligible"]
    coverage["waiting_ttl"] = summary["waiting_ttl"]
    coverage["refresh_due"] = summary["refresh_due"]
    coverage["attempted"] = summary["attempted"]
    coverage["succeeded"] = summary["succeeded"]
    coverage["failed"] = summary["failed"]
    coverage["queued"] = summary["queued"]
    coverage["pruned"] = pruned
    # Diagnóstico do lote publicado junto da cobertura: sem isso, um corte
    # do lote (ex.: 446 de 800 pedidos) só se explica investigando o código.
    for diagnostic_key in (
        "batch_size_requested",
        "batch_size",
        "stop_reason",
        "time_budget_exhausted",
        "rate_limited_stop",
        "omkar_unavailable_stop",
        "consecutive_failures_stop",
        "systemic_pauses",
        "systemic_probes",
        "systemic_probe_recoveries",
        "systemic_pause_seconds",
        "provider_unavailable_marked",
        "consecutive_failures_final",
        "consecutive_failure_reason",
        "duration_seconds",
    ):
        coverage[diagnostic_key] = summary[diagnostic_key]
    coverage["generated_at"] = _utc_iso(now)
    summary["coverage"] = coverage
    cache["coverage"] = coverage
    cache["generated_at"] = _utc_iso(now)
    return cache, summary

