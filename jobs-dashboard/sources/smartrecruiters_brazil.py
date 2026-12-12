# -*- coding: utf-8 -*-
"""Global SmartRecruiters discovery and Brazil catalogue collector.

No persistent per-position cursor is kept: every cycle rescans each
company catalogue from offset 0, so pages collected on different days are
never combined into one result.
"""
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
# A detectable inconsistency (total changed, repeated ID, short page
# before the announced total) triggers a bounded full rescan of that
# company; it never resumes from a saved offset.
CATALOG_SCAN_MAX_ATTEMPTS = 2
MAX_PAGES_PER_COMPANY = 50
# Declared limitation, also carried in the per-cycle health report: an
# offset scan cannot guarantee a coherent snapshot.  The list may change
# between requests, including swaps that keep the same total; comparing
# totals and repeated IDs detects some changes, but a swap with the same
# total and no repeated ID is undetectable.  Completeness below therefore
# means "no inconsistency was detected", never absolute certainty.
SNAPSHOT_LIMITATION = (
    "varredura por offset não garante conjunto coerente: a lista pode "
    "mudar entre requisições, inclusive com o mesmo total; comparar "
    "totais e IDs repetidos detecta parte das trocas, mas troca com "
    "mesmo total e sem ID repetido é indetectável"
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


class SmartRecruitersPartialError(RuntimeError):
    """Partial result: valid rows plus per-company health.

    Raised instead of returning success whenever any company scan is
    partial/incomplete or discovery was truncated, so the pipeline marks
    the source failed and preserves previous rows (see storage retention)
    instead of publishing the partial set as a complete catalogue.
    """

    def __init__(self, message, rows=None, health=None):
        super().__init__(message)
        self.rows = list(rows or [])
        self.smartrecruiters_health = health or {}


class SmartRecruitersRows(list):
    """Complete rows plus health; seed candidates ride along in health.

    ``fetch`` never writes state.  The pipeline persists the seed
    candidates only after the rows themselves are stored, so dry-run and
    validation runs write nothing.
    """

    def __init__(self, rows, health):
        super().__init__(rows)
        self.smartrecruiters_health = health


def _record_truncation(kind, detail):
    entry = {"kind": kind, "detail": detail}
    LAST_TRUNCATIONS.append(entry)
    print(f"::warning::[smartrecruiters_brazil] truncamento {kind}: {detail}")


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


def _entry_native_id(data):
    if not isinstance(data, dict):
        return ""
    return str(data.get("id") or data.get("refNumber") or "").strip()


def _entry_is_invalid(data):
    """True for a Brazil entry that cannot be read; foreign is filtered.

    An entry with an explicit non-Brazil location is a legitimate filter
    result, not a read failure.  A missing location, or a Brazil entry
    without id/title, means a vacancy failed to be read: the company
    result is partial and its previous rows must be preserved.
    """
    if not isinstance(data, dict):
        return True
    location = data.get("location")
    if not location:
        return True
    if not _is_brazil_location(location):
        return False
    title = str(data.get("name") or data.get("title") or "").strip()
    return not _entry_native_id(data) or not title


def _scan_company_once(company, budget):
    """One full offset scan of a company catalogue, from offset 0.

    Status is ``complete`` (no inconsistency detected; see
    SNAPSHOT_LIMITATION), ``partial`` (finished, but invalid entries were
    skipped), ``incomplete`` (budget/page cap/fetch failure stopped the
    scan) or ``inconsistent`` (detectable change mid-scan; caller may
    rescan from scratch, bounded by CATALOG_SCAN_MAX_ATTEMPTS).
    """
    rows = []
    seen_ids = set()
    invalid = 0
    reasons = []
    offset = 0
    first_total = None
    finished = False
    status = "incomplete"
    for _page in range(MAX_PAGES_PER_COMPANY):
        if budget[0] >= MAX_CATALOG_REQUESTS:
            reasons.append("budget_exhausted")
            break
        query = urlencode({
            "country": "br",
            "limit": SMARTRECRUITERS_PAGE_SIZE,
            "offset": offset,
        })
        endpoint = SMARTRECRUITERS_API.format(company=company)
        budget[0] += 1
        try:
            payload = get_json(f"{endpoint}?{query}", timeout=45, retries=3)
        except Exception as error:  # noqa: BLE001 - isolated per company
            reasons.append(f"fetch_failed: {error}")
            break
        entries = payload.get("content") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            reasons.append("invalid_payload")
            status = "inconsistent"
            break
        total = payload.get("totalFound")
        if total is not None:
            try:
                total = int(total)
            except (TypeError, ValueError):
                reasons.append("invalid_total")
                status = "inconsistent"
                break
            if total < 0:
                reasons.append("invalid_total")
                status = "inconsistent"
                break
            if first_total is None:
                first_total = total
            elif total != first_total:
                # Frontier moved mid-scan (grew or shrank): do not chase
                # it and do not combine pages from two different lists.
                reasons.append(f"total_changed: {first_total} -> {total}")
                status = "inconsistent"
                break
        duplicate = False
        for data in entries:
            native_id = _entry_native_id(data)
            if native_id and native_id in seen_ids:
                reasons.append(f"duplicate_id: {native_id}")
                duplicate = True
                break
            if native_id:
                seen_ids.add(native_id)
            row = _row(company, data)
            if row:
                rows.append(row)
            elif _entry_is_invalid(data):
                invalid += 1
        if duplicate:
            status = "inconsistent"
            break
        offset += len(entries)
        if first_total is not None:
            if offset > first_total:
                reasons.append(
                    f"offset_beyond_total: {offset} > {first_total}"
                )
                status = "inconsistent"
                break
            if offset == first_total:
                finished = True
                break
            if len(entries) < SMARTRECRUITERS_PAGE_SIZE:
                reasons.append(
                    f"short_page_before_total: {offset} < {first_total}"
                )
                status = "inconsistent"
                break
        elif len(entries) < SMARTRECRUITERS_PAGE_SIZE:
            finished = True
            break
    else:
        reasons.append("page_cap_exceeded")
    if finished:
        status = "partial" if invalid else "complete"
        if invalid:
            reasons.append(f"invalid_entries: {invalid}")
    return {
        "company": company,
        "rows": rows,
        "status": status,
        "reasons": reasons,
        "invalid": invalid,
        "total": first_total,
        "entries_seen": offset,
    }


def _company_scan(company, budget=None):
    """Full scan with bounded rescans on detectable inconsistency.

    Each attempt restarts at offset 0; pages from different attempts are
    never combined.  Only the last attempt's valid rows are kept, and a
    scan that stays inconsistent is reported ``incomplete``.
    """
    budget = budget if budget is not None else [0]
    scan = None
    for attempt in range(1, CATALOG_SCAN_MAX_ATTEMPTS + 1):
        scan = _scan_company_once(company, budget)
        scan["attempts"] = attempt
        if scan["status"] != "inconsistent":
            return scan
        if budget[0] >= MAX_CATALOG_REQUESTS:
            scan["status"] = "incomplete"
            scan["reasons"].append("budget_exhausted")
            return scan
        if attempt < CATALOG_SCAN_MAX_ATTEMPTS:
            print(
                f"[smartrecruiters_brazil] {company}: inconsistência "
                f"detectável ({'; '.join(scan['reasons'])}); "
                "revarredura completa desde o offset 0"
            )
    scan["status"] = "incomplete"
    return scan


def _company_rows(company, budget=None):
    """Valid rows of one company scan (status via ``_company_scan``)."""
    scan = _company_scan(company, budget)
    if "budget_exhausted" in scan["reasons"]:
        _record_truncation(
            "catalog_budget_mid_company",
            f"{company}: {len(scan['rows'])} vagas mantidas, "
            "varredura incompleta; anteriores preservadas",
        )
    return scan["rows"]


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
        if not isinstance(entries, list):
            failures += 1
            _record_truncation("discovery_keyword_failed", f"{keyword!r}: invalid payload")
            continue
        invalid = 0
        for entry in entries:
            if not isinstance(entry, dict):
                invalid += 1
                continue
            location = entry.get("location")
            if not isinstance(location, dict) or not _country_code(location):
                invalid += 1
                continue
            if not _is_brazil_location(location):
                continue
            company = entry.get("company") or {}
            identifier = company.get("identifier") if isinstance(company, dict) else None
            if not isinstance(identifier, str) or not identifier.strip():
                invalid += 1
                continue
            identifier = identifier.strip()
            if identifier and identifier.casefold() not in seen:
                seen.add(identifier.casefold())
                companies.append(identifier)
        if invalid:
            _record_truncation(
                "discovery_keyword_failed", f"{keyword!r}: {invalid} invalid items"
            )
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
    companies confirmed by a complete scan with Brazil rows are added.
    Called by the pipeline only after the rows are persisted, never by
    ``fetch`` itself, so no state is written before the vacancies and a
    dry-run writes nothing.  The publication workflow commits this file
    back to main with the other indexes.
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


def persist_seed_candidates(health, path=None):
    """Persist seed candidates from a health report, post row-storage."""
    candidates = [
        (str(identifier), int(count))
        for identifier, count in (health or {}).get("seed_candidates") or []
        if str(identifier).strip()
    ]
    if not candidates:
        return 0
    return _persist_seed(candidates, path=path)


def rotate_companies(companies, now=None):
    """Spread the request budget across companies without storing offsets."""
    companies = sorted(companies, key=str.casefold)
    if not companies:
        return []
    now = now or datetime.now(timezone.utc)
    start = now.date().toordinal() % len(companies)
    return companies[start:] + companies[:start]


def fetch():
    """Collect seed union multi-keyword discovery, each Brazil catalogue.

    Every company is rescanned in full from offset 0; there is no
    persistent cursor and pages from different cycles are never combined.
    ``fetch`` writes no state: seed candidates travel in the health
    report for the pipeline to persist after storing the rows, so
    dry-run/validation write nothing.  Any partial/incomplete company or
    truncated discovery raises SmartRecruitersPartialError carrying the
    valid rows, so a partial set is never published as success and the
    previous rows of the affected companies are preserved by policy.
    """
    LAST_TRUNCATIONS.clear()
    budget = [0]
    discovery_complete = True
    try:
        discovered = discover_search_companies()
    except Exception as error:  # noqa: BLE001 - seed still collected
        discovery_complete = False
        _record_truncation("discovery_failed", str(error))
        discovered = []
    if any(
        entry["kind"] == "discovery_keyword_failed"
        for entry in LAST_TRUNCATIONS
    ):
        discovery_complete = False
    if not discovered:
        # Last-resort fallback: the old rendered single-keyword discovery.
        # It sees a narrower window, so discovery is incomplete by
        # definition even when it returns companies.
        discovery_complete = False
        try:
            discovered = _discover_rendered_companies()
        except Exception as error:  # noqa: BLE001 - seed still collected
            _record_truncation("discovery_fallback_failed", str(error))
            discovered = []
    companies = merge_companies(load_seed_companies(), discovered)
    if not companies:
        raise SmartRecruitersPartialError(
            "SmartRecruiters não expôs empresas brasileiras "
            "(seed vazia e descoberta sem resultados)",
            rows=[],
            health={
                "companies": {},
                "complete": False,
                "seed_candidates": [],
                "incomplete_companies": [],
                "snapshot_limitation": SNAPSHOT_LIMITATION,
            },
        )
    # Rotate daily in UTC, including when collections run at fixed hours.
    # Every selected company still starts at offset zero on every scan.
    companies = rotate_companies(companies)
    not_started = []
    if len(companies) > MAX_COMPANIES:
        _record_truncation(
            "max_companies",
            f"{len(companies)} empresas; limitando a {MAX_COMPANIES}",
        )
        not_started = [
            (company, "not_started_company_cap")
            for company in companies[MAX_COMPANIES:]
        ]
        companies = companies[:MAX_COMPANIES]

    rows = []
    seen_jobs = set()
    health_companies = {}
    seed_candidates = []
    complete_companies = 0
    for index, company in enumerate(companies):
        if budget[0] >= MAX_CATALOG_REQUESTS:
            # Never silently drop the rest: they are incomplete and
            # their previous rows are preserved.
            _record_truncation(
                "catalog_budget",
                "limite seguro de catálogo atingido; "
                f"{len(companies) - index} empresas não iniciadas "
                "marcadas incompletas",
            )
            not_started.extend(
                (pending, "not_started_budget")
                for pending in companies[index:]
            )
            break
        scan = _company_scan(company, budget)
        health_companies[company] = {
            "status": scan["status"],
            "rows": len(scan["rows"]),
            "invalid": scan["invalid"],
            "reasons": scan["reasons"],
            "attempts": scan["attempts"],
        }
        if scan["status"] == "complete":
            complete_companies += 1
            if scan["rows"]:
                seed_candidates.append([company, len(scan["rows"])])
        else:
            _record_truncation(
                f"company_{scan['status']}",
                f"{company}: {'; '.join(scan['reasons'])}; "
                f"{len(scan['rows'])} vagas válidas mantidas e "
                "anteriores preservadas",
            )
        for row in scan["rows"]:
            key = f"{row['company']}:{row['native_id']}"
            if key not in seen_jobs:
                seen_jobs.add(key)
                rows.append(row)
    for company, reason in not_started:
        health_companies[company] = {
            "status": "incomplete",
            "rows": 0,
            "invalid": 0,
            "reasons": [reason],
            "attempts": 0,
        }
    incomplete_companies = sorted(
        company
        for company, info in health_companies.items()
        if info["status"] != "complete"
    )
    health = {
        "companies": health_companies,
        "complete": discovery_complete and not incomplete_companies,
        "seed_candidates": seed_candidates,
        "incomplete_companies": incomplete_companies,
        "snapshot_limitation": SNAPSHOT_LIMITATION,
    }
    print(
        f"[smartrecruiters_brazil] {len(rows)} vagas; "
        f"{complete_companies}/{len(health_companies)} empresas completas; "
        f"{len(incomplete_companies)} parciais/incompletas; "
        f"descoberta {'completa' if discovery_complete else 'incompleta'}; "
        f"{len(LAST_TRUNCATIONS)} truncamentos registrados"
    )
    if not rows:
        raise SmartRecruitersPartialError(
            "SmartRecruiters não retornou vagas brasileiras "
            f"(empresas completas: {complete_companies}; "
            f"parciais/incompletas: {len(incomplete_companies)})",
            rows=[],
            health=health,
        )
    if not health["complete"]:
        raise SmartRecruitersPartialError(
            "SmartRecruiters parcial/incompleto: "
            f"{complete_companies}/{len(health_companies)} empresas "
            f"completas; descoberta "
            f"{'completa' if discovery_complete else 'incompleta'}; "
            "vagas válidas mantidas e anteriores preservadas",
            rows=rows,
            health=health,
        )
    return SmartRecruitersRows(rows, health)
