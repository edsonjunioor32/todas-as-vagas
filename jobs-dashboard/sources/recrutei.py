# -*- coding: utf-8 -*-
"""Configured public Recrutei career pages, collected through the JSON API.

The old enumeration scraped ``empregos.recrutei.com.br/vagas`` (down since
2026-12-28, HTTP 502 on dynamic routes) and the legacy tenant pages on
``jobs.recrutei.com.br`` (server-rendered shell with an empty listing).  The
career-page frontend itself lists vacancies through the public JSON API::

    POST https://api.recrutei.com.br/api/v2/vacancies/per-departments/{label}
    GET  https://api.recrutei.com.br/api/v2/vacancies/facets/{label}

``{label}`` is the tenant slug (``digisystem``, ``bm-vagas`` ...) and may
carry a page label (``singularis-rh/contratacaoacelerada``).  One unfiltered
POST returns every vacancy of the tenant grouped by department
(``data.total`` plus ``data.vacancies[].items[]``); there is no pagination.
Each item carries the same numeric ``id`` used by the historical vacancy
URLs, ``title``, ``regime``, ``remote`` (0 presencial, 1 remoto,
2 presencial ou remoto, 3 híbrido), ``location`` (``[cidade, UF, país]``,
``["Brasil"]`` or a plain string such as ``"Não informado"``),
``company_name``, ``salary``/``show_remuneration``, ``pcd``,
``department``, ``slug`` and ``public_link``.  The listing API has no
description and no publication date, so those fields stay empty instead of
being scraped from the dead catalogue host.

Very large tenants (BM Vagas had ~1.5k vacancies on 2026-12-28) can return
a truncated body through some edges.  When the unfiltered response fails
or its item count disagrees with ``data.total``, the tenant is re-read in
slices (department, then work model, then city, using the facets payload)
and deduplicated by id; a tenant that still cannot be read completely is
recorded in ``LAST_TENANT_FAILURES`` and skipped, never published partial.
Any tenant failure marks the source incomplete while carrying healthy
rows to the pipeline so that previous listings remain eligible.
"""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

from ._common import is_brazil_location, job
from ._http import get_json, post_json

PAGES = {
    "full-sales-system": "Full Sales System",
    "singularis-rh": "Singularis RH",
    "singularis-rh/contratacaoacelerada": "Singularis RH",
    "rehva-tech": "Rehva Tech",
    "ataway-do-brasil": "Ataway do Brasil",
    "bm-vagas": "BM Vagas",
    "thera-consulting": "Thera Consulting",
    "fourhands-brasil": "Fourhands Brasil",
    "emiteai-solucoes-em-tecnologia": "Emiteai Soluções em Tecnologia",
    "grupo-regazzo": "Grupo Regazzo",
    "meirelespessoaseeducacao": "Meireles Pessoas e Educação",
    "luzcon-digital-ltda": "Luzcon Digital",
    "alpha-estagio": "Alpha Estágio",
    "3am-it-services-2": "3AM IT Services",
}
HOST = "https://jobs.recrutei.com.br"
API = "https://api.recrutei.com.br/api/v2"
# Work-model codes confirmed against the facets totals on 2026-12-28
# (Digisystem: 0=92 presencial, 3=57 híbrido, 1=12 remoto,
# 2=5 presencial ou remoto).
WORK_MODELS = {0: "on-site", 1: "remote", 2: "hybrid", 3: "hybrid"}
MODEL_FILTERS = ("remote", "hybrid", "presential-remote")
MAX_SLICE_REQUESTS = 200
MAX_SLICE_SECONDS = 120
BRAZIL_COUNTRIES = {"brasil", "brazil", "br"}
FOREIGN_COUNTRIES = {
    "portugal", "espanha", "spain", "argentina", "chile", "colômbia",
    "colombia", "méxico", "mexico", "estados unidos", "united states",
    "usa", "alemanha", "germany", "frança", "france", "reino unido",
    "united kingdom", "canadá", "canada", "peru", "uruguai", "uruguay",
    "paraguai", "paraguay", "bolívia", "bolivia", "equador", "ecuador",
    "venezuela", "itália", "italy", "holanda", "netherlands", "irlanda",
    "ireland", "índia", "india", "china", "japão", "japan", "austrália",
    "australia",
}
SALARY_VALUE = re.compile(r"(?<![\d.])(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d)")
HISTORICAL_URL = re.compile(
    r"(?:empregos\.recrutei\.com\.br/vaga/(?P<old>[^/?#]+)/(?P<old_id>\d+)"
    r"|jobs\.recrutei\.com\.br/(?P<tenant>.+?)/vacancy/(?P<new_id>\d+)(?:[-/?#]|$))",
    re.I,
)

# Diagnostics for the most recent fetch, following the other multi-tenant
# collectors: failures and location classification are recorded and printed,
# never silently swallowed.
LAST_TENANT_FAILURES = []
LAST_TENANT_STATS = {}
LAST_LOCATION_STATS = {}


def _clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _payload_items(payload, label):
    """Validate one per-departments payload and return (total, items)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("vacancies"), list):
        raise RuntimeError(f"Recrutei API returned unexpected payload for {label}")
    items = []
    for group in data["vacancies"]:
        if not isinstance(group, dict) or not isinstance(group.get("items"), list):
            raise RuntimeError(
                f"Recrutei API returned unexpected vacancy group for {label}"
            )
        items.extend(item for item in group["items"] if isinstance(item, dict))
    total = data.get("total")
    if not isinstance(total, int) or total < 0:
        raise RuntimeError(f"Recrutei API returned no total for {label}")
    return total, items


def _post_items(label, body, retries=4):
    payload = post_json(
        f"{API}/vacancies/per-departments/{label}",
        body,
        timeout=40,
        retries=retries,
        backoff=1.0,
    )
    return _payload_items(payload, label)


def _usable_item(item):
    vacancy_id = str(item.get("id"))
    return vacancy_id.isascii() and vacancy_id.isdigit() and bool(_clean(item.get("title")))


def _sliced_items(label, expected_total=None):
    """Re-read a large tenant in filter slices until it is complete."""
    facets_payload = get_json(
        f"{API}/vacancies/facets/{label}", timeout=40, retries=4, backoff=1.0
    )
    facets = facets_payload.get("data") if isinstance(facets_payload, dict) else None
    if not isinstance(facets, dict) or not isinstance(facets.get("total"), int):
        raise RuntimeError(f"Recrutei API returned unexpected facets for {label}")
    total = facets["total"]
    if total < 0 or (expected_total is not None and total != expected_total):
        raise RuntimeError(f"Recrutei inconsistent facets for {label}: {total} vs {expected_total}")
    seen = {}
    requests = 0
    slice_failures = []
    lock = threading.Lock()
    deadline = time.monotonic() + MAX_SLICE_SECONDS

    def collect(body):
        nonlocal requests
        with lock:
            requests += 1
        try:
            _slice_total, items = _post_items(label, body, retries=3)
        except Exception as error:  # noqa: BLE001 - other slices may cover it
            # One truncated slice does not doom the tenant: department,
            # model and city slices overlap, so later slices can still
            # reach completeness.  The failure is recorded, not hidden.
            with lock:
                slice_failures.append(f"{body}: {str(error)[:120]}")
            print(
                f"::warning::[recrutei] fatia {body} do tenant {label} "
                f"falhou: {str(error)[:160]}"
            )
            return
        with lock:
            for item in items:
                if _usable_item(item):
                    seen[str(item["id"])] = item

    slices = [
        {"department": entry["value"]}
        for entry in facets.get("departments") or []
        if isinstance(entry, dict) and entry.get("value")
    ]
    slices.extend({"model": model} for model in MODEL_FILTERS)
    # Small regimes only: a regime slice with most of the tenant (CLT on
    # BM Vagas) truncates exactly like the unfiltered response.
    slices.extend(
        {"regime": entry["value"]}
        for entry in facets.get("regimes") or []
        if isinstance(entry, dict)
        and entry.get("value")
        and isinstance(entry.get("total"), int)
        and entry["total"] <= 400
    )
    cities = [
        entry
        for entry in facets.get("cities") or []
        if isinstance(entry, dict) and entry.get("value")
    ]
    cities.sort(key=lambda entry: entry.get("total") or 0, reverse=True)
    slices.extend({"location": entry["value"]} for entry in cities)
    # Slices run in small parallel batches: sequentially re-reading a
    # tenant with hundreds of cities through a truncating edge would take
    # minutes, while the batches still stop as soon as it is complete.
    index = 0
    while index < len(slices) and len(seen) < total and time.monotonic() < deadline:
        batch = slices[index:index + 6]
        index += len(batch)
        if requests + len(batch) > MAX_SLICE_REQUESTS:
            batch = batch[:MAX_SLICE_REQUESTS - requests]
        if not batch:
            break
        with ThreadPoolExecutor(max_workers=min(3, len(batch))) as executor:
            list(executor.map(collect, batch))
    if len(seen) != total:
        raise RuntimeError(
            f"Recrutei tenant {label} incomplete after slicing: "
            f"{len(seen)}/{total} vacancies in {requests} requests "
            f"({len(slice_failures)} slice failures)"
        )
    return list(seen.values()), requests


def fetch_tenant_items(label):
    """Return every vacancy item of one tenant, or raise.

    The unfiltered response is authoritative when its item count matches
    ``data.total``; otherwise the tenant is re-read in slices.  A partial
    tenant is never returned.
    """
    total = None
    try:
        total, items = _post_items(label, {})
        ids = {str(item["id"]) for item in items if _usable_item(item)}
        if len(items) != total or len(ids) != total:
            raise RuntimeError(
                f"Recrutei tenant {label} truncated: {len(ids)}/{total} unique vacancies"
            )
        LAST_TENANT_STATS[label] = {"mode": "single", "total": total}
        return items
    except Exception as single_error:  # noqa: BLE001 - slicing is the fallback
        try:
            items, requests = _sliced_items(label, total)
        except Exception as slice_error:  # noqa: BLE001 - tenant isolation boundary
            raise RuntimeError(
                f"Recrutei tenant {label} failed: {single_error}; "
                f"sliced retry failed: {slice_error}"
            ) from slice_error
        LAST_TENANT_STATS[label] = {
            "mode": "sliced",
            "total": len(items),
            "requests": requests,
        }
        print(
            f"::warning::[recrutei] tenant {label} lido em fatias "
            f"({requests} requisições, {len(items)} vagas) após falha da "
            f"resposta única: {str(single_error)[:160]}"
        )
        return items


def _location(item):
    """Return (city, state, classification) for one API item.

    Classification follows the repository pattern: an explicit foreign
    country discards the vacancy, an explicit Brazilian location keeps it,
    and an unknown location is kept and counted, never silently dropped.
    """
    raw = item.get("location")
    if isinstance(raw, list):
        parts = [_clean(part) for part in raw if _clean(part)]
        parts = [part for part in parts if part.casefold() != "undefined"]
        if len(parts) >= 3:
            city, state, country = parts[0], parts[-2], parts[-1]
            if country.casefold() in BRAZIL_COUNTRIES:
                return city, state, "brazil"
            return city, state, "foreign"
        if len(parts) == 2:
            first, second = parts
            if second.casefold() in BRAZIL_COUNTRIES:
                if re.fullmatch(r"[A-Za-z]{2}", first):
                    return "Brasil", first.upper(), "brazil"
                return first, "", "brazil"
            if re.fullmatch(r"[A-Za-z]{2}", second):
                classification = (
                    "brazil" if is_brazil_location(first) else "unknown"
                )
                return first, second.upper(), classification
            return first, "", "foreign"
        if len(parts) == 1:
            only = parts[0]
            if only.casefold() in BRAZIL_COUNTRIES:
                return "Brasil", "", "brazil"
            classification = "brazil" if is_brazil_location(only) else "unknown"
            return only, "", classification
        return "Brasil", "", "unknown"
    text = _clean(raw)
    if not text or text.casefold() in {"não informado", "nao informado", "remoto"}:
        return "Brasil", "", "unknown"
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if len(parts) >= 2:
        city, last = parts[0], parts[-1]
        if last.casefold() in BRAZIL_COUNTRIES:
            state = parts[-2] if len(parts) >= 3 else ""
            return city, state.upper() if len(state) == 2 else state, "brazil"
        if re.fullmatch(r"[A-Za-z]{2}", last):
            classification = "brazil" if is_brazil_location(city) else "unknown"
            return city, last.upper(), classification
        if last.casefold() in FOREIGN_COUNTRIES:
            return city, "", "foreign"
    classification = "brazil" if is_brazil_location(text) else "unknown"
    return parts[0] if parts else "Brasil", "", classification


def _salary(item):
    if not item.get("show_remuneration"):
        return None, None, None
    values = [
        float(value.replace(".", "").replace(",", "."))
        for value in SALARY_VALUE.findall(str(item.get("salary") or ""))
    ]
    if not values:
        return None, None, None
    return min(values), max(values), "BRL"


def _contract_types(item):
    regime = _clean(item.get("regime"))
    if not regime or regime.casefold() in {"não informado", "nao informado"}:
        return []
    return [
        part.strip()
        for part in re.split(r"\s+ou\s+", regime, flags=re.I)
        if part.strip()
    ]


def _vacancy_url(label, item):
    vacancy_id = str(item.get("id"))
    link = _clean(item.get("public_link"))
    parsed = urlparse(link)
    if (
        parsed.scheme == "https"
        and parsed.netloc == "jobs.recrutei.com.br"
        and re.fullmatch(
            rf"/{re.escape(label)}/vacancy/{re.escape(vacancy_id)}(?:-[^/]+)?/?",
            parsed.path,
        )
    ):
        return link
    slug = _clean(item.get("slug")).strip("/")
    suffix = f"-{slug}" if slug else ""
    return f"{HOST}/{label}/vacancy/{vacancy_id}{suffix}"


def normalize_item(source, label, company, item, stats, native_id=None,
                   categories=None, levels=None):
    """Normalize one API item, or return None for foreign/invalid rows."""
    vacancy_id = item.get("id")
    title = _clean(item.get("title"))
    if vacancy_id is None or not title:
        stats["invalid"] += 1
        return None
    city, state, classification = _location(item)
    if classification == "foreign":
        stats["discarded_foreign_location"] += 1
        return None
    if classification == "unknown":
        stats["unrecognized_location"] += 1
    salary_min, salary_max, salary_currency = _salary(item)
    department = _clean(item.get("department"))
    if categories is None:
        categories = [department] if department and department != "Outro" else []
    return job(
        source,
        native_id if native_id is not None else f"{label}:{vacancy_id}",
        title,
        company or _clean(item.get("company_name")),
        _vacancy_url(label, item),
        work_model=WORK_MODELS.get(item.get("remote"), ""),
        city=city,
        state=state,
        country="BR",
        market="BR",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        contract_types=_contract_types(item),
        categories=categories,
        levels=levels or [],
        pcd=bool(item.get("pcd")),
    )


def _empty_stats():
    return {
        "invalid": 0,
        "discarded_foreign_location": 0,
        "unrecognized_location": 0,
    }


def _tenant_rows(label, company):
    stats = _empty_stats()
    rows = {}
    for item in fetch_tenant_items(label):
        row = normalize_item("recrutei", label, company, item, stats)
        if row:
            rows[row["native_id"]] = row
    return list(rows.values()), stats


class RecruteiPartialError(RuntimeError):
    def __init__(self, failures, rows):
        super().__init__(f"Recrutei incomplete: {len(failures)} tenant failures")
        self.rows = rows


def fetch():
    global LAST_TENANT_FAILURES, LAST_LOCATION_STATS
    LAST_TENANT_STATS.clear()
    rows_by_label = {}
    failures = []
    stats_by_label = {}
    with ThreadPoolExecutor(max_workers=min(4, len(PAGES))) as executor:
        futures = {
            executor.submit(_tenant_rows, label, company): label
            for label, company in PAGES.items()
        }
        for future in as_completed(futures):
            label = futures[future]
            try:
                rows, stats = future.result()
            except Exception as error:  # noqa: BLE001 - tenant isolation boundary
                failures.append({"tenant": label, "error": str(error)[:300]})
                print(f"::warning::[recrutei] tenant {label} FAILED {str(error)[:180]}")
                continue
            rows_by_label[label] = rows
            stats_by_label[label] = stats
    LAST_TENANT_FAILURES = failures
    LAST_LOCATION_STATS = stats_by_label
    rows = [
        row
        for label in PAGES
        for row in rows_by_label.get(label, [])
    ]
    print(
        f"[recrutei] tenants: {len(rows_by_label)} ok, {len(failures)} falharam, "
        f"{len(rows)} vagas BR mantidas"
    )
    if not rows:
        raise RuntimeError(
            "Recrutei API returned no vacancies from any configured tenant "
            f"({len(failures)} tenant failures)"
        )
    if failures:
        raise RecruteiPartialError(failures, rows)
    return rows


def repair_historical_rows(records):
    """Resolve stored Recrutei rows that only have Brasil as location.

    The tenant and vacancy id are recovered from the stored URL (both the
    dead ``empregos`` catalogue format and the current ``jobs`` format) and
    the location/work model come from the tenant listing API.  A tenant
    that fails is skipped; its rows keep the stored values.
    """
    wanted = {}
    for record in records or []:
        if not isinstance(record, dict):
            continue
        match = HISTORICAL_URL.search(str(record.get("url") or ""))
        if not match or not record.get("job_uid"):
            continue
        tenant = match.group("old") or match.group("tenant")
        vacancy_id = match.group("old_id") or match.group("new_id")
        wanted.setdefault(tenant, {})[str(vacancy_id)] = record["job_uid"]
    updates = {}
    for tenant, by_id in wanted.items():
        try:
            items = fetch_tenant_items(tenant)
        except Exception as error:  # noqa: BLE001 - repair isolation boundary
            print(
                f"::warning::[recrutei] reparo histórico do tenant {tenant} "
                f"falhou: {str(error)[:180]}"
            )
            continue
        for item in items:
            job_uid = by_id.get(str(item.get("id")))
            if not job_uid:
                continue
            city, state, classification = _location(item)
            if classification == "foreign" or city.casefold() in {
                "brasil",
                "brazil",
            }:
                continue
            updates[job_uid] = {
                "city": city,
                "state": state,
                "work_model": WORK_MODELS.get(item.get("remote"), "") or "on-site",
                "published_date": "",
            }
    return updates
