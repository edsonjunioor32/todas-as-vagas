# -*- coding: utf-8 -*-
"""Public vacancy boards hosted by the Compleo ATS."""
import concurrent.futures
import html
import json
import os
import re
import threading
from functools import partial
from pathlib import Path

from urllib.parse import urlsplit

from . import _detail_cache as detail_cache
from ._common import is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import get_text


SITEMAP_URL = "https://jobs.compleo.app/sitemap.xml"
# Board catalogs are fetched in parallel with a bounded pool when collecting
# every board at once. The pipeline registry keeps one source per company
# (sub-boards grouped under their parent source), so per-source
# isolation/preservation there is unchanged.
CATALOG_MAX_WORKERS = max(1, min(16, int(
    os.environ.get("COMPLEO_CATALOG_WORKERS", "5")
)))
SEED_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "compleo_boards_seed.json"
)
_SITEMAP_URLS = None
_SITEMAP_LOCK = threading.Lock()
BRAZIL_WORDS = re.compile(
    r"brasil|brazil|s[aã]o paulo|rio de janeiro|campinas|curitiba|recife|"
    r"bras[ií]lia|belo horizonte|salvador|fortaleza|porto alegre|paran[aá]|"
    r"santa catarina|minas gerais|bahia|pernambuco|cear[aá]",
    re.I,
)


def _next_data(page):
    match = re.search(
        r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        page,
        re.I | re.S,
    )
    if not match:
        raise RuntimeError("Compleo job page has no __NEXT_DATA__ payload")
    return json.loads(html.unescape(match.group(1)))


def _sitemap_urls():
    """Load the large shared Compleo sitemap at most once per process/run."""
    global _SITEMAP_URLS
    if _SITEMAP_URLS is not None:
        return _SITEMAP_URLS
    with _SITEMAP_LOCK:
        if _SITEMAP_URLS is None:
            sitemap = html.unescape(get_text(SITEMAP_URL, timeout=45, retries=2))
            urls = tuple(sorted(set(
                html.unescape(value)
                for value in re.findall(r"<loc>([^<]+)</loc>", sitemap, re.I)
            )))
            if not urls:
                raise RuntimeError("Compleo sitemap returned no URLs")
            _SITEMAP_URLS = urls
    return _SITEMAP_URLS


_CACHE_FIELDS = (
    "title", "company", "work_model", "city", "state", "country", "market",
    "published_date", "expires_date", "categories", "levels", "skills",
    "contract_types",
)


def _compleo_row(source, url, company):
    cache_key = url.rstrip("/").split("/")[-1]
    if cache_key:
        cached = detail_cache.get(source, cache_key)
        if cached is not None:
            if cached.get("_open") is False:
                return None
            if cached.get("title") and cached.get("native_id"):
                return job(
                    source,
                    cached["native_id"],
                    title=cached["title"],
                    company=cached.get("company") or company,
                    url=url,
                    work_model=cached.get("work_model", ""),
                    city=cached.get("city", "Brasil"),
                    state=cached.get("state", ""),
                    country=cached.get("country", "BR"),
                    market=cached.get("market", "BR"),
                    published_date=cached.get("published_date", ""),
                    expires_date=cached.get("expires_date", ""),
                    categories=list(cached.get("categories") or []),
                    levels=list(cached.get("levels") or []),
                    skills=list(cached.get("skills") or []),
                    contract_types=list(cached.get("contract_types") or []),
                )

    data = _next_data(get_text(url, timeout=45, retries=2))
    value = data.get("props", {}).get("pageProps", {}).get("jobViewData") or {}
    if not value or not value.get("isAvailableOnCareersSite", True):
        if cache_key:
            detail_cache.put(source, cache_key, {"_open": False})
        return None

    location = value.get("location") or {}
    city = location.get("city") or {}
    state = location.get("provinceOrState") or {}
    country = location.get("country") or {}
    model = value.get("workingModel") or {}
    contract = value.get("employmentType") or {}
    category = value.get("category") or {}
    level = value.get("experienceLevel") or {}
    tags = value.get("tags") or []
    if isinstance(tags, dict):
        tags = list(tags.values())

    country_text = str(country.get("label") or country.get("value") or "").strip()
    location_text = " ".join(str(part or "").strip() for part in (
        city.get("label"), city.get("value"), state.get("label"),
        state.get("value"), country_text,
    ))
    if country_text and not (
        is_brazil_location(location_text) or BRAZIL_WORDS.search(location_text)
    ):
        if cache_key:
            detail_cache.put(source, cache_key, {"_open": False})
        return None

    native_id = str(value.get("pk") or url.rstrip("/").split("/")[-1])
    native_id = native_id.replace("JOB:", "")
    title = str(value.get("title") or "").strip()
    if not native_id or not title:
        return None
    description = " ".join(str(value.get(field) or "") for field in (
        "description", "responsibilities", "requirements",
    ))
    row = job(
        source, native_id, title=title, company=company, url=url,
        work_model=work_model_label(raw=model.get("label") or model.get("label-pt-BR")),
        city=str(city.get("label") or city.get("value") or "Brasil").strip(),
        state=str(city.get("uf") or state.get("value") or "").strip(),
        country="BR", market="BR", published_date=iso_date(value.get("openingDate")),
        expires_date=iso_date(value.get("hiringEndDate")),
        description=strip_html(description),
        categories=[str(category.get("label") or "").strip()] if category.get("label") else [],
        levels=[str(level.get("label") or "").strip()] if level.get("label") else [],
        skills=[str(tag).strip() for tag in tags if str(tag).strip()],
        contract_types=[str(contract.get("label") or "").strip()] if contract.get("label") else [],
    )
    if cache_key:
        detail_cache.put(
            source,
            cache_key,
            {
                "_open": True,
                "native_id": native_id,
                **{field: row[field] for field in _CACHE_FIELDS},
            },
        )
    return row


def fetch_board(source, board, company):
    """Collect all active Brazil vacancies for one Compleo company board."""
    urls = []
    for url in _sitemap_urls():
        parsed = urlsplit(url)
        parts = [part.casefold() for part in parsed.path.strip("/").split("/")]
        if (
            parsed.netloc.casefold() == "jobs.compleo.app"
            and len(parts) == 3
            and parts[0] == board.casefold()
            and parts[1] == "jobdetail"
        ):
            urls.append(url)

    rows = []
    failures = []

    def fetch(url):
        try:
            return _compleo_row(source, url, company)
        except Exception as error:
            failures.append((url, error))
            print(f"    [compleo:{board}] {url}: {str(error)[:120]}")
            return None

    if urls:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(4, len(urls))
        ) as executor:
            rows = [row for row in executor.map(fetch, urls) if row]

    # A legitimate board with no public postings is an empty feed. Any detail
    # outage marks this source unhealthy while carrying successful rows so the
    # catalog can publish partial work and preserve its last healthy snapshot.
    unique = {}
    for row in rows:
        unique.setdefault(row.get("native_id") or row.get("url"), row)
    rows = list(unique.values())
    if failures:
        error = RuntimeError(
            f"Compleo/{board}: {len(failures)} of {len(urls)} detail requests failed"
        )
        error.rows = rows
        raise error
    return rows



# Fallback used only if the external seed is missing or invalid: the boards
# known before the 2026-12-11 enumeration (15 COMPANIES, Grandy's two extra
# sub-boards and the three EXTRA_BOARDS registered elsewhere).
COMPANIES = (
    ("mootit", "Moot It Consulting"),
    ("slmandic", "São Leopoldo Mandic"),
    ("frigelar", "Frigelar"),
    ("grupokyly", "Grupo Kyly"),
    ("ctdoagro", "Consultoria Talentos do Agro"),
    ("grupolagoa", "Grupo Lagoa"),
    ("lncarreira", "L&N Carreira"),
    ("rhvital", "RH Vital"),
    ("grupobembarato", "Grupo Bem Barato"),
    ("faisrh", "Fais RH"),
    ("excelenciarh", "Excelência RH"),
    ("grandy", "Grandy"),
    ("agiliza", "Agiliza Soluções Empresariais"),
    ("slmandic.slmandichospitais", "São Leopoldo Mandic Hospitais"),
    ("harpiait", "Harpia IT"),
)

EXTRA_BOARDS = (
    ("providerit", "providerit", "Provider IT"),
    ("beq", "BEQ", "B&Q Energia"),
    ("emphasys", "emphasys", "Emphasys IT Services"),
)

# Sources registered outside compleo.TARGETS (requested_portals modules);
# they are in the seed so the board list is complete in one place, but must
# not be registered twice.
EXTERNAL_SOURCES = frozenset(source for source, _board, _company in EXTRA_BOARDS)


def _fallback_boards():
    boards = {}
    for board, company in COMPANIES:
        boards[board] = {"company": company, "source": board}
    for board in ("grandy.supermercadogule", "grandy.sanrafael"):
        boards[board] = {"company": "Grandy", "source": "grandy"}
    for source, board, company in EXTRA_BOARDS:
        boards[board] = {"company": company, "source": source}
    return boards


FALLBACK_BOARDS = _fallback_boards()


def _load_boards():
    """Load boards from the external seed, falling back to the original 20.

    Seed format (jobs-dashboard/data/compleo_boards_seed.json), mirroring
    totvs_boards_seed.json: {"schema_version": 1, "boards": [{"board": slug,
    "source": registry name, "company": name, "allow_empty": true only for
    boards validated live with no vacancies}, ...]}. Sub-boards carry their
    parent board's source and are deduplicated by native_id when collected.
    Extra seed fields (board_title, jobs_at_discovery, validated_on,
    company_confirmed) are audit metadata and are ignored here; company of
    the new boards is an unconfirmed board title. Adding a board is now a
    one-place edit (the seed). The legacy Compleo pattern
    ({tenant}.compleo.com.br) is not part of this seed/collector.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        boards = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            source = str(entry.get("source") or board).strip()
            company = str(entry.get("company") or "").strip() or board
            if not board or board in boards:
                continue
            config = {"company": company, "source": source}
            if entry.get("allow_empty"):
                config["allow_empty"] = True
            boards[board] = config
        if boards:
            return boards
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return dict(FALLBACK_BOARDS)


BOARDS = _load_boards()


def _board_groups(boards=None):
    """Group board slugs by registry source, preserving seed order."""
    configs = BOARDS if boards is None else boards
    groups = {}
    for board, config in configs.items():
        source = config.get("source") or board
        group = groups.setdefault(
            source, {"company": config["company"], "boards": []}
        )
        group["boards"].append(board)
    return groups


BOARD_GROUPS = _board_groups()

# Per-board failures/stats from the most recent fetch_all_compleo_boards(),
# for inspection by the pipeline/tests. A failed board is isolated (it does
# not drop the others) but is always recorded here and printed.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


def _fetch_source_group(source, group):
    """Collect one source's boards, collapsing repeated vacancy IDs.

    Sub-boards are subsets/duplicates of their parent board, so rows are
    deduplicated by native_id across the whole group. A board with no
    public postings is an empty feed, not a failure; a board whose detail
    requests failed marks the source unhealthy while carrying the rows
    that did succeed.
    """
    rows, failures, seen = [], [], set()
    for board in group["boards"]:
        try:
            board_rows = fetch_board(source, board, group["company"])
        except Exception as error:  # noqa: BLE001 - isolated per board, recorded below
            failures.append(str(error))
            board_rows = getattr(error, "rows", []) or []
        for row in board_rows:
            key = row.get("native_id") or row.get("url")
            if key and key not in seen:
                seen.add(key)
                rows.append(row)
    if failures:
        error = RuntimeError(
            f"Compleo/{source} sub-board failure: " + "; ".join(failures)[:140]
        )
        error.rows = rows
        raise error
    return rows


def fetch_grandy():
    """Combine Grandy's branded sub-boards and collapse repeated vacancy IDs."""
    return _fetch_source_group("grandy", BOARD_GROUPS["grandy"])


def _make_board_fetcher(source, board=None, company=None):
    if board is None:
        group = BOARD_GROUPS[source]

        def _fetch():
            return _fetch_source_group(source, group)

    else:

        def _fetch():
            return fetch_board(source, board, company)

    _fetch.__name__ = f"fetch_{source.replace('.', '_')}"
    _fetch.__qualname__ = _fetch.__name__
    return _fetch


BOARD_FETCHERS = {source: _make_board_fetcher(source) for source in BOARD_GROUPS}
BOARD_FETCHERS["grandy"] = fetch_grandy

TARGETS = tuple(
    (source, BOARD_FETCHERS[source])
    for source in BOARD_GROUPS
    if source not in EXTERNAL_SOURCES
)


def fetch_all_compleo_boards(boards=None):
    """Collect every source group in parallel, isolating per-board failures.

    The registry keeps one source per company group (pipeline isolation and
    last-valid-snapshot preservation per source are unchanged); this
    aggregator is the bounded-parallel path for collecting the whole seed
    at once. Rows are deduplicated by (source, native_id), so sub-boards
    duplicating their parent do not inflate the catalog. A group returning
    no rows is recorded as empty, not as a failure.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    groups = _board_groups(boards)
    rows, failures, boards_ok, boards_empty = [], [], 0, 0
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=CATALOG_MAX_WORKERS
    ) as pool:
        futures = {
            pool.submit(_fetch_source_group, source, group): source
            for source, group in groups.items()
        }
        for future in concurrent.futures.as_completed(futures):
            source = futures[future]
            try:
                group_rows = future.result()
            except Exception as error:  # noqa: BLE001 - isolated per board, recorded below
                failures.append({
                    "board": source,
                    "error": f"{type(error).__name__}: {error}"[:200],
                })
                group_rows = getattr(error, "rows", []) or []
                if not group_rows:
                    continue
            else:
                boards_ok += 1
                if not group_rows:
                    boards_empty += 1
            seen = {(row.get("source"), row.get("native_id")) for row in rows}
            for row in group_rows:
                key = (row.get("source"), row.get("native_id") or row.get("url"))
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
    failures.sort(key=lambda failure: failure["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": sum(len(group["boards"]) for group in groups.values()),
        "sources_total": len(groups),
        "boards_ok": boards_ok,
        "boards_failed": len(failures),
        "boards_empty": boards_empty,
        "catalog_jobs": len(rows),
    }
    print(
        f"    [compleo] catalogs: {boards_ok} ok, {len(failures)} failed, "
        f"{boards_empty} empty (of {len(groups)} sources, "
        f"{LAST_CATALOG_STATS['boards_total']} boards)"
    )
    for failure in failures:
        print(f"    [compleo:{failure['board']}] FAILED {failure['error'][:120]}")
    return rows
