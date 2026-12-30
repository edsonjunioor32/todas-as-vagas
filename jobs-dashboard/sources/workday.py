# -*- coding: utf-8 -*-
"""Quadros públicos Workday (myworkdayjobs/myworkdaysite) via API CXS.

Cada empresa é um board na seed externa
``jobs-dashboard/data/workday_boards_seed.json`` (7 originais + 66 novos
validados na enumeração de 2026-12-12 + Toyota/TLAC e 51 boards da
reenumeração de 2026-12-29); ``TENANTS`` agrupa os boards por
nome de fonte — os dois sites Brookfield viram uma fonte só, deduplicada
por ``native_id`` — e ``TARGETS`` gera as fontes do registro. Para incluir
uma empresa nova, acrescente um board na seed (``board``, ``source``,
``host``, ``tenant``, ``site``, ``company``, ``url`` e, quando necessário,
``detail_base``, ``brazil_facet``, ``allow_empty`` e ``search_text``).
Board sem faceta de país mas com faceta ``locations`` prefixada por país
(Verisure) usa ``location_facet_prefixes``/``exclude_location_tokens``:
os ids das localidades BR são resolvidos da própria resposta CXS a cada
coleta, sem lista de ids congelada na seed.
``FALLBACK_TENANTS`` guarda os 7 originais para o caso de a seed sumir.

Migrado de ``requested_portals_27082026`` em 15/11/2026 sem mudança de
comportamento; aquele módulo mantém apelidos para compatibilidade.
"""
import json
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

from ._common import BRAZIL_WORDS, is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import post_json

_CLUSTER_RE = re.compile(r"\b(wd\d+)\b", re.I)
_CLUSTER_LOCKS_GUARD = threading.Lock()
_CLUSTER_LOCKS: dict[str, threading.Lock] = {}
WORKDAY_PAGE_DELAY = max(0.0, float(os.environ.get("WORKDAY_PAGE_DELAY") or 0.4))


def _cluster_key(host):
    text = str(host or "").strip().casefold()
    match = _CLUSTER_RE.search(text)
    return match.group(1) if match else text


def _cluster_lock(host):
    key = _cluster_key(host)
    with _CLUSTER_LOCKS_GUARD:
        lock = _CLUSTER_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _CLUSTER_LOCKS[key] = lock
        return lock


SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "workday_boards_seed.json"
CATALOG_MAX_WORKERS = max(1, min(16, int(os.environ.get("WORKDAY_CATALOG_WORKERS", "5"))))

# Fallback usado só se a seed externa estiver ausente/inválida/vazia.
FALLBACK_TENANTS = {
    "avanade": {
        "host": "accenture.wd103.myworkdayjobs.com",
        "tenant": "accenture",
        "site": "AvanadeCareers",
        "company": "Avanade",
        "url": "https://accenture.wd103.myworkdayjobs.com/pt-BR/AvanadeCareers/",
    },
    "santander": {
        "host": "santander.wd3.myworkdayjobs.com",
        "tenant": "santander",
        "site": "SantanderCareers",
        "company": "Santander",
        "url": "https://santander.wd3.myworkdayjobs.com/pt-BR/SantanderCareers",
    },
    "iberdrola": {
        "host": "iberdrola.wd3.myworkdayjobs.com",
        "tenant": "iberdrola",
        "site": "Iberdrola",
        "company": "Iberdrola",
        "url": "https://iberdrola.wd3.myworkdayjobs.com/pt-BR/Iberdrola",
    },
    "iqvia": {
        "host": "iqvia.wd1.myworkdayjobs.com",
        "tenant": "iqvia",
        "site": "IQVIA",
        "company": "IQVIA",
        "url": "https://iqvia.wd1.myworkdayjobs.com/pt-BR/IQVIA",
    },
    "mdlz": {
        "host": "mdlz.wd3.myworkdayjobs.com",
        "tenant": "mdlz",
        "site": "External",
        "company": "Mondelēz International",
        "url": "https://mdlz.wd3.myworkdayjobs.com/pt-BR/External",
    },
    "edenred": {
        "host": "wd3.myworkdaysite.com",
        "tenant": "edenpeople",
        "site": "Edenred_Careers",
        "company": "Edenred",
        "url": "https://wd3.myworkdaysite.com/recruiting/edenpeople/Edenred_Careers/1/refreshFacet/318c8bb6f553100021d223d9780d30be",
        "detail_base": "https://wd3.myworkdaysite.com/recruiting/edenpeople/Edenred_Careers/1/",
    },
    "acciona": {
        "host": "acciona.wd3.myworkdayjobs.com",
        "tenant": "acciona",
        "site": "ACCIONA_Employment_Channel",
        "company": "ACCIONA",
        "url": "https://acciona.wd3.myworkdayjobs.com/en-US/ACCIONA_Employment_Channel/",
        "detail_base": "https://acciona.wd3.myworkdayjobs.com/en-US/ACCIONA_Employment_Channel/",
        "brazil_facet": {
            "Country": ["1a29bb1357b240ab99a2fa755cc87c0e"],
        },
    },
}

def _load_tenants():
    """Load boards from the external seed, grouped by source name.

    Extra seed fields (jobs_at_discovery, validated_on, source_note) are
    audit metadata from discovery and are ignored here. Boards sharing a
    ``source`` (the two Brookfield sites) become one tenant whose sites
    are collected together and deduplicated by native_id.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        tenants = {}
        seen_boards = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            board = str(entry.get("board") or "").strip()
            source = str(entry.get("source") or board).strip()
            host = str(entry.get("host") or "").strip()
            tenant = str(entry.get("tenant") or "").strip()
            site = str(entry.get("site") or "").strip()
            company = str(entry.get("company") or "").strip()
            url = str(entry.get("url") or "").strip()
            if not board or board in seen_boards:
                continue
            if not source or not host or not tenant or not site or not company or not url:
                continue
            seen_boards.add(board)
            site_config = {"host": host, "tenant": tenant, "site": site, "url": url}
            for field in ("detail_base", "brazil_facet", "search_text", "location_tokens",
                          "exact_location_tokens", "location_facet_prefixes",
                          "exclude_location_tokens", "strict_brazil_location"):
                if entry.get(field):
                    site_config[field] = entry[field]
            config = tenants.setdefault(
                source, {"company": company, "sites": [], "allow_empty": False}
            )
            config["sites"].append(site_config)
            if entry.get("allow_empty"):
                config["allow_empty"] = True
        if not tenants:
            raise ValueError("empty seed")
        # Single-site tenants keep the flat shape older callers expect
        # (host/tenant/site/url at the top level, beside ``sites``).
        for config in tenants.values():
            if len(config["sites"]) == 1:
                config.update(config["sites"][0])
        return tenants
    except (OSError, ValueError, TypeError, AttributeError):
        tenants = {}
        for name, config in FALLBACK_TENANTS.items():
            flat = dict(config)
            flat["sites"] = [{
                field: config[field]
                for field in ("host", "tenant", "site", "url", "detail_base", "brazil_facet")
                if config.get(field)
            }]
            flat["allow_empty"] = False
            tenants[name] = flat
        return tenants


TENANTS = _load_tenants()

# Per-tenant failures/stats from the most recent fetch_all_tenants().
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}

API = "https://{host}/wday/cxs/{tenant}/{site}/jobs"


def _detail_url(site_config, external):
    """Build the public job URL keeping the site (and locale) segment.

    ``externalPath`` from the CXS API is relative to the site root
    (``/job/<location>/<slug>``), while the seed ``url`` usually ends at
    the site segment without a trailing slash
    (``https://host/AccentureCareers`` or
    ``https://host/pt-BR/SantanderCareers``). Passing that straight to
    ``urljoin`` treats the site as a file and replaces it, producing
    ``https://host/job/...`` — a 404. Forcing the base to end in ``/``
    (the same treatment ``detail_base`` already had) keeps every
    segment, with or without locale.
    """
    base = str(site_config.get("detail_base") or site_config.get("url") or "").strip()
    return urljoin(base.rstrip("/") + "/", external.lstrip("/"))


def _location_key(value):
    text = unicodedata.normalize("NFD", value.casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch)).strip()


def _strict_brazil_location(key, tokens):
    # BRA- e ", BRA" são códigos, nunca prefixos de cidades como Bratislava.
    # A trailing country takes precedence over ambiguous city names.
    if re.search(r"\b(?:brasil|brazil|bra|br)$", key):
        return True
    if "," not in key and re.match(r"^(?:bra?|brasil|brazil)\s*-\s*\w", key):
        return True
    if key in {"brazil remote", "brasil remoto"}:
        return True
    # Sem país, exija o rótulo observado inteiro, com UF opcional.
    city = re.sub(r"(?:\s*[,/–—-]\s*|\s+)(?:sp|pr|ms|mg|go|sc)$", "", key)
    if not city or (city == "salto" and not key.endswith("sp")):
        return False
    return any(city == _location_key(token) for token in tokens)


def _matches_location_facet(site_config, key):
    # A faceta confirma vagas multilocalidade mesmo sem cidades na listagem.
    if re.fullmatch(r"\d+\s+(?:locations?|localizacoes|locais|ubicaciones)", key):
        return True
    if re.search(r"\b(?:brasil|brazil|bra)\b", key) or key.endswith(", br"):
        return True
    for prefix in site_config.get("location_facet_prefixes", []):
        start = _location_key(prefix)
        if key.startswith(start):
            city = key[len(start):].strip()
            if re.search(r"\b(?:belgium|belgica|belgique|el salvador|uruguay|uruguai)\b", city):
                return False
            # Verisure also emits city and state, e.g. BR - Joinville - SC.
            city = re.sub(
                r"\s+[-\u2013\u2014]\s+(?:ac|al|ap|am|ba|ce|df|es|go|ma|mt|ms|mg|pa|pb|pr|pe|pi|rj|rn|rs|ro|rr|sc|sp|se|to)$",
                "", city,
            )
            return bool(city) and not re.search(r"[,/|]|\s[-–—]\s", city)
    return False


def _matches_brazil(site_config, location):
    if site_config.get("brazil_facet"):
        return True
    excluded = site_config.get("exclude_location_tokens") or []
    if any(_location_key(token) in _location_key(location) for token in excluded):
        return False
    if site_config.get("_location_facet_applied"):
        return _matches_location_facet(site_config, _location_key(location))
    tokens = site_config.get("location_tokens") or []
    if site_config.get("strict_brazil_location"):
        return _strict_brazil_location(_location_key(location), tokens)
    if site_config.get("exact_location_tokens"):
        # Regional boards may repeat plant names in different countries.
        key = _location_key(location)
        return bool(re.search(r"(?:^|[,/|–—-]\s*)(?:brasil|brazil)$", key)) or any(
            key == _location_key(token) for token in tokens
        )
    return (bool(BRAZIL_WORDS.search(location)) or is_brazil_location(location)
            or any(token.casefold() in location.casefold() for token in tokens))


def _facet_values(values):
    """Yield facet value dicts, descending into nested hierarchy values."""
    for value in values or []:
        if not isinstance(value, dict):
            continue
        yield value
        yield from _facet_values(value.get("values"))


def _resolve_location_facet(site_config, payload):
    """Resolve ``locations`` facet ids for the configured BR prefixes.

    Verisure has no country facet; its location descriptors are prefixed
    by country/state (``BR -``, ``SP -``, ``DF -``), except Liège/Huy in
    Belgium, which also carry ``BR -`` and are excluded by name. The ids
    come from the CXS response itself, so no frozen id list lives in the
    seed. Returns {} when the board exposes no matching location facet.
    """
    prefixes = [str(p) for p in site_config.get("location_facet_prefixes") or []]
    if not prefixes:
        return {}
    excluded = [_location_key(t) for t in site_config.get("exclude_location_tokens") or []]
    for facet in _facet_values(payload.get("facets")):
        if not isinstance(facet, dict) or facet.get("facetParameter") != "locations":
            continue
        ids = []
        for value in _facet_values(facet.get("values")):
            descriptor = str(value.get("descriptor") or "").strip()
            facet_id = str(value.get("id") or "").strip()
            if not descriptor or not facet_id:
                continue
            if not any(descriptor.startswith(prefix) for prefix in prefixes):
                continue
            if any(token in _location_key(descriptor) for token in excluded):
                continue
            if facet_id not in ids:
                ids.append(facet_id)
        if ids:
            return {"locations": ids}
    return {}


def _fetch_site(name, config, site_config, rows, seen):
    """Collect one Workday site into ``rows``, deduping by native_id."""
    offset, limit, cap = 0, 20, 5000
    expected = None
    site_ids = set()
    applied_facets = site_config.get("brazil_facet", {})
    with _cluster_lock(site_config["host"]):
        while expected is None or offset < expected:
            payload = post_json(
                API.format(**site_config),
                {
                    "appliedFacets": applied_facets,
                    "limit": limit,
                    "offset": offset,
                    "searchText": site_config.get("search_text", ""),
                },
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=60,
                retries=4,
                backoff=3.0,
            )
            context = f"Workday/{name} offset={offset}"
            if not isinstance(payload, dict):
                raise RuntimeError(f"{context}: invalid CXS response")
            if offset == 0 and site_config.get("location_facet_prefixes") \
                    and not applied_facets:
                # First unfiltered page only resolves the BR location ids;
                # pagination restarts filtered, so multilocation postings
                # assigned to a BR location are collected too. No matching
                # facet is a board change: fail instead of scanning the
                # whole global board into the Brazilian index.
                applied_facets = _resolve_location_facet(site_config, payload)
                if not applied_facets:
                    raise RuntimeError(
                        f"Workday/{name} locations facet has no BR-prefixed values"
                    )
                site_config = {**site_config, "_location_facet_applied": True}
                continue
            # CXS can report zero on every page after the first. Only the
            # first page of the actual query establishes the raw site total.
            total = payload.get("total")
            if isinstance(total, str) and total.isdecimal():
                total = int(total)
            if type(total) is not int or total < 0:
                raise RuntimeError(f"{context}: invalid CXS total")
            if expected is None:
                expected = total
                if expected > cap:
                    raise RuntimeError(f"{context}: total {expected} exceeds cap {cap}")
            elif total not in (0, expected):
                raise RuntimeError(f"{context}: total changed from {expected} to {total}")
            postings = payload.get("jobPostings")
            if not isinstance(postings, list):
                raise RuntimeError(f"{context}: invalid jobPostings")
            page_size = min(limit, expected - offset)
            if len(postings) != page_size:
                raise RuntimeError(
                    f"{context}: expected {page_size} of {expected} postings, got {len(postings)}"
                )
            for item in postings:
                if not isinstance(item, dict):
                    raise RuntimeError(f"{context}: invalid posting")
                title = item.get("title")
                external = item.get("externalPath")
                if not isinstance(title, str) or not title.strip() or \
                        not isinstance(external, str) or not external.strip():
                    raise RuntimeError(f"{context}: invalid title or externalPath")
                title, external = title.strip(), external.strip()
                location = item.get("locationsText") or item.get("location") or ""
                if not isinstance(location, str):
                    raise RuntimeError(f"{context}: invalid location")
                location = location.strip()
                bullets = item.get("bulletFields")
                if bullets is not None and not isinstance(bullets, list):
                    raise RuntimeError(f"{context}: invalid bulletFields")
                identifier = (bullets and bullets[0]) or item.get("jobReqId") or external
                if type(identifier) not in (str, int):
                    raise RuntimeError(f"{context}: invalid posting ID")
                native_id = str(identifier).strip()
                # Count distinct postings before geography and cross-site dedup.
                if not native_id or native_id in site_ids:
                    raise RuntimeError(f"{context}: missing or duplicate posting ID")
                site_ids.add(native_id)
                if native_id in seen:
                    continue
                if not _matches_brazil(site_config, location):
                    continue
                seen.add(native_id)
                detail_url = _detail_url(site_config, external)
                rows.append(job(
                    name, native_id, title=title, company=config["company"],
                    url=detail_url,
                    work_model=work_model_label(raw=f"{title} {location}"),
                    city=location or "Brasil", country="BR", market="BR",
                    published_date=iso_date(item.get("postedOn") or item.get("postedDate")),
                    description=strip_html(item.get("description") or ""),
                ))
            offset += len(postings)
            if offset < expected and WORKDAY_PAGE_DELAY > 0:
                time.sleep(WORKDAY_PAGE_DELAY)


def fetch_tenant(name):
    """Collect the Brazilian postings of one configured Workday tenant.

    A tenant may group several sites (Brookfield); they are collected
    together and deduplicated by native_id. Tenants validated with only
    1-2 Brazilian vacancies are ``allow_empty`` in the seed: returning
    no Brazilian vacancy clears the source instead of failing it.
    """
    config = TENANTS[name]
    rows, seen = [], set()
    for site_config in config.get("sites") or [config]:
        _fetch_site(name, config, site_config, rows, seen)
    if not rows and not config.get("allow_empty"):
        raise RuntimeError(f"Workday/{name} returned no Brazilian vacancies")
    return rows


def fetch_all_tenants(tenants=None):
    """Collect every tenant in parallel; isolate and record failures.

    The pipeline already collects one source per tenant in parallel;
    this aggregator collects the whole seed at once (bounded workers,
    per-cluster locks still serialize tenants sharing a Workday shard)
    without one dead tenant dropping the others.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    names = list((tenants or TENANTS).keys())
    rows, failures, empty = [], [], 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_tenant, name): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                found = future.result()
            except Exception as error:  # noqa: BLE001 - isolate per tenant
                failures.append({"board": name, "error": str(error)[:300]})
                print(f"[workday:{name}] FAILED {str(error)[:180]}")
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
        f"[workday] tenants: {LAST_CATALOG_STATS['boards_ok']} ok, "
        f"{len(failures)} failed, {empty} empty (of {len(names)} tenants)"
    )
    return rows


def _fetcher(name):
    def fetch():
        return fetch_tenant(name)

    fetch.__name__ = fetch.__qualname__ = f"fetch_{name}"
    fetch.__doc__ = f"Collect {TENANTS[name]['company']} vacancies from Workday."
    return fetch


FETCHERS = {name: _fetcher(name) for name in TENANTS}
TARGETS = tuple(FETCHERS.items())
