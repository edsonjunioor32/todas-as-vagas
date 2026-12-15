# -*- coding: utf-8 -*-
"""Public Trakstar Hire feeds: Sensedia (fonte própria) + coletor genérico.

A Sensedia segue na fonte própria ``sensedia`` (``fetch`` abaixo). O
coletor genérico lê a seed externa
``jobs-dashboard/data/trakstar_boards_seed.json`` (7 tenants com vaga BR
recente validados ao vivo em 2026-12-15; 22 feeds BR abandonados de
2014-2018 ficam fora) e gera uma fonte por tenant em ``TARGETS``.
``sensedia`` é recusada mesmo se entrar na seed por engano, para não
duplicar a fonte própria. ``FALLBACK_TENANTS`` guarda os mesmos 7
tenants para o caso de a seed sumir, de modo que o registro não
encolha em silêncio.

O feed RSS público ``{tenant}.hire.trakstar.com/jobfeeds/{tenant}`` é
uniforme e não pagina (traz todas as vagas do tenant de uma vez; teto
de segurança registrado em ``LAST_TRUNCATIONS`` falha a fonte em vez
de publicar parcial como sucesso). O filtro Brasil é no cliente e
checa os três campos de localização (cidade/estado/país): há vaga BR
com país vazio e "Brazil - Remote"/"Brasil" no campo cidade.
Localização desconhecida é mantida e contada em
``LAST_LOCATION_STATS``; só estrangeiro explícito (país preenchido e
não-BR) é descartado, também contado e impresso. HTTP 429 é retentado
com backoff por ``get_text``. Tenants validados com só 1 vaga BR são
``allow_empty``: zerar limpa a fonte em vez de falhá-la. Falha de um
tenant não derruba os demais (``fetch_all_tenants`` isola e registra).
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from ._common import is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import get_text


FEED_URL = "https://sensedia.hire.trakstar.com/jobfeeds/sensedia"
CAREERS_URL = "https://sensedia.hire.trakstar.com/"
COMPANY = "Sensedia"

TITLE_NAMES = {"title", "jobtitle", "positiontitle"}
LINK_NAMES = {"link", "url", "hostedurl", "applyurl", "applicationurl"}
ID_NAMES = {"guid", "id", "jobid", "openingid", "reference"}
DESCRIPTION_NAMES = {"description", "summary", "content", "encoded"}
LOCATION_NAMES = {"location", "joblocation", "locationname", "citystatecountry"}
CITY_NAMES = {"city", "locality", "addresslocality", "locationcity"}
STATE_NAMES = {"state", "region", "addressregion", "province", "locationstate"}
COUNTRY_NAMES = {"country", "countrycode", "addresscountry", "locationcountry"}
REMOTE_NAMES = {"remote", "isremote", "allowsremote", "joblocationtype", "workmode"}
CONTRACT_NAMES = {"employmenttype", "positiontype", "jobtype", "contracttype"}
CATEGORY_NAMES = {"category", "department", "team", "function"}
LEVEL_PATTERN = re.compile(
    r"\b(junior|jr\.?|pleno|mid[- ]?level|senior|sr\.?|lead|principal|"
    r"especialista|coordenador|gerente|manager|director)\b",
    re.I,
)
PCD_PATTERN = re.compile(r"\bpcd\b|pessoas?\s+com\s+defici", re.I)
BRAZIL_STATES = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())


def _local_name(tag):
    return str(tag or "").rsplit("}", 1)[-1].casefold().replace("-", "").replace("_", "")


def _node_text(node):
    return " ".join(" ".join(node.itertext()).split()).strip()


def _first(item, names):
    wanted = {_local_name(name) for name in names}
    for node in item.iter():
        if node is item or _local_name(node.tag) not in wanted:
            continue
        value = _node_text(node)
        if value:
            return value
    return ""


def _all(item, names):
    wanted = {_local_name(name) for name in names}
    values = []
    for node in item.iter():
        if node is item or _local_name(node.tag) not in wanted:
            continue
        value = _node_text(node)
        if value and value not in values:
            values.append(value)
    return values


def _link(item):
    wanted = {_local_name(name) for name in LINK_NAMES}
    for node in item.iter():
        if node is item or _local_name(node.tag) not in wanted:
            continue
        value = _node_text(node) or str(node.attrib.get("href") or "").strip()
        if value.startswith(("http://", "https://")):
            return value
    return ""


def _parse_date(value):
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return parsedate_to_datetime(text).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        return iso_date(text)


def _location(item, description):
    city = _first(item, CITY_NAMES)
    state = _first(item, STATE_NAMES)
    country = _first(item, COUNTRY_NAMES)
    raw = _first(item, LOCATION_NAMES)
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not city and parts:
        city = parts[0]
    state_suffix = len(parts) == 2 and parts[1].upper() in BRAZIL_STATES
    if not state and state_suffix:
        state = parts[1]
    if not state and len(parts) >= 3:
        state = parts[-2]
    if not country and len(parts) >= 2 and not state_suffix:
        country = parts[-1]
    if not country and is_brazil_location(" ".join((raw, description))):
        country = "BR"
    return city, state, country, raw


def _work_model(item, title, raw_location, description):
    remote_value = _first(item, REMOTE_NAMES).casefold()
    if remote_value in {"true", "yes", "sim", "1", "remote", "remoto", "fully remote"}:
        return "remote"
    return work_model_label(raw=" ".join((title, raw_location, description, remote_value)))


def _items(payload):
    root = ET.fromstring(payload)
    return [
        node
        for node in root.iter()
        if _local_name(node.tag) in {"item", "job", "opening", "position"}
    ]


def fetch():
    payload = get_text(
        FEED_URL,
        headers={"Accept": "application/rss+xml, application/xml, text/xml"},
        timeout=45,
        retries=3,
    )
    rows = []
    seen = set()
    for item in _items(payload):
        title = _first(item, TITLE_NAMES)
        url = _link(item)
        if not title or not url or url in seen:
            continue
        seen.add(url)
        description = strip_html(_first(item, DESCRIPTION_NAMES))
        city, state, country, raw_location = _location(item, description)
        published = _parse_date(
            _first(item, {"pubdate", "published", "dateposted", "created", "updated"})
        )
        categories = _all(item, CATEGORY_NAMES)
        contracts = _all(item, CONTRACT_NAMES)
        levels = []
        level_match = LEVEL_PATTERN.search(title)
        if level_match:
            levels.append(level_match.group(1))
        native_id = _first(item, ID_NAMES) or url
        rows.append(
            job(
                "sensedia",
                native_id,
                title=title,
                company=COMPANY,
                url=url,
                work_model=_work_model(item, title, raw_location, description),
                city=city or "Brasil",
                state=state,
                country=country or "BR",
                market="BR",
                published_date=published,
                description=description,
                skills=[],
                levels=levels,
                categories=categories,
                contract_types=contracts,
                pcd=bool(PCD_PATTERN.search(" ".join((title, description)))),
            )
        )
    if not rows:
        raise RuntimeError("Sensedia Trakstar feed returned no recognizable vacancies")
    return rows

# ---------------------------------------------------------------------------
# Coletor genérico (seed externa, uma fonte por tenant)
# ---------------------------------------------------------------------------

SEED_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "trakstar_boards_seed.json"
)
# Tenants com coletor próprio nunca entram na seed genérica.
EXCLUDED_TENANTS = frozenset({"sensedia"})
MAX_ITEMS = 5000
CATALOG_MAX_WORKERS = 4

FALLBACK_TENANTS = (
    {"source": "brcondos", "tenant": "brcondos", "company": "BRCondos"},
    {"source": "inevent", "tenant": "ineventapp", "company": "InEvent"},
    {"source": "cheesecakelabs", "tenant": "cheesecakelabs",
     "company": "Cheesecake Labs"},
    {"source": "allianceit", "tenant": "allianceit65001",
     "company": "AllianceIT"},
    {"source": "zeitview", "tenant": "zeitview", "company": "Zeitview",
     "allow_empty": True},
    {"source": "vida-shoes", "tenant": "vidagroup",
     "company": "Vida Shoes International", "allow_empty": True},
    {"source": "edclub", "tenant": "edclubinc", "company": "EDCLUB",
     "allow_empty": True},
)

# Per-source location classification from the most recent collection:
# {"unrecognized_location": n, "discarded_foreign_location": n,
#  "invalid_items": n}. Unknown location is kept and counted; only an
# explicitly foreign country is discarded, counted and printed.
LAST_LOCATION_STATS = {}
_LOCATION_STATS_LOCK = threading.Lock()
LAST_TRUNCATIONS = []
_TRUNCATIONS_LOCK = threading.Lock()
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


def _record_truncation(kind, detail):
    entry = {"kind": kind, "detail": detail}
    with _TRUNCATIONS_LOCK:
        LAST_TRUNCATIONS.append(entry)
    print(f"::warning::[trakstar] truncamento {kind}: {detail}")


def _normalize_board(board):
    if not isinstance(board, dict):
        return None
    source = str(board.get("source") or "").strip()
    tenant = str(board.get("tenant") or "").strip().casefold()
    company = str(board.get("company") or "").strip()
    if not source or not tenant or not company:
        return None
    if tenant in EXCLUDED_TENANTS:
        print(
            f"::warning::[trakstar] tenant {tenant!r} recusado na seed "
            "genérica (fonte própria existente)"
        )
        return None
    return {
        "source": source,
        "tenant": tenant,
        "company": company,
        "allow_empty": bool(board.get("allow_empty")),
    }


def _load_tenants(seed_path=None):
    path = Path(seed_path) if seed_path else SEED_PATH
    boards = None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        boards = data.get("boards") if isinstance(data, dict) else None
    except (OSError, ValueError) as error:
        print(f"::warning::[trakstar] seed ilegível ({error}); usando fallback")
    tenants = {}
    for board in boards or []:
        config = _normalize_board(board)
        if config and config["source"] not in tenants:
            tenants[config["source"]] = config
    if not tenants:
        for board in FALLBACK_TENANTS:
            config = _normalize_board(board)
            tenants[config["source"]] = config
    return tenants


TENANTS = _load_tenants()


def _location_classification(city, state, country):
    """Classify as "brazil", "foreign" or "unrecognized".

    A country takes precedence over city and state. There are BR
    vacancies with an empty country and "Brazil - Remote" in the city.
    Only an explicitly filled non-BR country is
    foreign; anything else (empty fields, generic "Remote") is
    unrecognized and must be kept, never silently dropped.
    """
    country_text = str(country or "").strip()
    if country_text.casefold() in {"br", "brazil", "brasil"}:
        return "brazil"
    if country_text:
        return "foreign"
    if is_brazil_location(" ".join((city or "", state or ""))):
        return "brazil"
    return "unrecognized"


def _display_city(city, classification):
    text = str(city or "").strip()
    if classification == "brazil" and is_brazil_location(text) and (
        "remote" in text.casefold() or "remoto" in text.casefold()
    ):
        return "Brasil"
    return text


def _tenant_rows(config, payload):
    root = ET.fromstring(payload)
    channels = [node for node in root if _local_name(node.tag) == "channel"]
    if _local_name(root.tag) != "rss" or len(channels) != 1:
        raise RuntimeError("Trakstar feed has an invalid RSS structure")
    if any(_local_name(node.tag) in {"error", "errors"} for node in channels[0].iter()):
        raise RuntimeError("Trakstar feed contains an error response")
    items = [node for node in channels[0] if _local_name(node.tag) == "item"]
    if not items:
        raise RuntimeError("Trakstar feed has no items; empty feed format not verified")
    if len(items) > MAX_ITEMS:
        _record_truncation(
            "safety_cap",
            f"{config['source']}: feed com {len(items)} itens acima do "
            f"teto de segurança {MAX_ITEMS}",
        )
        raise RuntimeError(
            f"{config['company']} Trakstar feed exceeds safety cap "
            f"({len(items)} > {MAX_ITEMS}); refusing partial catalogue"
        )
    rows = []
    seen = set()
    stats = {
        "unrecognized_location": 0,
        "discarded_foreign_location": 0,
        "invalid_items": 0,
    }
    expected_host = f"{config['tenant']}.hire.trakstar.com"
    for item in items:
        title = _first(item, TITLE_NAMES)
        url = _link(item)
        try:
            parsed_url = urlsplit(url)
            valid_url = (parsed_url.scheme in {"http", "https"}
                         and parsed_url.hostname == expected_host
                         and parsed_url.username is None
                         and parsed_url.password is None
                         and parsed_url.port in (None, 80, 443))
        except ValueError:
            valid_url = False
        if not title or not url or not valid_url:
            stats["invalid_items"] += 1
            continue
        if url in seen:
            continue
        seen.add(url)
        description = strip_html(_first(item, DESCRIPTION_NAMES))
        city, state, country, raw_location = _location(item, "")
        classification = _location_classification(city, state, country)
        if classification == "foreign":
            stats["discarded_foreign_location"] += 1
            continue
        if classification == "unrecognized":
            stats["unrecognized_location"] += 1
        published = _parse_date(
            _first(item, {"pubdate", "published", "dateposted", "created", "updated"})
        )
        expires = _parse_date(_first(item, {"closedte", "closingdate", "expires"}))
        categories = _all(item, CATEGORY_NAMES)
        contracts = _all(item, CONTRACT_NAMES)
        levels = []
        level_match = LEVEL_PATTERN.search(title)
        if level_match:
            levels.append(level_match.group(1))
        native_id = _first(item, ID_NAMES) or url
        rows.append(
            job(
                config["source"],
                native_id,
                title=title,
                company=config["company"],
                url=url,
                work_model=_work_model(item, title, raw_location, description),
                city=_display_city(city, classification),
                state=state,
                country="BR" if classification == "brazil" else "",
                market="BR",
                published_date=published,
                expires_date=expires,
                description=description,
                skills=[],
                levels=levels,
                categories=categories,
                contract_types=contracts,
                pcd=bool(PCD_PATTERN.search(" ".join((title, description)))),
            )
        )
    with _LOCATION_STATS_LOCK:
        LAST_LOCATION_STATS[config["source"]] = dict(stats)
    if any(stats.values()):
        print(
            f"[trakstar:{config['source']}] localização: "
            f"{stats['unrecognized_location']} desconhecida (mantida), "
            f"{stats['discarded_foreign_location']} estrangeira explícita "
            f"(descartada), {stats['invalid_items']} item(ns) inválido(s)"
        )
    if stats["invalid_items"]:
        raise RuntimeError(
            f"{config['company']} Trakstar feed contains "
            f"{stats['invalid_items']} invalid items; refusing partial catalogue"
        )
    return rows


def fetch_tenant(name):
    config = TENANTS[name]
    payload = get_text(
        f"https://{config['tenant']}.hire.trakstar.com/jobfeeds/{config['tenant']}",
        headers={"Accept": "application/rss+xml, application/xml, text/xml"},
        timeout=45,
        retries=3,
    )
    rows = _tenant_rows(config, payload)
    if not rows and not config.get("allow_empty"):
        raise RuntimeError(
            f"{config['company']} Trakstar feed returned no Brazilian vacancies"
        )
    return rows


def fetch_all_tenants(tenants=None):
    """Collect every tenant with isolated, recorded failures."""
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    names = list(tenants or TENANTS)
    rows = []
    failures = []
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_tenant, name): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                rows.extend(future.result())
            except Exception as error:  # noqa: BLE001 - isolation boundary
                failures.append({"source": name, "error": str(error)[:180]})
                print(f"[trakstar:{name}] FAILED {str(error)[:180]}")
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_ok": len(names) - len(failures),
        "boards_failed": len(failures),
        "rows": len(rows),
    }
    print(
        f"[trakstar] tenants: {LAST_CATALOG_STATS['boards_ok']} ok, "
        f"{len(failures)} falha(s) isolada(s), {len(rows)} vagas"
    )
    return rows


def _make_fetcher(name):
    def fetch_tenant_source():
        return fetch_tenant(name)

    fetch_tenant_source.__name__ = f"fetch_{name.replace('-', '_')}"
    return fetch_tenant_source


FETCHERS = {name: _make_fetcher(name) for name in TENANTS}
TARGETS = tuple(FETCHERS.items())
