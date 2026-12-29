# -*- coding: utf-8 -*-
"""Public vacancy feeds hosted by Recrut.AI."""
import html
import json
import os
import re
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import _detail_cache as detail_cache
from ._common import clean_board_company, iso_date, job, strip_html
from ._errors import SourceFormatError
from ._html import PublicPageParser, job_posting
from ._http import get_text
from ._rendered import rendered_paginated_links

# Boards expõem a vaga como /job/CODE ou (com prefixo de marca opcional,
# ex.: /agisales/apply/CODE) /apply/CODE. Os dois padrões carregam o mesmo
# CODE de 6 caracteres: _canonical_url normaliza ambos para /job/CODE, então
# native_id é estável e a mesma vaga nos dois padrões não duplica.
JOB_RE = re.compile(r"/(?:job|apply)/([A-Z0-9]{6})(?:/|$)", re.I)
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
DEFAULT_MAX_PAGES = 100
DEFAULT_DETAIL_WORKERS = 8
DEFAULT_BOARD_WORKERS = 3
# Board catalogs are fetched in parallel with a bounded pool when collecting
# every tenant at once: with 65 tenants, fetching them one by one would hold
# up every board behind a single slow one. The pipeline registry keeps one
# source per tenant, so per-source isolation/preservation there is unchanged.
CATALOG_MAX_WORKERS = max(1, min(16, int(
    os.environ.get("RECRUT_AI_CATALOG_WORKERS") or DEFAULT_BOARD_WORKERS
)))
SEED_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "recrutai_boards_seed.json"
)

# Fallback used only if the external seed is missing or invalid: the 15
# tenants known before the 2026-12-11 enumeration.
FALLBACK_TENANTS = (
    {"source": "petlove", "company": "Petlove",
     "urls": ("https://petlove.jobs.recrut.ai/",)},
    {"source": "economart", "company": "Economart",
     "urls": ("https://economart.jobs.recrut.ai/",)},
    {"source": "savegnago", "company": "Grupo Savegnago",
     "urls": (
         "https://carreiragruposavegnago.jobs.recrut.ai/",
         "https://carreiragruposavegnago.jobs.recrut.ai/paulistaoatacadista/",
     )},
    {"source": "grupoluck", "company": "Grupo Luck",
     "urls": ("https://grupoluck.jobs.recrut.ai/",)},
    {"source": "grupokoch", "company": "Grupo Koch",
     "urls": ("https://grupokoch.jobs.recrut.ai/",)},
    {"source": "atakarejo", "company": "Atakarejo",
     "urls": ("https://atakarejo.jobs.recrut.ai/",)},
    {"source": "bravante", "company": "Grupo Bravante",
     "urls": ("https://bravante.jobs.recrut.ai/",)},
    {"source": "supermercadosvianense", "company": "Supermercados Vianense",
     "urls": ("https://supermercadosvianense.jobs.recrut.ai/",)},
    {"source": "recibom", "company": "Recibom",
     "urls": ("https://recibom.jobs.recrut.ai/",)},
    {"source": "vagasdiaadia", "company": "Atacadão Dia a Dia",
     "urls": ("https://vagasdiaadia.jobs.recrut.ai/",)},
    {"source": "grupovanguarda", "company": "Grupo Vanguarda",
     "urls": ("https://grupovanguarda.jobs.recrut.ai/",)},
    {"source": "tirol", "company": "Laticínios Tirol",
     "urls": ("https://tirol.jobs.recrut.ai/",)},
    {"source": "novomateus", "company": "Novo Mateus",
     "urls": ("https://novomateus.jobs.recrut.ai/",)},
    {"source": "insi", "company": "Insi",
     "urls": ("https://insi.jobs.recrut.ai/vagas",)},
    {"source": "datum", "company": "Datum",
     "urls": ("https://datum.jobs.recrut.ai/",)},
)


def _load_tenants():
    """Load tenants from the external seed, falling back to the original 15.

    Seed format (jobs-dashboard/data/recrutai_boards_seed.json), mirroring
    totvs_boards_seed.json: {"schema_version": 1, "boards": [{"board": slug,
    "source": registry name, "company": name, "urls": [listing urls],
    "allow_empty": true only for boards validated live with no vacancies},
    ...]}. Extra seed fields (board_title, jobs_at_discovery, validated_on,
    company_confirmed) are audit metadata and are ignored here; company of
    the new tenants is an unconfirmed board title. Adding a tenant is now a
    one-place edit (the seed): TENANTS/TARGETS derive from it.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        tenants, seen_sources, seen_boards = [], set(), set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            source = str(entry.get("source") or board).strip()
            company = str(entry.get("company") or "").strip() or board
            urls = tuple(
                str(url).strip() for url in (entry.get("urls") or [])
                if str(url).strip()
            ) or (f"https://{board}.jobs.recrut.ai/",)
            if not board or board in seen_boards or source in seen_sources:
                continue
            config = {"source": source, "company": company, "urls": urls}
            if entry.get("allow_empty"):
                config["allow_empty"] = True
            tenants.append(config)
            seen_boards.add(board)
            seen_sources.add(source)
        if tenants:
            return tuple(tenants)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return FALLBACK_TENANTS


TENANTS = _load_tenants()

# Per-board failures/stats from the most recent fetch_all_tenants(), for
# inspection by the pipeline/tests. A failed board is isolated (it does not
# drop the others) but is always recorded here and printed.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


def _canonical_url(href, base_url=""):
    absolute = urljoin(base_url, html.unescape(str(href or "")).strip())
    parsed = urlsplit(absolute)
    match = JOB_RE.search(parsed.path or "")
    if not match:
        return ""
    return urlunsplit((
        parsed.scheme or "https", parsed.netloc,
        f"/job/{match.group(1).upper()}", "", "",
    ))


def _job_id(url):
    match = JOB_RE.search(urlsplit(url).path or "")
    return match.group(1).upper() if match else ""


def _detail_url(href, base, canonical):
    # Use the canonical key only for identity. Branded apply routes may
    # be the only working public detail URL.
    parsed = urlsplit(urljoin(base, html.unescape(href).strip()))
    if parsed.scheme not in ("http", "https") or parsed.netloc.casefold() != urlsplit(base).netloc.casefold():
        return ""
    if "/apply/" in parsed.path.casefold():
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    return canonical


def _static_links(url, markup):
    host = urlsplit(url).netloc.casefold()
    links = {}
    for href in HREF_RE.findall(markup or ""):
        absolute = _canonical_url(href, url)
        if absolute and urlsplit(absolute).netloc.casefold() == host:
            detail = _detail_url(href, url, absolute)
            if detail and (absolute not in links or detail != absolute):
                links[absolute] = (detail, "")
    return list(links.values())


def _listing_links(url):
    try:
        markup = get_text(url, timeout=35, retries=2)
        links = _static_links(url, markup)
        if links:
            return links
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            # Board encerrado/movido: falhar rápido, sem renderizar
            # Chromium numa página inexistente. Não é vazio legítimo,
            # nem mesmo para boards allow_empty.
            raise SourceFormatError(
                f"Recrut.AI board respondeu HTTP {error.code}"
                f" em {url} (board encerrado ou movido); sem renderização"
            ) from error
    except Exception:
        pass
    return rendered_paginated_links(
        url, r"/(?:job|apply)/[A-Z0-9]{6}(?:[/?#]|$)", timeout=120,
        max_pages=max(1, int(
            os.environ.get("RECRUT_AI_MAX_PAGES") or DEFAULT_MAX_PAGES
        )),
    )


def _location(posting):
    location = posting.get("jobLocation") or {}
    if isinstance(location, list):
        location = next((item for item in location if isinstance(item, dict)), {})
    if not isinstance(location, dict):
        location = {}
    address = location.get("address") or location
    if isinstance(address, list):
        address = next((item for item in address if isinstance(item, dict)), {})
    if not isinstance(address, dict):
        address = {}
    return (
        str(address.get("addressLocality") or address.get("city") or "").strip(),
        str(address.get("addressRegion") or address.get("region") or "").strip(),
        str(address.get("addressCountry") or address.get("country") or "BR").strip(),
    )


def _skills(posting):
    value = posting.get("skills") or posting.get("qualifications") or ""
    values = value if isinstance(value, list) else re.split(r"[,;|\n]+", str(value))
    return list(dict.fromkeys(
        strip_html(item).strip() for item in values if strip_html(item).strip()
    ))[:20]


_GENERIC_DETAIL_TITLES = frozenset({
    "description",
    "job description",
    "descrição da vaga",
})


def _explicit_work_model(text):
    """Read the modality from the short vacancy header, not the full prose."""
    value = str(text or "").casefold()
    if re.search(r"\b(?:h[ií]brid[oa]|hybrid)\b", value):
        return "hybrid"
    if re.search(r"\b(?:on[- ]?site|presencial|in[- ]office)\b", value):
        return "on-site"
    if re.search(r"\b(?:remote|remot[oa]|anywhere|home[- ]?office)\b", value):
        return "remote"
    return ""


def _header_location(text):
    matches = re.findall(
        r"(?<![A-Za-zÀ-ÿ])([A-ZÁÉÍÓÚÀÂÃÇÊÍÓÔÕÚÜ][A-Za-zÀ-ÿ]+"
        r"(?:\s+[A-ZÁÉÍÓÚÀÂÃÇÊÍÓÔÕÚÜ][A-Za-zÀ-ÿ]+){0,4})\s*-\s*([A-Z]{2})\b",
        str(text or ""),
    )
    return matches[-1] if matches else ("", "")


_CACHE_FIELDS = (
    "title", "company", "work_model", "city", "state", "country", "market",
    "published_date", "skills", "categories", "contract_types",
)


def _parse_detail(source, fallback_company, url, fallback_text=""):
    native_id = _job_id(url)
    if not native_id:
        return None
    cached = detail_cache.get(source, native_id)
    if cached and cached.get("title"):
        return job(
            source,
            native_id,
            title=cached["title"],
            company=clean_board_company(cached.get("company"), fallback_company),
            url=url,
            work_model=cached.get("work_model", ""),
            city=cached.get("city", ""),
            state=cached.get("state", ""),
            country=cached.get("country", "BR"),
            market=cached.get("market", "BR"),
            published_date=cached.get("published_date", ""),
            skills=list(cached.get("skills") or []),
            categories=list(cached.get("categories") or ["Recrut.AI"]),
            contract_types=list(cached.get("contract_types") or []),
        )
    markup = get_text(url, timeout=40, retries=2)
    parser = PublicPageParser()
    parser.feed(markup)
    posting = job_posting(markup)
    title = strip_html(posting.get("title") or "").strip()
    if not title:
        title = next((
            strip_html(value).strip() for value in parser.headings
            if strip_html(value).strip()
            and strip_html(value).casefold() not in {
                "careers", "our openings", *_GENERIC_DETAIL_TITLES
            }
        ), "")
    if not title and fallback_text:
        title = strip_html(fallback_text).split(" · ")[0].strip()
    if not title:
        return None

    organization = posting.get("hiringOrganization") or {}
    if isinstance(organization, list):
        organization = next((item for item in organization if isinstance(item, dict)), {})
    company = clean_board_company(
        str(organization.get("name") or "").strip()
        if isinstance(organization, dict) else "",
        fallback_company,
    )
    city, state, country = _location(posting)
    visible = parser.visible_text
    description = strip_html(posting.get("description") or visible)
    header = visible.split("O que buscamos?", 1)[0]
    if len(header) < 120:
        header = visible[:900]
    model = _explicit_work_model(
        " ".join((str(posting.get("jobLocationType") or ""), header))
    )
    if not city:
        city, state = _header_location(header)
    employment = posting.get("employmentType")
    row = job(
        source, native_id, title=title, company=company, url=url,
        work_model=model,
        city=city or ("Brasil" if model == "remote" else ""),
        state=state, country=country or "BR", market="BR",
        published_date=iso_date(posting.get("datePosted")),
        description=description, skills=_skills(posting),
        categories=["Recrut.AI"],
        contract_types=[str(employment).strip()] if employment else [],
    )
    detail_cache.put(
        source,
        native_id,
        {field: row[field] for field in _CACHE_FIELDS},
    )
    return row


def _fetch_tenant(config):
    links = {}
    listing_errors = []
    for listing_url in config["urls"]:
        try:
            found = _listing_links(listing_url)
        except SourceFormatError as error:
            # Outra URL do mesmo tenant ainda pode responder; só é
            # fail-fast do tenant se todas responderem 404/410.
            listing_errors.append(error)
            continue
        for href, label in found:
            canonical = _canonical_url(href, listing_url)
            if canonical:
                detail = _detail_url(href, listing_url, canonical)
                if detail and (canonical not in links or detail != canonical):
                    links[canonical] = (detail, label)
    if not links and listing_errors and len(listing_errors) == len(config["urls"]):
        raise listing_errors[0]
    if not links:
        if config.get("allow_empty"):
            return []
        raise RuntimeError(f"{config['company']} não expôs links públicos de vagas")

    workers = min(max(1, int(
        os.environ.get("RECRUT_AI_DETAIL_WORKERS") or DEFAULT_DETAIL_WORKERS
    )), 12)
    rows = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_parse_detail, config["source"], config["company"], url, label): url
            for url, label in links.values()
        }
        for future in as_completed(futures):
            try:
                row = future.result()
            except Exception:
                continue
            if row:
                rows.append(row)

    unique = {row["native_id"]: row for row in rows}
    if not unique:
        raise RuntimeError(f"{config['company']} não retornou vagas reconhecíveis")
    return list(unique.values())


def fetch_all_tenants(tenants=None):
    """Collect every tenant in parallel, isolating per-board failures.

    The registry keeps one source per tenant (pipeline isolation and
    last-valid-snapshot preservation per source are unchanged); this
    aggregator is the bounded-parallel path for collecting the whole seed
    at once. An allow-empty board returning no rows is recorded as empty,
    not as a failure. Row format/source names are identical to the
    per-tenant fetchers.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    configs = TENANTS if tenants is None else tenants
    rows, failures, boards_ok, boards_empty = [], [], 0, 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(_fetch_tenant, config): config for config in configs}
        for future in as_completed(futures):
            config = futures[future]
            try:
                board_rows = future.result()
            except Exception as error:  # noqa: BLE001 - isolated per board, recorded below
                failures.append({
                    "board": config["source"],
                    "error": f"{type(error).__name__}: {error}"[:200],
                })
                continue
            boards_ok += 1
            if not board_rows:
                boards_empty += 1
            rows.extend(board_rows)
    failures.sort(key=lambda failure: failure["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": len(configs),
        "boards_ok": boards_ok,
        "boards_failed": len(failures),
        "boards_empty": boards_empty,
        "catalog_jobs": len(rows),
    }
    print(
        f"    [recrut_ai] catalogs: {boards_ok} ok, {len(failures)} failed, "
        f"{boards_empty} empty (of {len(configs)} boards)"
    )
    for failure in failures:
        print(f"    [recrut_ai:{failure['board']}] FAILED {failure['error'][:120]}")
    return rows



def _make_tenant_fetcher(config):
    def _fetch():
        return _fetch_tenant(config)

    safe_name = re.sub(r"[^a-z0-9_]+", "_", config["source"].lower()).strip("_")
    _fetch.__name__ = f"fetch_{safe_name}"
    _fetch.__qualname__ = _fetch.__name__
    return _fetch


FETCHERS = {config["source"]: _make_tenant_fetcher(config) for config in TENANTS}
for _source, _fetcher in FETCHERS.items():
    globals()[_fetcher.__name__] = _fetcher

TARGETS = tuple((config["source"], FETCHERS[config["source"]]) for config in TENANTS)
