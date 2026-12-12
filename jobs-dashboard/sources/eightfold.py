# -*- coding: utf-8 -*-
"""Public Eightfold career-site collectors.

Cada empresa é um tenant na seed externa
``jobs-dashboard/data/eightfold_boards_seed.json`` (Vale + 22 tenants
coletáveis validados na enumeração de 2026-12-12, 585 vagas BR novas;
``citi`` e ``mercadolibre`` ficam fora por já serem coletados). A seed
registra tenant, domínio da empresa e qual das duas APIs públicas o
tenant responde: ``apply`` (``/api/apply/v2/jobs``, a API original da
Vale) ou ``pcsx`` (``/api/pcsx/search``, maioria dos tenants; a outra
API retorna HTTP 403). Para incluir uma empresa nova, acrescente um
board na seed (``board``, ``source``, ``tenant``, ``domain``, ``api``,
``company`` e, quando necessário, ``allow_empty``); ``TARGETS`` gera as
fontes do registro. ``FALLBACK_TENANTS`` guarda a Vale para o caso de a
seed sumir.

A coleta diária filtra Brasil no servidor (``location=Brazil`` nas duas
APIs), pagina até o ``count`` reportado (teto de 10 posições por página
nas duas APIs), deduplica por id da vaga e confere o texto de
localização como segunda barreira — sem descarte silencioso: formato de
localização não reconhecido é mantido (o filtro do servidor é a
evidência primária) e contado em ``LAST_LOCATION_STATS``; só localização
explicitamente estrangeira é descartada, também contada e impressa. Se
um tenant responder 403 na API da
seed, a outra API é tentada uma vez e a troca é registrada em
``LAST_API_FALLBACKS``, em vez de falhar em silêncio.
"""
import json
import os
import re
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

from ._common import BRAZIL_WORDS, is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import get_json


VALE_API = "https://vale.eightfold.ai/api/apply/v2/jobs"
VALE_DOMAIN = "vale.com"
VALE_LOCATION = "Brazil"
VALE_ORIGIN = "https://vale.eightfold.ai"
PAGE_SIZE = 10  # Both public endpoints cap responses at ten positions.
MAX_POSITIONS = 5000
APIS = ("apply", "pcsx")

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "eightfold_boards_seed.json"
CATALOG_MAX_WORKERS = max(
    1, min(16, int(os.environ.get("EIGHTFOLD_CATALOG_WORKERS", "4")))
)

# Fallback usado só se a seed externa estiver ausente/inválida/vazia.
FALLBACK_TENANTS = {
    "vale": {
        "tenant": "vale",
        "domain": VALE_DOMAIN,
        "api": "apply",
        "company": "Vale",
        "allow_empty": False,
    },
}


def _load_tenants():
    """Load tenants from the external seed, keyed by source name.

    Extra seed fields (jobs_at_discovery, validated_on, source_note and
    the excluded/pending lists) are audit metadata from discovery and
    are ignored here. Tenants validated with only 1-2 Brazilian
    vacancies carry ``allow_empty`` so a week with no Brazilian vacancy
    clears the source instead of failing it.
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
            domain = str(entry.get("domain") or "").strip()
            api = str(entry.get("api") or "").strip()
            company = str(entry.get("company") or "").strip()
            if not board or board in seen_tenants or source in tenants:
                continue
            if not source or not tenant or not domain or not company:
                continue
            if api not in APIS:
                continue
            seen_tenants.add(board)
            tenants[source] = {
                "tenant": tenant,
                "domain": domain,
                "api": api,
                "company": company,
                "allow_empty": bool(entry.get("allow_empty")),
            }
        if not tenants:
            raise ValueError("empty seed")
        return tenants
    except (OSError, ValueError, TypeError, AttributeError):
        return {name: dict(config) for name, config in FALLBACK_TENANTS.items()}


TENANTS = _load_tenants()

# Per-tenant failures/stats from the most recent fetch_all_tenants(),
# plus every API switch a 403 forced during collection.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}
LAST_API_FALLBACKS = []
# Per-source location classification from the most recent collection:
# {"unrecognized_location": n, "discarded_foreign_location": n}. A
# position is never dropped silently: an unrecognized location format
# is kept (the server-side location=Brazil filter is the primary
# evidence) and counted here; only an explicitly foreign location is
# discarded, and that discard is counted and printed as well.
LAST_LOCATION_STATS = {}
_LOCATION_STATS_LOCK = threading.Lock()


def _page_url(config, api, start):
    tenant = config["tenant"]
    if api == "pcsx":
        query = urlencode({
            "domain": config["domain"],
            "query": "",
            "location": VALE_LOCATION,
            "start": start,
            "num": PAGE_SIZE,
        })
        return f"https://{tenant}.eightfold.ai/api/pcsx/search?{query}"
    query = urlencode({
        "domain": config["domain"],
        "location": VALE_LOCATION,
        "start": start,
        "limit": PAGE_SIZE,
    })
    return f"https://{tenant}.eightfold.ai/api/apply/v2/jobs?{query}"


def _location_text(value):
    if isinstance(value, dict):
        return ", ".join(
            str(value.get(key) or "").strip()
            for key in ("city", "state", "country", "name")
            if str(value.get(key) or "").strip()
        )
    if isinstance(value, (list, tuple, set)):
        return ", ".join(
            text for item in value if (text := _location_text(item))
        )
    return str(value or "").strip()


def _location_values(position):
    values = []
    for key in ("standardizedLocations", "locations"):
        raw = position.get(key) or []
        if not isinstance(raw, (list, tuple)):
            raw = [raw]
        values.extend(_location_text(value) for value in raw)
    values = [value for value in values if value]
    if not values:
        broad = _location_text(position.get("location"))
        values = [broad] if broad else []
    return values


def _is_brazil_value(value):
    text = str(value or "").strip()
    if not text:
        return False
    if text.casefold() in {"brazil", "brasil", "br"}:
        return True
    if re.search(r",\s*BR$", text) or re.search(r"\b(?:brazil|brasil)\b", text, re.I):
        return True
    return bool(is_brazil_location(text) or BRAZIL_WORDS.search(text))


# Explicit foreign markers: a standardized ", XX" country code other
# than BR, or a country name spelled out. Anything else that is not
# recognized as Brazilian is "unrecognized", not foreign: the tenant
# may use a format this collector has never seen (a city, a region, a
# site name), and dropping it would silently lose a Brazilian vacancy
# that the server-side location=Brazil filter already vouched for.
_FOREIGN_COUNTRY_NAMES = re.compile(
    r"\b(?:united states|usa|canada|mexico|argentina|chile|colombia|"
    r"peru|uruguay|paraguay|bolivia|ecuador|venezuela|spain|portugal|"
    r"france|germany|italy|netherlands|ireland|united kingdom|"
    r"england|scotland|wales|india|china|japan|australia|"
    r"south africa|poland|romania|hungary|czech|slovakia|"
    r"philippines|singapore|malaysia|indonesia|thailand|vietnam|"
    r"south korea|korea|israel|turkey|egypt|morocco|nigeria|kenya)\b",
    re.I,
)


def _is_foreign_value(value):
    text = str(value or "").strip()
    if not text or _is_brazil_value(text):
        return False
    match = re.search(r",\s*([A-Z]{2})$", text)
    if match and match.group(1) != "BR":
        return True
    return bool(_FOREIGN_COUNTRY_NAMES.search(text))


def _location_classification(position):
    """Classify a position as "brazil", "foreign" or "unrecognized".

    ``location=Brazil`` already filters on the server, so the text is
    only a secondary check: a Brazilian value (including a city named
    without the country, e.g. "São Paulo") confirms it; an explicitly
    foreign value on every location contradicts the server filter;
    anything else — an unknown format, a site name, no location text
    at all — is unrecognized and must be kept, never silently dropped.
    """
    values = _location_values(position)
    if any(_is_brazil_value(value) for value in values):
        return "brazil"
    if values and all(_is_foreign_value(value) for value in values):
        return "foreign"
    return "unrecognized"


def _is_brazil_position(position):
    """Secondary Brazil check: drop only explicitly foreign positions."""
    return _location_classification(position) != "foreign"


def _position_location(position):
    """Prefer a specific Brazilian city over the broad country label."""
    values = _location_values(position)
    brazilian = [value for value in values if _is_brazil_value(value)]
    if brazilian:
        values = brazilian

    specific = [
        value for value in values
        if value.casefold() not in {"brazil", "brasil", "br"}
    ]
    return next(
        (
            value for value in specific
            if len([part for part in value.split(",") if part.strip()]) >= 3
        ),
        None,
    ) or next((value for value in specific if "," in value), None) or (
        specific[0] if specific else (values[0] if values else "")
    )


def _split_job_location(value):
    parts = [part.strip() for part in str(value or "").split(",") if part.strip()]
    if len(parts) >= 3:
        city = parts[0]
        state = ", ".join(parts[1:-1])
        state = re.sub(r"^(?:state|province) of\s+", "", state, flags=re.I)
        if len(state) <= 3:
            state = state.upper()
        return city, state
    if len(parts) == 2 and parts[-1].casefold() in {"brazil", "brasil", "br"}:
        return "", parts[0]
    if len(parts) == 2:
        return parts[0], parts[1].upper() if len(parts[1]) <= 3 else parts[1]
    return (parts[0], "") if parts else ("", "")


def _position_url(position, native_id, config):
    origin = f"https://{config['tenant']}.eightfold.ai"
    candidate = str(
        position.get("canonicalPositionUrl") or position.get("positionUrl") or ""
    ).strip()
    url = urljoin(f"{origin}/", candidate)
    parsed = urlsplit(url)
    if (
        parsed.scheme == "https"
        and parsed.netloc.casefold() == f"{config['tenant']}.eightfold.ai"
        and parsed.path.startswith("/careers/job/")
    ):
        return f"{origin}{parsed.path}"
    return f"{origin}/careers/job/{native_id}"


def _normalize_position(position, source="vale", config=None):
    """Map a public Eightfold position into the shared vacancy schema.

    Handles both API shapes: ``apply`` (``posting_name``,
    ``work_location_option``, ``t_create``, ``job_description``,
    ``canonicalPositionUrl``) and ``pcsx`` (``name``,
    ``workLocationOption``, ``postedTs``/``creationTs``,
    ``positionUrl``, ``standardizedLocations``, no description).
    """
    if not isinstance(position, dict):
        return None
    config = config or FALLBACK_TENANTS["vale"]

    native_id = str(
        position.get("id")
        or position.get("ats_job_id")
        or position.get("atsJobId")
        or ""
    ).strip()
    title = str(position.get("posting_name") or position.get("name") or "").strip()
    if not native_id or not title:
        return None
    if not _is_brazil_position(position):
        return None

    location = _position_location(position)
    city, state = _split_job_location(location)

    categories = list(dict.fromkeys(
        str(value).strip()
        for value in (position.get("department"), position.get("business_unit"))
        if str(value or "").strip()
    ))
    return job(
        source,
        native_id,
        title=title,
        company=config["company"],
        url=_position_url(position, native_id, config),
        work_model=work_model_label(
            raw=" ".join((
                str(
                    position.get("work_location_option")
                    or position.get("workLocationOption")
                    or ""
                ),
                str(
                    position.get("location_flexibility")
                    or position.get("locationFlexibility")
                    or ""
                ),
            ))
        ),
        city=city,
        state=state,
        country="BR",
        market="BR",
        published_date=iso_date(
            position.get("t_create")
            or position.get("postedTs")
            or position.get("creationTs")
        ),
        description=strip_html(str(position.get("job_description") or ""), limit=12000),
        categories=categories,
    )


def _fetch_api(name, config, api):
    """Fetch every Brazil-filtered position of one tenant via one API.

    Both endpoints return ten entries per request and report the total
    count. A short/repeated page before that count is reached is
    treated as an incomplete source failure so a partial catalogue is
    never presented as a successful refresh. HTTP 429 is retried with
    backoff by ``get_json`` (honouring ``Retry-After``).
    """
    rows = []
    seen = set()
    expected_count = None
    offset = 0
    location_stats = {
        "unrecognized_location": 0,
        "discarded_foreign_location": 0,
    }

    while expected_count is None or offset < expected_count:
        if offset >= MAX_POSITIONS:
            if expected_count and expected_count > MAX_POSITIONS:
                raise RuntimeError(
                    f"{config['company']} reports {expected_count} positions, "
                    f"above the safe limit of {MAX_POSITIONS}"
                )
            break

        payload = get_json(
            _page_url(config, api, offset), timeout=40, retries=4, backoff=3.0
        )
        if not isinstance(payload, dict):
            raise RuntimeError(
                f"{config['company']} Eightfold returned an unexpected payload"
            )
        if api == "pcsx":
            data = payload.get("data")
            if not isinstance(data, dict):
                raise RuntimeError(
                    f"{config['company']} Eightfold response has no data object"
                )
            positions = data.get("positions")
            raw_count = data.get("count")
        else:
            positions = payload.get("positions")
            raw_count = payload.get("count")
        if not isinstance(positions, list):
            raise RuntimeError(
                f"{config['company']} Eightfold response has no positions list"
            )

        try:
            count = int(raw_count)
        except (TypeError, ValueError) as error:
            raise RuntimeError(
                f"{config['company']} Eightfold returned an invalid count"
            ) from error
        if count < 0 or (count == 0 and positions):
            raise RuntimeError(
                f"{config['company']} Eightfold returned an inconsistent count"
            )
        if expected_count is None:
            expected_count = count
            if expected_count > MAX_POSITIONS:
                raise RuntimeError(
                    f"{config['company']} reports {expected_count} positions, "
                    f"above the safe limit of {MAX_POSITIONS}"
                )
        elif count != expected_count:
            raise RuntimeError(
                f"{config['company']} Eightfold result count changed "
                "during pagination"
            )

        if not positions:
            if offset < expected_count:
                raise RuntimeError(
                    f"{config['company']} Eightfold pagination ended before "
                    "its reported count"
                )
            break

        page_ids = [
            str(
                item.get("id")
                or item.get("ats_job_id")
                or item.get("atsJobId")
                or ""
            ).strip()
            for item in positions
            if isinstance(item, dict)
        ]
        new_ids = {identifier for identifier in page_ids if identifier} - seen
        if not new_ids:
            raise RuntimeError(
                f"{config['company']} Eightfold pagination returned no "
                "new positions"
            )

        for position in positions:
            if not isinstance(position, dict):
                continue
            identifier = str(
                position.get("id")
                or position.get("ats_job_id")
                or position.get("atsJobId")
                or ""
            ).strip()
            if not identifier or identifier in seen:
                continue
            seen.add(identifier)
            classification = _location_classification(position)
            if classification == "foreign":
                # Explicitly foreign despite the server-side Brazil
                # filter: discarded, but counted and printed below —
                # never a silent drop behind a successful collection.
                location_stats["discarded_foreign_location"] += 1
                continue
            if classification == "unrecognized":
                # Unknown location format: kept, because the
                # server-side location=Brazil filter is the primary
                # evidence; counted so the format can be recognized
                # in a later revision instead of losing the vacancy.
                location_stats["unrecognized_location"] += 1
            row = _normalize_position(position, source=name, config=config)
            if row:
                rows.append(row)

        returned = len(positions)
        if returned < PAGE_SIZE and offset + returned < expected_count:
            raise RuntimeError(
                f"{config['company']} Eightfold returned an incomplete "
                "pagination page"
            )
        offset += returned

    if expected_count and len(seen) < expected_count:
        raise RuntimeError(
            f"{config['company']} Eightfold returned {len(seen)} distinct "
            f"positions out of {expected_count} reported"
        )
    with _LOCATION_STATS_LOCK:
        LAST_LOCATION_STATS[name] = dict(location_stats)
    if any(location_stats.values()):
        print(
            f"[eightfold:{name}] locations: "
            f"{location_stats['unrecognized_location']} unrecognized "
            f"(kept), {location_stats['discarded_foreign_location']} "
            f"explicitly foreign (discarded)"
        )
    return rows


def fetch_tenant(name):
    """Collect the Brazilian postings of one configured Eightfold tenant.

    Uses the API recorded in the seed; an HTTP 403 (the tenant switched
    API flavour) retries once through the other API and records the
    switch in ``LAST_API_FALLBACKS``. Tenants validated with only 1-2
    Brazilian vacancies are ``allow_empty`` in the seed: returning no
    Brazilian vacancy clears the source instead of failing it.
    """
    config = TENANTS[name]
    api = config["api"]
    try:
        rows = _fetch_api(name, config, api)
    except urllib.error.HTTPError as error:
        if error.code != 403:
            raise
        other = "pcsx" if api == "apply" else "apply"
        rows = _fetch_api(name, config, other)
        LAST_API_FALLBACKS.append(
            {"board": name, "from_api": api, "to_api": other}
        )
        print(f"[eightfold:{name}] API {api} returned 403; collected via {other}")
    if not rows and not config.get("allow_empty"):
        raise RuntimeError(
            f"{config['company']} Eightfold returned no public Brazil vacancies"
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
    rows, failures, empty = [], [], 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_tenant, name): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                found = future.result()
            except Exception as error:  # noqa: BLE001 - isolate per tenant
                failures.append({"board": name, "error": str(error)[:300]})
                print(f"[eightfold:{name}] FAILED {str(error)[:180]}")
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
        f"[eightfold] tenants: {LAST_CATALOG_STATS['boards_ok']} ok, "
        f"{len(failures)} failed, {empty} empty (of {len(names)} tenants); "
        f"locations: {location_totals['unrecognized_location']} "
        f"unrecognized (kept), "
        f"{location_totals['discarded_foreign_location']} explicitly "
        f"foreign (discarded)"
    )
    return rows


def _fetcher(name):
    def fetch():
        return fetch_tenant(name)

    fetch.__name__ = fetch.__qualname__ = f"fetch_{name.replace('-', '_')}"
    fetch.__doc__ = f"Collect {TENANTS[name]['company']} vacancies from Eightfold."
    return fetch


FETCHERS = {name: _fetcher(name) for name in TENANTS}
TARGETS = tuple(FETCHERS.items())

# Generated fetch_<source> attributes (fetch_vale, fetch_arcadis, ...),
# so a new company is one seed entry, not a hand-written fetcher.
for _name, _fetch in FETCHERS.items():
    globals()[_fetch.__name__] = _fetch
del _name, _fetch
