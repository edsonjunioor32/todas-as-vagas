# -*- coding: utf-8 -*-
"""Public vacancy boards hosted by the Compleo ATS.

Two board patterns share this collector and its seed
(jobs-dashboard/data/compleo_boards_seed.json): the current
jobs.compleo.app/{board}/jobdetail/{id} boards ("pattern": "jobs") and the
legacy {tenant}.compleo.com.br installations ("pattern": "legacy",
server-rendered listing + /Visualizar/{id} details, the pattern the
NTConsult collector originally implemented for a single tenant). Legacy
tenants whose vacancies already arrive through a current board (lince,
stautrh) are recorded in the seed as excluded duplicates, and ntconsult
keeps its own source, so no vacancy is collected twice.
"""
import concurrent.futures
import html
import json
import os
import re
import threading
from datetime import datetime
from functools import partial
from html.parser import HTMLParser
from pathlib import Path

from urllib.parse import urlencode, urljoin, urlsplit

from . import _detail_cache as detail_cache
from ._common import is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import get_json, get_text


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



# --- Legacy Compleo pattern: https://{tenant}.compleo.com.br/ -------------
# Server-rendered listing on page 1, remaining pages through the small
# /Pesquisar JSON endpoint, details at /Visualizar/{id}. Generalized from
# the single-tenant NTConsult collector; ntconsult itself stays registered
# separately and is not duplicated here.

LEGACY_DETAIL_RE = re.compile(
    r'href\s*=\s*["\'](/Visualizar/\d+)(?:[?#][^"\']*)?["\']', re.I
)
LEGACY_DATE_RE = re.compile(r"Publicada\s+em:\s*(\d{1,2}/\d{1,2}/\d{4})", re.I)
# Safety bound only: hitting it raises instead of silently truncating the
# catalog (the largest legacy tenant had 51 listing pages at discovery).
LEGACY_MAX_PAGES = max(1, int(os.environ.get("COMPLEO_LEGACY_MAX_PAGES", "1000")))
BRAZIL_UFS = frozenset({
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
})
FOREIGN_LOCATION_RE = re.compile(
    r"portugal|espanha|españa|argentina|chile|m[eé]xico|col[oô]mbia|peru|"
    r"uruguai|paraguai|angola|mo[cç]ambique|estados unidos|united states|"
    r"\busa\b|canad[aá]|alemanha|fran[cç]a|it[aá]lia|reino unido|"
    r"lisboa|porto/portugal|madrid|buenos aires|santiago",
    re.I,
)
LEGACY_LOCATION_LABELS = ("local", "cidade", "localidade", "localização", "localizacao")


class _LegacyMetaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        data = {str(key).lower(): str(value or "") for key, value in attrs}
        key = (data.get("property") or data.get("name") or "").lower()
        if key in {"og:title", "og:description", "description"}:
            self.values[key] = html.unescape(data.get("content", "")).strip()


class _LegacyHeadingParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._tag = ""
        self._parts = []
        self.values = []

    def handle_starttag(self, tag, _attrs):
        if tag.lower() in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._tag = tag.lower()
            self._parts = []

    def handle_data(self, data):
        if self._tag:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == self._tag:
            value = strip_html(" ".join(self._parts))
            if value:
                self.values.append(value)
            self._tag = ""
            self._parts = []


def _legacy_base_url(tenant):
    return f"https://{tenant}.compleo.com.br"


def _legacy_detail_urls(markup, base_url):
    seen = set()
    urls = []
    for match in LEGACY_DETAIL_RE.finditer(markup or ""):
        url = urljoin(base_url + "/", html.unescape(match.group(1))).split("#", 1)[0]
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def _legacy_listing_markup(tenant, page):
    base_url = _legacy_base_url(tenant)
    listing_url = base_url + "/"
    if page == 1:
        return get_text(
            listing_url, headers={"Referer": listing_url}, timeout=45, retries=3
        )
    query = urlencode({"page": page, "pesquisa": ""})
    payload = get_json(
        f"{base_url}/Pesquisar?{query}",
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": listing_url,
            "X-Requested-With": "XMLHttpRequest",
        },
        timeout=45,
        retries=3,
    )
    if not isinstance(payload, dict) or payload.get("sucesso") is not True:
        return ""
    return str(payload.get("viewLista") or "")


def _legacy_all_detail_urls(tenant):
    """Every public detail URL of a legacy tenant, with no silent page cap.

    Pagination ends when a page contributes no new URLs. A tenant with no
    public vacancies returns an empty list (allow-empty), not an error.
    """
    base_url = _legacy_base_url(tenant)
    urls, seen = [], set()
    page = 1
    while True:
        if page > LEGACY_MAX_PAGES:
            raise RuntimeError(
                f"Compleo legacy/{tenant}: listing exceeded "
                f"{LEGACY_MAX_PAGES} pages"
            )
        page_urls = _legacy_detail_urls(_legacy_listing_markup(tenant, page), base_url)
        new_urls = [url for url in page_urls if url not in seen]
        if not new_urls:
            break
        urls.extend(new_urls)
        seen.update(new_urls)
        page += 1
    return urls


def _legacy_date_value(value):
    match = LEGACY_DATE_RE.search(value or "")
    if not match:
        return ""
    try:
        return datetime.strptime(match.group(1), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def _legacy_label_value(headings, prefixes):
    for heading in headings:
        normalized = " ".join(heading.split())
        for prefix in prefixes:
            if normalized.casefold().startswith(prefix):
                return normalized[len(prefix):].strip(" :-")
    return ""


def _legacy_city_state(location, title):
    """City/state from a legacy location label, falling back to the title."""
    text = (location or "").split("|", 1)[0].strip()
    match = re.match(r"(.+?)/([A-Za-z]{2})$", text)
    if match and match.group(2).upper() in BRAZIL_UFS:
        return match.group(1).strip(), match.group(2).upper()
    if text:
        return text, ""
    match = re.search(r"([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ' ]*?)/([A-Z]{2})\b", title or "")
    if match and match.group(2) in BRAZIL_UFS:
        city = re.split(r"[–\-]", match.group(1))[-1].strip()
        return city, match.group(2)
    return "Brasil", ""


def _legacy_is_brazil(location, city, state):
    """Brazil filter equivalent to the current boards.

    The current collector drops a vacancy only when its structured country
    is explicitly not Brazil; a missing country is kept. Legacy pages have
    no country field, so the equivalent is: keep Brazilian UF/city/state
    evidence and location-less postings, drop only an explicitly foreign
    location.
    """
    if state in BRAZIL_UFS:
        return True
    text = " ".join(part for part in (location, city) if part)
    if is_brazil_location(text) or BRAZIL_WORDS.search(text):
        return True
    return not FOREIGN_LOCATION_RE.search(text)


def _parse_legacy_detail(source, company, url, markup):
    """Parse one legacy /Visualizar/{id} page into the Compleo row format."""
    meta = _LegacyMetaParser()
    meta.feed(markup or "")
    headings = _LegacyHeadingParser()
    headings.feed(markup or "")

    title = meta.values.get("og:title", "")
    if not title:
        title = next(
            (
                value for value in headings.values
                if not value.casefold().startswith(
                    ("tipo de contratação", "publicada em:", "experiência:",
                     "local:", "cidade:", "localidade:", "localização:")
                )
            ),
            "",
        )
    title = strip_html(title)
    title = re.sub(r"^(?:oportunidade|vaga)\s+(?:de\s+)?", "", title, flags=re.I).strip()
    if not title:
        return None

    location = _legacy_label_value(headings.values, LEGACY_LOCATION_LABELS)
    contract = _legacy_label_value(headings.values, ("tipo de contratação",))
    experience = _legacy_label_value(headings.values, ("experiência",))
    published = next(
        (value for value in headings.values
         if value.casefold().startswith("publicada em:")),
        "",
    )
    city, state = _legacy_city_state(location, title)
    if not _legacy_is_brazil(location, city, state):
        return None
    description = strip_html(
        meta.values.get("og:description") or meta.values.get("description") or ""
    )
    raw_context = " ".join([title, location, contract, experience, description])
    return job(
        source,
        url.rstrip("/").rsplit("/", 1)[-1],
        title=title,
        company=company,
        url=url,
        work_model=work_model_label(raw=raw_context),
        city=city,
        state=state,
        country="BR",
        market="BR",
        published_date=_legacy_date_value(published),
        description=description,
        levels=[experience] if experience else [],
        contract_types=[contract] if contract else [],
    )


def _legacy_detail_row(source, tenant, company, url):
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
    markup = get_text(
        url,
        headers={"Referer": _legacy_base_url(tenant) + "/"},
        timeout=45,
        retries=3,
    )
    row = _parse_legacy_detail(source, company, url, markup)
    if cache_key:
        if row is None:
            detail_cache.put(source, cache_key, {"_open": False})
        else:
            detail_cache.put(
                source,
                cache_key,
                {
                    "_open": True,
                    "native_id": row["native_id"],
                    **{field: row[field] for field in _CACHE_FIELDS},
                },
            )
    return row


def fetch_legacy_board(source, tenant, company):
    """Collect all active Brazil vacancies for one legacy Compleo tenant.

    Detail requests run in a bounded pool; a detail outage marks the
    source unhealthy while carrying the rows that did succeed, exactly
    like fetch_board. A tenant with no public postings is an empty feed.
    """
    urls = _legacy_all_detail_urls(tenant)
    rows, failures = [], []

    def fetch(url):
        try:
            return _legacy_detail_row(source, tenant, company, url)
        except Exception as error:  # noqa: BLE001 - isolated per detail, recorded below
            failures.append((url, error))
            print(f"    [compleo-legacy:{tenant}] {url}: {str(error)[:120]}")
            return None

    if urls:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(4, len(urls))
        ) as executor:
            rows = [row for row in executor.map(fetch, urls) if row]

    unique = {}
    for row in rows:
        unique.setdefault(row.get("native_id") or row.get("url"), row)
    rows = list(unique.values())
    if failures:
        error = RuntimeError(
            f"Compleo legacy/{tenant}: {len(failures)} of {len(urls)} "
            "detail requests failed"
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
        boards[board] = {
            "company": company, "source": board,
            "board": board, "pattern": "jobs",
        }
    for board in ("grandy.supermercadogule", "grandy.sanrafael"):
        boards[board] = {
            "company": "Grandy", "source": "grandy",
            "board": board, "pattern": "jobs",
        }
    for source, board, company in EXTRA_BOARDS:
        boards[board] = {
            "company": company, "source": source,
            "board": board, "pattern": "jobs",
        }
    return boards


FALLBACK_BOARDS = _fallback_boards()


def _load_boards():
    """Load boards from the external seed, falling back to the original 20.

    Seed format (jobs-dashboard/data/compleo_boards_seed.json), mirroring
    totvs_boards_seed.json: {"schema_version": 1, "boards": [{"board": slug,
    "pattern": "jobs" (jobs.compleo.app, the default) or "legacy"
    ({tenant}.compleo.com.br), "source": registry name, "company": name,
    "allow_empty": true for boards/tenants that may legitimately be
    empty}, ...]}. Sub-boards carry their parent board's source and are
    deduplicated by native_id when collected. Legacy entries are keyed
    "{tenant}@legacy" so a legacy tenant can never collide with a current
    board of the same slug. Extra seed fields (board_title,
    jobs_at_discovery, validated_on, company_confirmed) are audit
    metadata and are ignored here; company of the new boards/tenants is
    unconfirmed. Adding a board/tenant is a one-place edit (the seed).
    Excluded duplicates/tests and the separately collected ntconsult are
    recorded in the seed outside "boards" and never loaded here.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        boards = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            pattern = str(entry.get("pattern") or "jobs").strip().casefold()
            if pattern not in {"jobs", "legacy"}:
                continue
            source = str(entry.get("source") or board).strip()
            company = str(entry.get("company") or "").strip() or board
            key = board if pattern == "jobs" else f"{board}@legacy"
            if not board or key in boards:
                continue
            config = {
                "company": company, "source": source,
                "board": board, "pattern": pattern,
            }
            if entry.get("allow_empty"):
                config["allow_empty"] = True
            boards[key] = config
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
            source, {"company": config["company"], "boards": [], "configs": {}}
        )
        group["boards"].append(board)
        group["configs"][board] = config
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
        config = (group.get("configs") or {}).get(board) or {}
        try:
            if config.get("pattern") == "legacy":
                board_rows = fetch_legacy_board(
                    source, config.get("board") or board, group["company"]
                )
            else:
                board_rows = fetch_board(
                    source, config.get("board") or board, group["company"]
                )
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
