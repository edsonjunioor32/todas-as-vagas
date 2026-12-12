# -*- coding: utf-8 -*-
"""Global SmartRecruiters discovery and Brazil catalogue collector."""
import html
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse

from ._common import iso_date, job, strip_html, work_model_label
from ._http import get_json
from ._rendered import rendered_links


DISCOVERY_URL = "https://jobs.smartrecruiters.com/?keyword=brazil"
SEARCH_URL = "https://jobs.smartrecruiters.com/sr-jobs/search"
SMARTRECRUITERS_API = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
SMARTRECRUITERS_PAGE_SIZE = 100
SEED_PATH = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "smartrecruiters_br_companies.json"
)
# The search endpoint returns at most 100 postings (the most recent ones)
# and ignores offset/page, so a single keyword only ever sees a ~3-day
# window.  Several keywords (country, cities and PT role terms) union to a
# much wider company set; the persisted seed below keeps companies that
# fall out of every keyword window between cycles.
DISCOVERY_KEYWORDS = (
    "brazil", "brasil", "sao paulo", "rio de janeiro", "curitiba",
    "belo horizonte", "porto alegre", "salvador", "fortaleza", "brasilia",
    "recife", "manaus", "goiania", "campinas", "analista", "engenheiro",
    "vaga", "desenvolvedor", "gerente", "assistente", "tecnico",
)
# Companies with their own named collector must not be collected twice.
EXCLUDED_COMPANIES = {"boschgroup"}
# Truncations are recorded here and printed as warnings, never silent.
LAST_TRUNCATIONS = []
MAX_COMPANIES = min(
    500,
    max(1, int(os.environ.get("SMARTRECRUITERS_MAX_COMPANIES", "500"))),
)
MAX_CATALOG_REQUESTS = min(
    1000,
    max(1, int(os.environ.get("SMARTRECRUITERS_MAX_REQUESTS", "500"))),
)

_ANCHOR_RE = re.compile(
    r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>",
    re.I,
)
_JOB_PATH_RE = re.compile(r"^/([^/?#]+)/([0-9][^/?#]*)/?$", re.I)
_RENDERED_JOB_RE = r"https?://jobs\.smartrecruiters\.com/[^/?#]+/[0-9][^/?#]*"


def _company_identifier(href):
    """Return a SmartRecruiters company slug only for a public job URL."""
    absolute = urljoin(DISCOVERY_URL, html.unescape(str(href or "")).strip())
    parsed = urlparse(absolute)
    if parsed.netloc.casefold() not in {
        "jobs.smartrecruiters.com",
        "www.jobs.smartrecruiters.com",
    }:
        return ""
    match = _JOB_PATH_RE.match(parsed.path)
    return match.group(1) if match else ""


def discover_companies(markup):
    """Extract stable company identifiers from public job links."""
    companies = []
    seen = set()
    for href in _ANCHOR_RE.findall(markup or ""):
        identifier = _company_identifier(href)
        if identifier and identifier.casefold() not in seen:
            seen.add(identifier.casefold())
            companies.append(identifier)
    return companies


def _discover_rendered_companies():
    rows = rendered_links(DISCOVERY_URL, _RENDERED_JOB_RE, timeout=60)
    markup_links = "".join(f'<a href="{html.escape(href)}"></a>' for href, _ in rows)
    return discover_companies(markup_links)


def _location_parts(location):
    if isinstance(location, dict):
        values = []
        for key in (
            "country",
            "countryCode",
            "country_code",
            "fullLocation",
            "address",
            "city",
            "region",
        ):
            value = location.get(key)
            if isinstance(value, dict):
                values.extend(str(item) for item in value.values() if item)
            elif value:
                values.append(str(value))
        return location, " ".join(values)
    if isinstance(location, list):
        text = " ".join(str(value) for value in location if value)
        return {}, text
    return {}, str(location or "")


def _country_code(location):
    location, text = _location_parts(location)
    value = (
        location.get("country")
        or location.get("countryCode")
        or location.get("country_code")
        or ""
    )
    if isinstance(value, dict):
        value = value.get("code") or value.get("name") or value.get("label") or ""
    normalized = str(value).strip().casefold()
    if normalized in {"br", "brasil", "brazil"}:
        return "BR"
    if len(normalized) == 2:
        return normalized.upper()
    if re.search(r"\b(?:brasil|brazil)\b", text, re.I):
        return "BR"
    return str(value).strip().upper()


def _is_brazil_location(location):
    return _country_code(location) == "BR"


def _slugify(title):
    normalized = unicodedata.normalize("NFKD", str(title or ""))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.casefold()).strip("-")


def _text_value(value):
    if isinstance(value, dict):
        return " ".join(_text_value(item) for item in value.values() if item)
    if isinstance(value, list):
        return " ".join(_text_value(item) for item in value if item)
    return str(value or "")


def _company_name(data, identifier):
    value = data.get("company") or data.get("companyName") or identifier
    if isinstance(value, dict):
        value = value.get("name") or value.get("label") or identifier
    return str(value).strip() or identifier


class CatalogBudgetExceeded(RuntimeError):
    """Request budget exhausted; rows already collected are kept."""


def _record_truncation(kind, detail):
    entry = {"kind": kind, "detail": detail}
    LAST_TRUNCATIONS.append(entry)
    print(f"::warning::[smartrecruiters_brazil] truncamento {kind}: {detail}")


def _catalog_entries(company, budget):
    offset = 0
    while True:
        if budget[0] >= MAX_CATALOG_REQUESTS:
            raise CatalogBudgetExceeded(
                f"limite seguro de {MAX_CATALOG_REQUESTS} requisições atingido"
            )
        query = urlencode({
            "country": "br",
            "limit": SMARTRECRUITERS_PAGE_SIZE,
            "offset": offset,
        })
        endpoint = SMARTRECRUITERS_API.format(company=company)
        budget[0] += 1
        payload = get_json(f"{endpoint}?{query}", timeout=45, retries=3)
        entries = payload.get("content") if isinstance(payload, dict) else None
        if not isinstance(entries, list) or not entries:
            break
        yield from entries

        total = payload.get("totalFound") if isinstance(payload, dict) else None
        try:
            total = int(total) if total is not None else None
        except (TypeError, ValueError):
            total = None
        offset += len(entries)
        if (
            len(entries) < SMARTRECRUITERS_PAGE_SIZE
            or total is None
            or offset >= total
        ):
            break


def _row(company, data):
    if not isinstance(data, dict):
        return None
    location, location_text = _location_parts(data.get("location") or {})
    if not _is_brazil_location(location):
        return None

    native_id = str(data.get("id") or data.get("refNumber") or "").strip()
    title = str(data.get("name") or data.get("title") or "").strip()
    if not native_id or not title:
        return None
    canonical = (
        f"https://jobs.smartrecruiters.com/{company}/"
        f"{native_id}-{_slugify(title)}"
    )
    employment = data.get("typeOfEmployment") or {}
    experience = data.get("experienceLevel") or {}
    categories = []
    for key in ("industry", "department", "function"):
        value = data.get(key) or {}
        label = value.get("label") if isinstance(value, dict) else value
        if label:
            categories.append(str(label).strip())
    city = str(location.get("city") or "").strip()
    if not city:
        city = str(location.get("address") or "").strip() or "Brasil"
    return job(
        "smartrecruiters_brazil",
        native_id,
        title=title,
        company=_company_name(data, company),
        url=canonical,
        work_model=work_model_label(
            remote_flag=bool(location.get("remote")),
            raw=location_text,
        ),
        city=city,
        state=str(location.get("region") or "").strip(),
        country="BR",
        market="BR",
        published_date=iso_date(
            data.get("releasedDate")
            or data.get("released_date")
            or data.get("createdOn")
        ),
        description=strip_html(
            _text_value(data.get("jobAd") or data.get("description") or "")
        ),
        levels=(
            [str(experience.get("label")).strip()]
            if isinstance(experience, dict) and experience.get("label")
            else []
        ),
        categories=categories or [f"Carreiras {_company_name(data, company)}"],
        contract_types=(
            [str(employment.get("label")).strip()]
            if isinstance(employment, dict) and employment.get("label")
            else []
        ),
    )


def _company_rows(company, budget=None):
    budget = budget if budget is not None else [0]
    rows = []
    seen = set()
    try:
        for data in _catalog_entries(company, budget):
            row = _row(company, data)
            if not row or row["native_id"] in seen:
                continue
            seen.add(row["native_id"])
            rows.append(row)
    except CatalogBudgetExceeded:
        # Never discard a whole company (including pages already
        # collected) because the request budget ran out mid-catalogue.
        _record_truncation(
            "catalog_budget_mid_company",
            f"{company}: {len(rows)} vagas mantidas, restante no próximo ciclo",
        )
    return rows


def discover_search_companies(keywords=DISCOVERY_KEYWORDS):
    """Companies with Brazil postings, unioned over search keywords.

    Direct JSON from the endpoint behind the public search UI; no browser.
    A keyword that fails is recorded and skipped, never silent.
    """
    companies = []
    seen = set()
    failures = 0
    for keyword in keywords:
        query = urlencode({"keyword": keyword, "limit": SMARTRECRUITERS_PAGE_SIZE})
        try:
            payload = get_json(f"{SEARCH_URL}?{query}", timeout=45, retries=3)
        except Exception as error:  # noqa: BLE001 - recorded per keyword
            failures += 1
            _record_truncation(
                "discovery_keyword_failed", f"{keyword!r}: {error}"
            )
            continue
        entries = payload.get("content") if isinstance(payload, dict) else None
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            if not _is_brazil_location(entry.get("location") or {}):
                continue
            company = entry.get("company") or {}
            identifier = str(
                company.get("identifier") if isinstance(company, dict) else ""
            ).strip()
            if identifier and identifier.casefold() not in seen:
                seen.add(identifier.casefold())
                companies.append(identifier)
    if keywords and failures == len(keywords):
        raise RuntimeError(
            "SmartRecruiters: todas as keywords de descoberta falharam"
        )
    return companies


def load_seed_companies(path=None):
    """Persisted accumulative seed identifiers; empty when unreadable."""
    try:
        payload = json.loads(Path(path or SEED_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    companies = []
    seen = set()
    for entry in payload.get("companies") or []:
        identifier = str(
            entry.get("identifier") if isinstance(entry, dict) else entry or ""
        ).strip()
        if identifier and identifier.casefold() not in seen:
            seen.add(identifier.casefold())
            companies.append(identifier)
    return companies


def merge_companies(seed_companies, discovered_companies):
    """Seed union discovery, deduplicated, minus named-collector companies."""
    merged = []
    seen = set()
    for identifier in list(seed_companies) + list(discovered_companies):
        key = str(identifier).strip().casefold()
        if not key or key in seen or key in EXCLUDED_COMPANIES:
            continue
        seen.add(key)
        merged.append(str(identifier).strip())
    return merged


def _persist_seed(companies_with_rows, path=None):
    """Accumulate confirmed companies into the persisted seed.

    Companies already in the seed stay even when this cycle found no rows
    for them (absence from a keyword window is not evidence); only
    companies confirmed with Brazil rows are added.  The publication
    workflow commits this file back to main with the other indexes.
    """
    target = Path(path or SEED_PATH)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            payload = {}
    except (OSError, ValueError):
        payload = {}
    known = {}
    for entry in payload.get("companies") or []:
        if isinstance(entry, dict) and str(entry.get("identifier") or "").strip():
            known[str(entry["identifier"]).casefold()] = entry
    added = 0
    for identifier, row_count in companies_with_rows:
        if identifier.casefold() in EXCLUDED_COMPANIES:
            continue
        if identifier.casefold() not in known:
            known[identifier.casefold()] = {
                "identifier": identifier,
                "company": identifier,
                "brazil_jobs": row_count,
            }
            added += 1
    if not added:
        return 0
    companies = sorted(known.values(), key=lambda item: item["identifier"].casefold())
    payload.update({
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "company_count": len(companies),
        "companies": companies,
    })
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(target)
    except OSError as error:
        _record_truncation("seed_persist_failed", str(error))
        return 0
    print(
        f"[smartrecruiters_brazil] seed acumulativa: +{added} empresas "
        f"({len(companies)} no total)"
    )
    return added


def fetch(write_seed=True):
    """Collect seed union multi-keyword discovery, each Brazil catalogue."""
    LAST_TRUNCATIONS.clear()
    budget = [0]
    try:
        discovered = discover_search_companies()
    except Exception as error:
        print(f"[smartrecruiters_brazil] descoberta multi-keyword falhou: {error}")
        discovered = []
    if not discovered:
        # Last-resort fallback: the old rendered single-keyword discovery.
        try:
            discovered = _discover_rendered_companies()
        except Exception as error:
            print(
                "[smartrecruiters_brazil] fallback renderizado falhou: "
                f"{error}"
            )
            discovered = []
    companies = merge_companies(load_seed_companies(), discovered)
    if not companies:
        raise RuntimeError(
            "SmartRecruiters não expôs empresas brasileiras "
            "(seed vazia e descoberta sem resultados)"
        )
    if len(companies) > MAX_COMPANIES:
        _record_truncation(
            "max_companies",
            f"{len(companies)} empresas; limitando a {MAX_COMPANIES}",
        )
        companies = companies[:MAX_COMPANIES]

    rows = []
    successful = 0
    failed = 0
    seen_jobs = set()
    companies_with_rows = []
    for company in companies:
        try:
            company_rows = _company_rows(company, budget)
        except Exception as error:  # noqa: BLE001 - isolated per company
            failed += 1
            print(
                f"[smartrecruiters_brazil] empresa {company} falhou isoladamente: "
                f"{error}"
            )
            continue
        successful += 1
        if company_rows:
            companies_with_rows.append((company, len(company_rows)))
        for row in company_rows:
            key = f"{row['company']}:{row['native_id']}"
            if key not in seen_jobs:
                seen_jobs.add(key)
                rows.append(row)
        if budget[0] >= MAX_CATALOG_REQUESTS:
            _record_truncation(
                "catalog_budget",
                "limite seguro de catálogo atingido; "
                "demais empresas ficaram para o próximo ciclo",
            )
            break

    if not rows:
        raise RuntimeError(
            "SmartRecruiters não retornou vagas brasileiras "
            f"(empresas bem-sucedidas: {successful}; falhas: {failed})"
        )
    if write_seed:
        _persist_seed(companies_with_rows)
    print(
        f"[smartrecruiters_brazil] {len(rows)} vagas de {successful} empresas; "
        f"{failed} empresas falharam isoladamente; "
        f"{len(LAST_TRUNCATIONS)} truncamentos registrados"
    )
    return rows
