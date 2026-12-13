# -*- coding: utf-8 -*-
"""Public Rippling ATS career-board collectors.

Cada empresa é um tenant na seed externa
``jobs-dashboard/data/rippling_boards_seed.json`` (21 tenants validados
ao vivo em 2026-12-12, 77 vagas BR; ``skeelo`` fica fora por já ter
fonte própria em ``sources/skeelo.py`` — coletar os dois lados
duplicaria as vagas, porque a deduplicação trata cada fonte
separadamente). Para incluir uma empresa nova, acrescente um board na
seed (``board``, ``source``, ``tenant``, ``company`` e, quando
necessário, ``allow_empty``); ``TARGETS`` gera as fontes do registro.
``FALLBACK_TENANTS`` guarda os mesmos 21 tenants para o caso de a seed
sumir, de modo que o registro não encolha em silêncio.

A coleta diária lê a página pública do board
(``ats.rippling.com/{tenant}/jobs``) com filtro Brasil no servidor
(``country=BR``), pagina por ``page``/``pageSize`` até o
``totalItems`` reportado no JSON embutido (``__NEXT_DATA__``, query
``job-posts`` do estado desidratado), deduplica por UUID e confere a
localização como segunda barreira — sem descarte silencioso:
localização desconhecida/sem país é mantida (o filtro do servidor é a
evidência primária) e contada em ``LAST_LOCATION_STATS``; só
localização explicitamente estrangeira é descartada, também contada e
impressa. Paginação incompleta/repetida, total que muda no meio da
varredura, teto de segurança ou item inválido registram o truncamento
em ``LAST_TRUNCATIONS`` (com aviso visível) e falham a fonte do tenant,
para o pipeline preservar o snapshot anterior em vez de publicar um
catálogo parcial como sucesso. HTTP 429 é retentado com backoff por
``get_text`` (honrando ``Retry-After``). Tenants validados com só 1
vaga BR são ``allow_empty``: zerar limpa a fonte em vez de falhá-la.
"""
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from ._common import is_brazil_location, job, work_model_label
from ._http import get_text


BOARD_HOST = "ats.rippling.com"
PAGE_SIZE = 100
MAX_POSITIONS = 5000
# Tenants com coletor próprio nunca entram na seed genérica.
EXCLUDED_TENANTS = frozenset({"skeelo"})

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "rippling_boards_seed.json"
CATALOG_MAX_WORKERS = max(
    1, min(16, int(os.environ.get("RIPPLING_CATALOG_WORKERS", "4")))
)

_TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.I,
)
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.S,
)

# Fallback usado só se a seed externa estiver ausente/inválida/vazia:
# os mesmos 21 tenants validados, sem os metadados de auditoria.
# (source, tenant, company, allow_empty)
_FALLBACK_ROWS = (
    ("g-mining-services", "g-mining-services_pt", "G Mining Services", False),
    ("onerpm", "onerpm", "ONErpm", False),
    ("perle", "perle", "Perle", False),
    ("quartile", "careers-quartile", "Quartile", False),
    ("accommodations-plus-international",
     "accommodations-plus-international",
     "Accommodations Plus International", False),
    ("latitudesh", "latitudesh-jobs", "Latitude.sh", False),
    ("eurasia-group", "eurasia-group", "Eurasia Group", False),
    ("oneclick-code", "oneclick-code-careers", "OneClick Code", False),
    ("selfpublishingcom", "selfpublishingcom-careers",
     "selfpublishing.com", False),
    ("terradot", "terradot-careers", "Terradot", False),
    ("hilbert", "hilbert", "Hilbert", False),
    ("must-university", "must-university", "MUST University", False),
    ("commandlink", "commandlink", "CommandLink", False),
    ("onfleet", "onfleet-careers", "Onfleet", False),
    ("sunco-lighting", "sunco-lighting", "SUNCO", True),
    ("caliza", "caliza", "Caliza Financial Technologies", True),
    ("wingz", "wingz-international", "Wingz", True),
    ("argyle", "argyle", "Argyle", True),
    ("rallyware", "rallyware-careers", "Rallyware", True),
    ("well-done-chemical", "well-done-chemical-llc",
     "Well Done Chemical", True),
    ("ip-house", "ip-house", "IP House", True),
)
FALLBACK_TENANTS = {
    source: {
        "tenant": tenant,
        "company": company,
        "allow_empty": allow_empty,
    }
    for source, tenant, company, allow_empty in _FALLBACK_ROWS
}


def _load_tenants():
    """Load tenants from the external seed, keyed by source name.

    Extra seed fields (jobs_at_discovery, validated_on and the
    excluded/pending lists) are audit metadata from discovery and are
    ignored here. Tenants validated with only 1 Brazilian vacancy
    carry ``allow_empty`` so a week with no Brazilian vacancy clears
    the source instead of failing it. ``skeelo`` is refused even if it
    is added to the seed by mistake: it already has its own source.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        tenants = {}
        seen_tenants = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            source = str(entry.get("source") or board).strip()
            tenant = str(entry.get("tenant") or board).strip()
            company = str(entry.get("company") or "").strip()
            if not board or board in seen_tenants or source in tenants:
                continue
            if tenant in seen_tenants or tenant in EXCLUDED_TENANTS:
                continue
            if not _SOURCE_RE.match(source) or not _TENANT_RE.match(tenant):
                continue
            if not company:
                continue
            seen_tenants.add(board)
            seen_tenants.add(tenant)
            tenants[source] = {
                "tenant": tenant,
                "company": company,
                "allow_empty": bool(entry.get("allow_empty")),
            }
        if not tenants:
            raise ValueError("empty seed")
        return tenants
    except (OSError, ValueError, TypeError, AttributeError):
        return {name: dict(config) for name, config in FALLBACK_TENANTS.items()}


TENANTS = _load_tenants()

# Per-tenant failures/stats from the most recent fetch_all_tenants().
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}
# Per-source location classification from the most recent collection:
# {"unrecognized_location": n, "discarded_foreign_location": n}. A
# position is never dropped silently: an unknown location is kept (the
# server-side country=BR filter is the primary evidence) and counted
# here; only an explicitly foreign location is discarded, and that
# discard is counted and printed as well.
LAST_LOCATION_STATS = {}
_LOCATION_STATS_LOCK = threading.Lock()
# Truncations are recorded here and printed as warnings, never silent:
# a truncated scan fails its tenant source instead of publishing a
# partial catalogue as a successful refresh.
LAST_TRUNCATIONS = []
_TRUNCATIONS_LOCK = threading.Lock()


def _record_truncation(kind, detail):
    entry = {"kind": kind, "detail": detail}
    with _TRUNCATIONS_LOCK:
        LAST_TRUNCATIONS.append(entry)
    print(f"::warning::[rippling] truncamento {kind}: {detail}")


def _board_url(config, page):
    query = urlencode({
        "country": "BR",
        "page": page,
        "pageSize": PAGE_SIZE,
    })
    return f"https://{BOARD_HOST}/{config['tenant']}/jobs?{query}"


def _jobs_payload(markup, config, page):
    """Extract the ``job-posts`` page from the embedded Next.js JSON.

    The dehydrated state also carries ``locations``/``departments``
    queries with the same ``totalItems``/``items`` shape, so the jobs
    query is selected by its tenant, country and pagination query key.
    Ambiguous or unverifiable keys fail rather than accepting another feed.
    """
    match = _NEXT_DATA_RE.search(markup or "")
    if not match:
        raise RuntimeError(
            f"{config['company']} Rippling board has no embedded job data"
        )
    try:
        data = json.loads(match.group(1))
    except ValueError as error:
        raise RuntimeError(
            f"{config['company']} Rippling board returned invalid JSON"
        ) from error
    page_props = ((data.get("props") or {}).get("pageProps") or {})
    board = ((page_props.get("apiData") or {}).get("jobBoard") or {})
    slug = str(board.get("slug") or "").strip()
    if slug and slug != config["tenant"]:
        raise RuntimeError(
            f"{config['company']} Rippling board slug {slug!r} does not "
            f"match tenant {config['tenant']!r}"
        )
    queries = (
        (page_props.get("dehydratedState") or {}).get("queries") or []
    )
    matches = []
    for query in queries:
        if not isinstance(query, dict):
            continue
        payload = ((query.get("state") or {}).get("data") or {})
        if not isinstance(payload, dict):
            continue
        if not isinstance(payload.get("items"), list):
            continue
        if "totalItems" not in payload:
            continue
        query_key = query.get("queryKey") or []
        if (not isinstance(query_key, list) or len(query_key) < 5
                or query_key[:3] != ["board", config["tenant"], "job-posts"]
                or not isinstance(query_key[4], dict)):
            continue
        filters = query_key[4]
        if (filters.get("country") == "BR"
                and type(filters.get("page")) is int and filters["page"] == page
                and type(filters.get("pageSize")) is int
                and filters["pageSize"] == PAGE_SIZE):
            matches.append(payload)
    if len(matches) == 1:
        return matches[0]
    raise RuntimeError(
        f"{config['company']} Rippling board has no unique verified job-posts query"
    )


def _location_classification(item):
    """Classify a position as "brazil", "foreign" or "unrecognized".

    ``country=BR`` already filters on the server, so the locations are
    only a secondary check: a Brazilian country code (or a Brazilian
    place name) confirms it; every location carrying an explicit
    foreign country contradicts the server filter; anything else — no
    locations, no country code, a generic "Remote" — is unrecognized
    and must be kept, never silently dropped.
    """
    locations = item.get("locations")
    if not isinstance(locations, list):
        return "unrecognized"
    dicts = [loc for loc in locations if isinstance(loc, dict)]
    if not dicts:
        return "unrecognized"
    for location in dicts:
        code = str(location.get("countryCode") or "").strip().upper()
        country = str(location.get("country") or "").strip()
        if code == "BR" or country.casefold() in {"brazil", "brasil"}:
            return "brazil"
        if is_brazil_location(location.get("name")):
            return "brazil"
    if all(
        len(str(location.get("countryCode") or "").strip()) == 2
        and str(location.get("countryCode")).strip().upper() != "BR"
        for location in dicts
    ):
        return "foreign"
    return "unrecognized"


def _chosen_location(item):
    """Prefer a Brazilian location over the other listed locations."""
    locations = item.get("locations")
    if not isinstance(locations, list):
        return {}
    dicts = [loc for loc in locations if isinstance(loc, dict)]
    for location in dicts:
        if str(location.get("countryCode") or "").strip().upper() == "BR":
            return location
    return dicts[0] if dicts else {}


def _position_url(item, native_id, config):
    candidate = str(item.get("url") or "").strip()
    parsed = urlsplit(candidate)
    expected_path = f"/{config['tenant']}/jobs/{native_id}"
    if (
        parsed.scheme == "https"
        and parsed.netloc.casefold() == BOARD_HOST
        and parsed.path.rstrip("/") == expected_path
        and not parsed.query
        and not parsed.fragment
    ):
        return candidate
    return f"https://{BOARD_HOST}{expected_path}"


def _normalize_position(item, source, config):
    """Map a public Rippling position into the shared vacancy schema."""
    if not isinstance(item, dict):
        return None
    native_id = str(item.get("id") or "").strip()
    title = str(item.get("name") or "").strip()
    if not _UUID_RE.fullmatch(native_id) or not title:
        return None
    if _location_classification(item) == "foreign":
        return None

    location = _chosen_location(item)
    workplace_type = str(location.get("workplaceType") or "").strip().upper()
    city = str(location.get("city") or "").strip()
    state = str(
        location.get("stateCode") or location.get("state") or ""
    ).strip()
    if workplace_type == "REMOTE" and not city:
        city = "Brasil"

    department = item.get("department")
    if isinstance(department, dict):
        department_name = str(
            department.get("displayName") or department.get("name") or ""
        ).strip()
    else:
        department_name = str(department or "").strip()

    return job(
        source,
        native_id,
        title=title,
        company=config["company"],
        url=_position_url(item, native_id, config),
        work_model=work_model_label(
            remote_flag=True if workplace_type == "REMOTE" else None,
            raw=" ".join((
                workplace_type.replace("_", "-"),
                str(location.get("name") or ""),
            )),
        ),
        city=city,
        state=state,
        country="BR",
        market="BR",
        categories=[department_name] if department_name else [],
    )


def fetch_tenant(name):
    """Collect the Brazilian postings of one configured Rippling tenant.

    Pages through the public board with the server-side ``country=BR``
    filter until the reported ``totalItems`` is reached. Any
    truncation signal (short/repeated/empty page before the total,
    total changing mid-scan, safety cap, invalid item) is recorded in
    ``LAST_TRUNCATIONS`` and raised, so the pipeline preserves the
    tenant's previous snapshot instead of publishing a partial set.
    Tenants validated with only 1 Brazilian vacancy are
    ``allow_empty`` in the seed: returning no Brazilian vacancy clears
    the source instead of failing it.
    """
    config = TENANTS[name]
    rows = []
    seen = set()
    expected_count = None
    page = 0
    location_stats = {
        "unrecognized_location": 0,
        "discarded_foreign_location": 0,
    }

    def fail(kind, detail):
        _record_truncation(kind, f"{name}: {detail}")
        raise RuntimeError(f"{config['company']} Rippling {detail}")

    while expected_count is None or len(seen) < expected_count:
        markup = get_text(
            _board_url(config, page), timeout=40, retries=4, backoff=3.0
        )
        payload = _jobs_payload(markup, config, page)
        items = payload["items"]
        try:
            count = int(payload.get("totalItems"))
        except (TypeError, ValueError):
            fail("invalid_total", "returned an invalid totalItems")
        if count < 0 or (count == 0 and items):
            fail("inconsistent_total", "returned an inconsistent totalItems")
        if expected_count is None:
            expected_count = count
            if expected_count > MAX_POSITIONS:
                fail(
                    "max_positions",
                    f"reports {expected_count} positions, above the "
                    f"safe limit of {MAX_POSITIONS}",
                )
        elif count != expected_count:
            fail(
                "total_changed",
                "result count changed during pagination",
            )
        try:
            returned_page = int(payload.get("page"))
        except (TypeError, ValueError):
            returned_page = page
        if returned_page != page:
            fail(
                "page_mismatch",
                f"returned page {returned_page} for requested page {page}",
            )
        try:
            page_size = int(payload.get("pageSize"))
        except (TypeError, ValueError):
            page_size = PAGE_SIZE
        if page_size < 1:
            page_size = PAGE_SIZE

        if not items:
            if len(seen) < expected_count:
                fail(
                    "empty_page",
                    "pagination ended before its reported count",
                )
            break

        page_ids = [
            str(item.get("id") or "").strip()
            for item in items
            if isinstance(item, dict)
        ]
        new_ids = {identifier for identifier in page_ids if identifier} - seen
        if not new_ids:
            fail(
                "repeated_page",
                "pagination returned no new positions",
            )

        for item in items:
            if not isinstance(item, dict):
                fail("invalid_item", "returned a non-object position")
            identifier = str(item.get("id") or "").strip()
            if not _UUID_RE.fullmatch(identifier) or not str(item.get("name") or "").strip():
                fail("invalid_item", "returned a position without a valid UUID or title")
            if identifier and identifier in seen:
                continue
            if identifier:
                seen.add(identifier)
            classification = _location_classification(item)
            if classification == "foreign":
                # Explicitly foreign despite the server-side Brazil
                # filter: discarded, but counted and printed below —
                # never a silent drop behind a successful collection.
                location_stats["discarded_foreign_location"] += 1
                continue
            if classification == "unrecognized":
                # Unknown location format: kept, because the
                # server-side country=BR filter is the primary
                # evidence; counted so the format can be recognized
                # in a later revision instead of losing the vacancy.
                location_stats["unrecognized_location"] += 1
            row = _normalize_position(item, source=name, config=config)
            if row is None:
                fail(
                    "invalid_item",
                    "returned a position without a valid UUID or title",
                )
            rows.append(row)

        if len(items) < page_size and len(seen) < expected_count:
            fail(
                "short_page",
                "returned an incomplete pagination page",
            )
        page += 1

    if expected_count and len(seen) < expected_count:
        fail(
            "incomplete_scan",
            f"returned {len(seen)} distinct positions out of "
            f"{expected_count} reported",
        )
    with _LOCATION_STATS_LOCK:
        LAST_LOCATION_STATS[name] = dict(location_stats)
    if any(location_stats.values()):
        print(
            f"[rippling:{name}] locations: "
            f"{location_stats['unrecognized_location']} unrecognized "
            f"(kept), {location_stats['discarded_foreign_location']} "
            f"explicitly foreign (discarded)"
        )
    if not rows and not config.get("allow_empty"):
        raise RuntimeError(
            f"{config['company']} Rippling returned no public Brazil "
            "vacancies"
        )
    return rows


def fetch_all_tenants(tenants=None):
    """Collect every tenant in parallel; isolate and record failures.

    The pipeline already collects one source per tenant in parallel;
    this aggregator collects the whole seed at once (bounded workers)
    without one dead tenant dropping the others.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    names = list((tenants or TENANTS).keys())
    with _TRUNCATIONS_LOCK:
        LAST_TRUNCATIONS.clear()
    rows, failures, empty = [], [], 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_tenant, name): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                found = future.result()
            except Exception as error:  # noqa: BLE001 - isolate per tenant
                failures.append({"board": name, "error": str(error)[:300]})
                print(f"[rippling:{name}] FAILED {str(error)[:180]}")
                continue
            if not found:
                empty += 1
            rows.extend(found)
    failures.sort(key=lambda item: item["board"])
    LAST_CATALOG_FAILURES = failures
    with _LOCATION_STATS_LOCK:
        location_totals = {
            key: sum(
                LAST_LOCATION_STATS.get(name, {}).get(key, 0)
                for name in names
            )
            for key in (
                "unrecognized_location",
                "discarded_foreign_location",
            )
        }
    LAST_CATALOG_STATS = {
        "boards_total": len(names),
        "boards_failed": len(failures),
        "boards_empty": empty,
        "boards_ok": len(names) - len(failures) - empty,
        **location_totals,
    }
    print(
        f"[rippling] tenants: {LAST_CATALOG_STATS['boards_ok']} ok, "
        f"{len(failures)} failed, {empty} empty (of {len(names)} tenants); "
        f"locations: {location_totals['unrecognized_location']} "
        f"unrecognized (kept), "
        f"{location_totals['discarded_foreign_location']} explicitly "
        f"foreign (discarded); "
        f"{len(LAST_TRUNCATIONS)} truncamentos registrados"
    )
    return rows


def _fetcher(name):
    def fetch():
        return fetch_tenant(name)

    fetch.__name__ = fetch.__qualname__ = f"fetch_{name.replace('-', '_')}"
    fetch.__doc__ = f"Collect {TENANTS[name]['company']} vacancies from Rippling."
    return fetch


FETCHERS = {name: _fetcher(name) for name in TENANTS}
TARGETS = tuple(FETCHERS.items())

# Generated fetch_<source> attributes (fetch_onerpm, fetch_quartile,
# ...), so a new company is one seed entry, not a hand-written fetcher.
for _name, _fetch in FETCHERS.items():
    globals()[_fetch.__name__] = _fetch
del _name, _fetch
