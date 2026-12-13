# -*- coding: utf-8 -*-
"""Named company career sites hosted on Oracle Recruiting Cloud.

Oracle Candidate Experience exposes the active requisitions of a public career
site through the ``recruitingCEJobRequisitions`` resource. Each company remains
a named source in the dashboard so visitors can filter it directly.

Companies live in the external seed
``jobs-dashboard/data/oracle_boards_seed.json`` (10 originals + the named
sites validated in the 2026-12-12 enumeration); ``SITES`` groups boards by
source name and ``TARGETS``/``FETCHERS`` are generated from it, so a new
company is one seed entry instead of edits in five files. Global boards
carry ``brazil_only`` and publish only ``country == BR`` rows, like
AutoZone always did. ``FALLBACK_SITES`` keeps the original 10 if the seed
goes missing. Display labels in docs/notify still fall back to the source
slug when a label is not listed there.
"""
import calendar
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from ._common import iso_date, job, strip_html, work_model_label
from ._http import get_json

PAGE_SIZE = 200
EXPAND = (
    "requisitionList.workLocation,"
    "requisitionList.otherWorkLocations,"
    "requisitionList.secondaryLocations"
)

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "oracle_boards_seed.json"
CATALOG_MAX_WORKERS = max(1, min(16, int(os.environ.get("ORACLE_CATALOG_WORKERS", "5"))))

# Fallback used only if the external seed is missing or invalid.
FALLBACK_SITES = {
    "picpay": {
        "host": "https://epdm.fa.la1.oraclecloud.com",
        "site_number": "CX_3001",
        "site_slug": "PicPay",
        "locale": "pt-BR",
        "company": "PicPay",
    },
    "bancooriginal": {
        "host": "https://epdm.fa.la1.oraclecloud.com",
        "site_number": "CX_4001",
        "site_slug": "BancoOriginal",
        "locale": "pt-BR",
        "company": "Banco Original",
        "allow_empty": True,
    },
    "braskem": {
        "host": "https://epiw.fa.la1.oraclecloud.com",
        "site_number": "CX_1",
        "site_slug": "CX_1",
        "locale": "pt-BR",
        "company": "Braskem",
    },
    "gmfinancial": {
        "host": "https://fa-exvu-saasfaprod1.fa.ocs.oraclecloud.com",
        "site_number": "CX_1003",
        "site_slug": "CX_1003",
        "locale": "pt-BR",
        "company": "GM Financial",
    },
    "dell": {
        "host": "https://iawmqy.fa.ocs.oraclecloud.com",
        "site_number": "CX_1001",
        "site_slug": "careers",
        "locale": "pt-BR",
        "company": "Dell Technologies",
    },
    "arcelormittal": {
        "host": "https://emfg.fa.em4.oraclecloud.com",
        "site_number": "CX_4001",
        "site_slug": "CX_4001",
        "locale": "pt-BR",
        "company": "ArcelorMittal",
    },
    "grupomateus": {
        "host": "https://fa-exvn-saasfaprod1.fa.ocs.oraclecloud.com",
        "site_number": "CX_1",
        "site_slug": "CX_1",
        "locale": "pt-BR",
        "company": "Grupo Mateus",
    },
    "autozone": {
        "host": "https://egud.fa.us2.oraclecloud.com",
        "site_number": "CX_1",
        "site_slug": "CX_1",
        "locale": "en",
        "company": "AutoZone",
        "brazil_only": True,
    },
    "nov": {
        "host": "https://egay.fa.us6.oraclecloud.com",
        "site_number": "CX_4001",
        "site_slug": "CX_4001",
        "locale": "en",
        "company": "NOV",
    },
    "arcorbrasil": {
        "host": "https://emqm.fa.us6.oraclecloud.com",
        "site_number": "CX_1001",
        "site_slug": "NossasVagas",
        "locale": "pt-BR",
        "company": "Arcor Brasil",
        "allow_empty": True,
    },
}

def _site_entry(config):
    return {
        "host": config["host"],
        "site_number": config["site_number"],
        "site_slug": config["site_slug"],
        "locale": config["locale"],
    }


def _load_sites():
    """Load boards from the external seed, grouped by source name.

    Extra seed fields (jobs_at_discovery, validated_on) are audit
    metadata; ``pending_identification`` entries are never collected.
    Boards sharing a ``source`` become one source whose sites are
    collected together and deduplicated by requisition Id.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        sites = {}
        seen_boards = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            source = str(entry.get("source") or board).strip()
            host = str(entry.get("host") or "").strip()
            if host and not host.startswith("http"):
                host = f"https://{host}"
            site_number = str(entry.get("site_number") or "").strip()
            site_slug = str(entry.get("site_slug") or site_number).strip()
            locale = str(entry.get("locale") or "pt-BR").strip()
            company = str(entry.get("company") or "").strip()
            if not board or board in seen_boards:
                continue
            if not source or not host or not site_number or not company:
                continue
            seen_boards.add(board)
            config = sites.setdefault(source, {
                "company": company, "sites": [],
                "brazil_only": False, "allow_empty": False,
            })
            config["sites"].append({
                "host": host, "site_number": site_number,
                "site_slug": site_slug, "locale": locale,
            })
            if entry.get("brazil_only"):
                config["brazil_only"] = True
            if entry.get("allow_empty"):
                config["allow_empty"] = True
        if not sites:
            raise ValueError("empty seed")
        for config in sites.values():
            if len(config["sites"]) == 1:
                config.update(config["sites"][0])
        return sites
    except (OSError, ValueError, TypeError, AttributeError):
        sites = {}
        for name, config in FALLBACK_SITES.items():
            flat = dict(config)
            flat["sites"] = [_site_entry(config)]
            flat.setdefault("brazil_only", False)
            flat.setdefault("allow_empty", False)
            sites[name] = flat
        return sites


SITES = _load_sites()

# Per-site failures/stats from the most recent fetch_all_sites().
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


PCD_PATTERN = re.compile(
    r"\bpcd\b|pessoa(?:s)?\s+com\s+defici|vaga\s+(?:afirmativa|exclusiva).{0,40}defici",
    re.I,
)

LOCATION_REPLACEMENTS = {
    "Sao Paulo": "São Paulo",
    "Vitoria": "Vitória",
    "Brasilia": "Brasília",
    "Goiania": "Goiânia",
}

LOCAL_TIMEZONE = ZoneInfo("America/Fortaleza")


def _publication_cutoff():
    """Return the configured calendar-month cutoff in Fortaleza time."""
    try:
        months = max(0, int(os.environ.get("JOBS_MAX_AGE_MONTHS", "2")))
    except ValueError:
        months = 2
    today = datetime.now(LOCAL_TIMEZONE).date()
    year, month = today.year, today.month - months
    while month <= 0:
        year -= 1
        month += 12
    day = min(today.day, calendar.monthrange(year, month)[1])
    return today.replace(year=year, month=month, day=day).isoformat()


def _title_case(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if text and text == text.upper():
        text = text.title()
    for plain, accented in LOCATION_REPLACEMENTS.items():
        if text.casefold() == plain.casefold():
            return accented
    return text


def _clean_location(value):
    """Convert ``SAO PAULO, SP, Brasil`` to ``São Paulo, SP``."""
    parts = [part.strip() for part in str(value or "").split(",") if part.strip()]
    if parts and parts[-1].casefold() in {"br", "brasil", "brazil"}:
        parts.pop()
    if not parts:
        return ""
    city = _title_case(parts[0])
    state = parts[1].upper() if len(parts) > 1 and len(parts[1]) <= 3 else ""
    return f"{city}, {state}" if state else city


def _child_items(value):
    """Accept both legacy child arrays and REST Framework v4 wrappers."""
    if isinstance(value, dict):
        return value.get("items") or []
    return value if isinstance(value, list) else []


def _location_values(item):
    values = []
    primary = _clean_location(item.get("PrimaryLocation"))
    if primary:
        values.append(primary)
    for field in ("secondaryLocations", "otherWorkLocations"):
        for entry in _child_items(item.get(field)):
            if not isinstance(entry, dict):
                continue
            raw = (
                entry.get("LocationName")
                or entry.get("PrimaryLocation")
                or entry.get("Name")
                or ""
            )
            cleaned = _clean_location(raw)
            if cleaned:
                values.append(cleaned)
    return list(dict.fromkeys(values))


def _api_url(config, offset):
    finder = (
        "findReqs;"
        f"siteNumber={config['site_number']},"
        f"limit={PAGE_SIZE},offset={offset},sortBy=POSTING_DATES_DESC"
    )
    query = urlencode({"finder": finder, "expand": EXPAND, "onlyData": "true"})
    return (
        f"{config['host']}/hcmRestApi/resources/latest/"
        f"recruitingCEJobRequisitions?{query}"
    )


def _normalize(source, config, item):
    title = str(item.get("Title") or "").strip()
    locations = _location_values(item)
    raw_workplace = " ".join(
        str(value or "")
        for value in (title, item.get("WorkplaceType"), item.get("PrimaryLocation"))
    )
    description = strip_html(
        " ".join(
            str(value or "")
            for value in (
                item.get("ShortDescriptionStr"),
                item.get("ExternalResponsibilitiesStr"),
                item.get("ExternalQualificationsStr"),
            )
        )
    )
    categories = [
        str(item.get(field) or "").strip()
        for field in ("JobFunction", "JobFamily", "Department", "Organization")
        if str(item.get(field) or "").strip()
    ]
    contracts = [
        str(item.get(field) or "").strip()
        for field in ("ContractType", "JobType", "JobSchedule")
        if str(item.get(field) or "").strip()
    ]
    native_id = item.get("Id")
    url = (
        f"{config['host']}/hcmUI/CandidateExperience/{config['locale']}/"
        f"sites/{config['site_slug']}/job/{native_id}"
    )
    country = str(item.get("PrimaryLocationCountry") or "").upper()

    return job(
        source,
        native_id,
        title=title,
        company=config["company"],
        url=url,
        work_model=work_model_label(raw=raw_workplace),
        city=" · ".join(locations),
        country=country,
        market="BR" if country == "BR" else "",
        published_date=iso_date(item.get("PostedDate")),
        expires_date=iso_date(item.get("PostingEndDate")),
        description=description,
        categories=list(dict.fromkeys(categories)),
        contract_types=list(dict.fromkeys(contracts)),
        pcd=bool(PCD_PATTERN.search(f"{title} {description[:700]}")),
    )


def _fetch_page(config, offset):
    payload = get_json(
        _api_url(config, offset),
        headers={"REST-Framework-Version": "4"},
        timeout=45,
        retries=3,
    )
    roots = payload.get("items") or []
    if not roots:
        return [], 0
    root = roots[0]
    return _child_items(root.get("requisitionList")), int(root.get("TotalJobsCount") or 0)


def _keep_recent(page, cutoff, collected):
    dated = [iso_date(item.get("PostedDate")) for item in page]
    collected.extend(
        item for item, published in zip(page, dated)
        if not published or published >= cutoff
    )
    # Oracle returns POSTING_DATES_DESC. As soon as a complete page crosses
    # the cutoff, every following page is older and can be skipped.
    return bool(dated) and all(dated) and any(published < cutoff for published in dated)


def _fetch_site_items(site_config, cutoff, workers):
    """Collect recent requisition items from one Oracle site."""
    collected = []
    first_page, total = _fetch_page(site_config, 0)
    if not first_page:
        return collected
    if _keep_recent(first_page, cutoff, collected) or len(first_page) < PAGE_SIZE:
        total = len(first_page)

    next_offset = PAGE_SIZE
    stop = next_offset >= total
    with ThreadPoolExecutor(max_workers=workers) as executor:
        while not stop and next_offset < total:
            offsets = list(
                range(next_offset, min(total, next_offset + PAGE_SIZE * workers), PAGE_SIZE)
            )
            pages = list(
                executor.map(lambda offset: _fetch_page(site_config, offset)[0], offsets)
            )
            for page in pages:
                if not page or _keep_recent(page, cutoff, collected) or len(page) < PAGE_SIZE:
                    stop = True
                    break
            next_offset += PAGE_SIZE * len(offsets)
    return collected


def _fetch(source):
    config = SITES[source]
    cutoff = _publication_cutoff()
    try:
        workers = min(6, max(1, int(os.environ.get("ORACLE_WORKERS", "4"))))
    except ValueError:
        workers = 4

    # A source may group several sites (e.g. a second Braskem site);
    # requisitions are deduplicated by Id across them.
    unique = {}
    for site_config in config.get("sites") or [_site_entry(config)]:
        merged = {**site_config, "company": config["company"]}
        for item in _fetch_site_items(site_config, cutoff, workers):
            key = str(item.get("Id") or "")
            if key and key not in unique:
                unique[key] = (merged, item)
    normalized = [
        _normalize(source, merged, item) for merged, item in unique.values()
    ]
    if config.get("brazil_only"):
        # Global Oracle boards (AutoZone, Sherwin-Williams, IHG, ...) are
        # shared worldwide. The dashboard is focused on Brazil, so never
        # publish jobs whose country Oracle does not confirm as BR.
        normalized = [row for row in normalized if row.get("country") == "BR"]
    return normalized


def fetch_all_sites(sites=None):
    """Collect every source in parallel; isolate and record failures.

    The pipeline already collects one source per company in parallel;
    this aggregator collects the whole seed at once (bounded workers)
    without one dead site dropping the others. Sources validated with
    only a handful of Brazilian vacancies are ``allow_empty`` and count
    as empty, not failed, when they return nothing.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    names = list((sites or SITES).keys())
    rows, failures, empty = [], [], 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(_fetch, name): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                found = future.result()
            except Exception as error:  # noqa: BLE001 - isolate per site
                failures.append({"board": name, "error": str(error)[:300]})
                print(f"[oracle:{name}] FAILED {str(error)[:180]}")
                continue
            if not found:
                empty += 1
            rows.extend(found)
    failures.sort(key=lambda item: item["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": len(names),
        "boards_failed": len(failures),
        "boards_empty": empty,
        "boards_ok": len(names) - len(failures) - empty,
    }
    print(
        f"[oracle] sites: {LAST_CATALOG_STATS['boards_ok']} ok, "
        f"{len(failures)} failed, {empty} empty (of {len(names)} sources)"
    )
    return rows


def _fetcher(name):
    def fetch():
        return _fetch(name)

    fetch.__name__ = fetch.__qualname__ = f"fetch_{name}"
    fetch.__doc__ = f"Collect {SITES[name]['company']} vacancies from Oracle."
    return fetch


FETCHERS = {name: _fetcher(name) for name in SITES}
TARGETS = tuple(FETCHERS.items())
# Backward-compatible fetch_<slug> attributes, generated from the seed
# instead of one hand-written function per company.
for _name, _fetch_fn in FETCHERS.items():
    globals()[f"fetch_{_name}"] = _fetch_fn
del _name, _fetch_fn
