# -*- coding: utf-8 -*-
"""Structured public career feeds for Sankhya, Mindsight and Senior Sistemas."""
import html
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

from . import _detail_cache as detail_cache
from ._common import iso_date, job, work_model_label
from ._http import get_text, post_json


SANKHYA = "https://oportunidades.mindsight.com.br/sankhya"
SENIOR = "https://vemprasenior.portaldetalentos.senior.com.br/jobs"
SENIOR_API = (
    "https://platform.senior.com.br/t/senior.com.br/bridge/1.0/"
    "anonymous/rest/hcm/careersmanagercandidate/queries/searchVacancies"
)
SENIOR_DETAIL_API = (
    "https://platform.senior.com.br/t/senior.com.br/bridge/1.0/"
    "anonymous/rest/hcm/careersmanagercandidate/queries/findVacancyById"
)
NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>([\s\S]*?)</script>', re.I
)
LEVEL_RE = re.compile(r"\b(j[uú]nior|pleno|s[eê]nior|especialista|trainee|lead)\b", re.I)
NO_INFORMATION = {
    "",
    "-",
    "n/a",
    "na",
    "não informado",
    "nao informado",
    "not informed",
    "not specified",
    "não especificado",
    "nao especificado",
}


def _levels(title):
    return list(dict.fromkeys(match.group(1).title() for match in LEVEL_RE.finditer(title or "")))


def _senior_values(value):
    if isinstance(value, (list, tuple)):
        return list(value)
    return [] if value in (None, "") else [value]


def _senior_has_information(value):
    return str(value or "").strip().casefold() not in NO_INFORMATION


def _senior_work_model(value):
    """Return the site's canonical modality, defaulting unknown Senior data to on-site."""
    for raw in _senior_values(value):
        text = str(raw or "").strip()
        key = text.upper().replace("-", "_").replace(" ", "_")
        if key in {"IN_PERSON", "INPERSON", "ON_SITE", "ONSITE", "PRESENCIAL"}:
            return "on-site"
        model = work_model_label(raw=text)
        if model:
            return model
    return "on-site"


def _senior_contract_types(value):
    """Normalize Senior's hiring regime and use CLT when it is not supplied."""
    contract_map = {
        "CLT": "CLT",
        "EFFECTIVE_CLT": "CLT",
        "CONTRACTOR": "PJ",
        "PJ": "PJ",
        "INTERNSHIP": "Estágio",
        "ESTAGIO": "Estágio",
        "TEMPORARY": "Temporário",
        "TEMPORARIO": "Temporário",
    }
    result = []
    for raw in _senior_values(value):
        text = str(raw or "").strip()
        if not _senior_has_information(text):
            continue
        key = text.upper().replace("-", "_").replace(" ", "_")
        label = contract_map.get(key, text)
        if label not in result:
            result.append(label)
    return result or ["CLT"]


def _senior_experience(value, title):
    """Prefer the detail page's experience values, retaining title-based levels as fallback."""
    result = []
    for raw in _senior_values(value):
        text = str(raw or "").strip()
        if _senior_has_information(text) and text not in result:
            result.append(text)
    return result or _levels(title)


def _senior_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {"1", "true", "yes", "sim"}


def _sankhya_rows(source="sankhya", base_url=SANKHYA, company="Sankhya",
                  allow_empty=False):
    # Mindsight chooses the locale through Accept-Language. Supplying it is
    # important: a bare urllib request can be redirected back to /sankhya and
    # never receive the Next.js data payload.
    markup = get_text(
        base_url,
        headers={
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            "User-Agent": "Mozilla/5.0 (compatible; todas-as-vagas/1.0)",
        },
        timeout=45,
        retries=3,
    )
    match = NEXT_DATA_RE.search(markup)
    if not match:
        raise RuntimeError("Mindsight did not expose its public vacancy data")
    try:
        payload = json.loads(html.unescape(match.group(1)))
    except (TypeError, ValueError) as error:
        raise RuntimeError("Mindsight exposed invalid public vacancy JSON") from error
    entries = ((payload.get("props") or {}).get("pageProps") or {}).get("publicJobPostings")
    if not isinstance(entries, list):
        # Payload ausente/inesperado é falha de formato, nunca vazio válido.
        raise RuntimeError(f"{company} public feed returned no active vacancy cards")
    if not entries:
        if allow_empty:
            return []
        raise RuntimeError(f"{company} public feed returned no active vacancy cards")

    model_map = {"REMOTE": "remote", "HYBRID": "hybrid", "IN_PERSON": "on-site"}
    hire_map = {
        "EFFECTIVE_CLT": "CLT",
        "CONTRACTOR": "PJ",
        "INTERNSHIP": "Estágio",
        "TEMPORARY": "Temporário",
    }
    rows, seen = [], set()
    for data in entries:
        if not isinstance(data, dict):
            continue
        native_id = str(data.get("id") or "").strip()
        title = str(data.get("name") or "").strip()
        if not native_id or not title or native_id in seen:
            continue
        seen.add(native_id)
        model = str(data.get("work_model") or "").upper()
        hire_model = str(data.get("hire_model") or "").upper()
        row = job(
            source, native_id, title=title, company=company,
            url=urljoin(base_url + "/", native_id),
            work_model=model_map.get(model, work_model_label(raw=model)),
            city=str(data.get("city") or "Brasil").strip(),
            state=str(data.get("state") or "").strip(), country="BR", market="BR",
            published_date=iso_date(data.get("external_publication_start_at") or data.get("created_at")),
            expires_date=iso_date(data.get("external_publication_end_at")),
            levels=_levels(title), categories=[f"Carreiras {company}"],
            contract_types=[hire_map.get(hire_model, hire_model.title())] if hire_model else [],
        )
        for key, target in (("start_salary_range", "salary_min"), ("end_salary_range", "salary_max")):
            try:
                if data.get(key) not in (None, ""):
                    row[target] = float(data[key])
                    row["salary_currency"] = "BRL"
            except (TypeError, ValueError):
                pass
        rows.append(row)
    if not rows:
        raise RuntimeError(f"{company} public feed contained no recognizable vacancy records")
    return rows


def fetch_sankhya():
    return _sankhya_rows()


def _senior_page(page, size=100):
    return post_json(
        SENIOR_API,
        {"page": page, "size": size, "filter": {}, "match": {}},
        headers={"Accept": "application/json;seniorx.version=2"},
        timeout=45,
        retries=3,
    )


def _senior_detail(native_id):
    return post_json(
        SENIOR_DETAIL_API,
        {"id": native_id},
        headers={"Accept": "application/json;seniorx.version=2"},
        timeout=45,
        retries=3,
    )


def _senior_detail_vacancy(native_id):
    payload = _senior_detail(native_id)
    vacancy = payload.get("vacancy") if isinstance(payload, dict) else None
    return vacancy if isinstance(vacancy, dict) else {}


# Only these detail fields feed the catalogue row; none of them is free text.
SENIOR_DETAIL_FIELDS = ("localization", "jobModel", "experience", "hiringRegime", "pcd")


def _senior_detail_fields(native_id):
    """Detail fields of one vacancy, reused from a recent run while still fresh."""
    cached = detail_cache.get("senior", native_id)
    if cached is not None:
        return cached
    vacancy = _senior_detail_vacancy(native_id)
    fields = {key: vacancy[key] for key in SENIOR_DETAIL_FIELDS if key in vacancy}
    if fields:
        detail_cache.put("senior", native_id, fields)
    return fields


def _senior_rows():
    first = _senior_page(0)
    total_pages = int(first.get("totalPages") or 1)
    if total_pages > 100:
        raise RuntimeError(f"Senior API returned an unexpected page count: {total_pages}")
    payloads = [first]
    # The public catalogue currently spans a few dozen pages.  Fetch those
    # independent pages in a small bounded pool; sequential requests can take
    # several minutes and make the whole update look stalled.
    with ThreadPoolExecutor(max_workers=min(6, max(1, total_pages - 1))) as pool:
        futures = [pool.submit(_senior_page, page) for page in range(1, total_pages)]
        for future in futures:
            payloads.append(future.result())

    catalogue, seen = [], set()
    for payload in payloads:
        for item in payload.get("contents") or []:
            vacancy = item.get("vacancy") if isinstance(item, dict) else None
            company = item.get("company") if isinstance(item, dict) else None
            vacancy = vacancy if isinstance(vacancy, dict) else {}
            company = company if isinstance(company, dict) else {}
            native_id = str(vacancy.get("id") or "").strip()
            title = str(vacancy.get("title") or "").strip()
            if not native_id or not title or native_id in seen:
                continue
            seen.add(native_id)
            catalogue.append((native_id, title, vacancy, company))

    if not catalogue:
        raise RuntimeError("Senior public API returned no active vacancy records")

    # The search endpoint intentionally returns only card fields.  The public
    # detail endpoint is what exposes hiringRegime, the definitive jobModel,
    # experience and PCD flag shown on the Senior page.  Vacancies seen in a
    # recent run reuse those fields from the detail cache instead of a request.
    details = {}
    with ThreadPoolExecutor(max_workers=min(6, len(catalogue))) as pool:
        futures = {
            native_id: pool.submit(_senior_detail_fields, native_id)
            for native_id, _title, _vacancy, _company in catalogue
        }
        for native_id, future in futures.items():
            try:
                details[native_id] = future.result()
            except Exception:
                # Keep the card if an individual detail request is temporarily
                # unavailable; the normalization below still applies the
                # requested safe defaults.
                details[native_id] = {}

    rows = []
    for native_id, title, vacancy, company in catalogue:
        detail = details.get(native_id) or {}
        localization = detail.get("localization") or vacancy.get("localization") or {}
        localization = localization if isinstance(localization, dict) else {}
        publication = vacancy.get("publication") or {}
        publication = publication if isinstance(publication, dict) else {}
        models = detail.get("jobModel") or vacancy.get("jobModel") or []
        experience = detail.get("experience")
        country = str(localization.get("country") or "Brasil").strip()
        country_code = "BR" if country.casefold() in {"brasil", "brazil", "br"} else country
        company_name = str(company.get("name") or "Senior Sistemas").strip()
        rows.append(job(
            "senior", native_id, title=title, company=company_name,
            url=f"https://www.portaldetalentos.senior.com.br/vacancy/{native_id}",
            work_model=_senior_work_model(models),
            city=str(localization.get("city") or "Brasil").strip(),
            state=str(localization.get("province") or "").strip(),
            # The Senior catalogue marks some Brazilian vacancies as
            # "global"; this feed is classified as Brazil in this portal.
            country=country_code, market="BR",
            published_date=iso_date(publication.get("startDate")),
            expires_date=iso_date(publication.get("endDate")),
            levels=_senior_experience(experience, title),
            categories=[str(company.get("sector") or "").strip()] if company.get("sector") else ["Portal de Talentos Senior"],
            contract_types=_senior_contract_types(detail.get("hiringRegime")),
            pcd=_senior_bool(detail.get("pcd")),
        ))
    return rows


def fetch_senior():
    return _senior_rows()

MINDSIGHT_BASE = "https://oportunidades.mindsight.com.br"
# Board catalogs are fetched in parallel with a bounded pool when collecting
# every board at once: with well over a hundred boards, fetching them one
# by one would hold up every board behind a single slow one. The pipeline
# registry keeps one source per board, so per-source isolation/preservation
# there is unchanged.
CATALOG_MAX_WORKERS = max(1, min(16, int(os.environ.get("MINDSIGHT_CATALOG_WORKERS", "5"))))
SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "mindsight_boards_seed.json"


def _fetch_mindsight_board(slug, company, allow_empty=False):
    return _sankhya_rows(
        source=slug,
        base_url=f"{MINDSIGHT_BASE}/{slug}",
        company=company,
        allow_empty=allow_empty,
    )


# Fallback used only if the external seed is missing or invalid: the 19
# boards known before the 2026-12-11 enumeration (azify paused on purpose
# in pipeline.PAUSED_SOURCES; fiotec may legitimately be empty).
FALLBACK_BOARDS = (
    ("azify", "Azify"),
    ("pontotel", "Pontotel"),
    ("grupolev", "Grupo Lev"),
    ("fiotec", "Fiotec"),
    ("pessoaepessoa", "Pessoa e Pessoa"),
    ("grupokothe", "Grupo Kothe"),
    ("jb3investimentos", "JB3 Investimentos"),
    ("osklen", "Osklen"),
    ("somosglobal", "Somos Global"),
    ("revemar", "Revemar"),
    ("insper", "Insper"),
    ("guaranamineiro", "Guaraná Mineiro"),
    ("overlabs", "Overlabs"),
    ("sicoobcocred", "Sicoob Cocred"),
    ("liquidz", "Liquidz"),
    ("btcreditos", "BT Créditos"),
    ("glcapital", "GL Capital"),
    ("grupoamigao", "Grupo Amigão"),
    ("true", "True"),
)


def _load_boards():
    """Load boards from the external seed, falling back to the original 19.

    Seed format (jobs-dashboard/data/mindsight_boards_seed.json), mirroring
    totvs_boards_seed.json: {"schema_version": 1, "boards": [{"board": slug,
    "company": name, "paused": true only for azify, "allow_empty": true
    for boards validated live empty (fiotec, overlabs)}, ...]}. Extra
    seed fields (jobs_at_discovery,
    validated_on, company_confirmed) are audit metadata and are ignored
    here. Adding a board is now a one-place edit (the seed):
    MINDSIGHT_TARGETS and the registry derive from it, instead of the old
    two-place edit (MINDSIGHT_BOARDS + requested_portals_29082026).
    Sankhya stays a separate source outside this seed.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        boards = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("board") or "").strip()
            company = str(entry.get("company") or "").strip() or slug
            if not slug or slug in boards:
                continue
            config = {"company": company}
            if entry.get("paused"):
                config["paused"] = True
            if entry.get("allow_empty"):
                config["allow_empty"] = True
            boards[slug] = config
        if boards:
            # azify stays paused even if a future seed edit drops the flag:
            # reactivating it is an explicit operational decision.
            if "azify" in boards:
                boards["azify"]["paused"] = True
            if "fiotec" in boards:
                boards["fiotec"]["allow_empty"] = True
            if "overlabs" in boards:
                boards["overlabs"]["allow_empty"] = True
            return boards
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    boards = {}
    for slug, company in FALLBACK_BOARDS:
        config = {"company": company}
        if slug == "azify":
            config["paused"] = True
        if slug in {"fiotec", "overlabs"}:
            config["allow_empty"] = True
        boards[slug] = config
    return boards


MINDSIGHT_BOARD_CONFIGS = _load_boards()
MINDSIGHT_BOARDS = tuple(
    (slug, config["company"]) for slug, config in MINDSIGHT_BOARD_CONFIGS.items()
)

# Per-board failures/stats from the most recent fetch_all_mindsight_boards(),
# for inspection by the pipeline/tests. A failed board is isolated (it does
# not drop the others) but is always recorded here and printed.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


def _make_mindsight_fetcher(slug, company, allow_empty=False):
    def _fetch():
        return _fetch_mindsight_board(slug, company, allow_empty=allow_empty)

    _fetch.__name__ = f"fetch_{slug}"
    _fetch.__qualname__ = _fetch.__name__
    return _fetch


MINDSIGHT_FETCHERS = {
    slug: _make_mindsight_fetcher(
        slug, company,
        allow_empty=bool(MINDSIGHT_BOARD_CONFIGS[slug].get("allow_empty")),
    )
    for slug, company in MINDSIGHT_BOARDS
}
MINDSIGHT_TARGETS = tuple(
    (slug, MINDSIGHT_FETCHERS[slug]) for slug, _company in MINDSIGHT_BOARDS
)
# Boards actually collected: every seed board except paused ones (azify).
# The registry derives from this, so a new seed board is collected without
# a second edit in requested_portals_29082026.
MINDSIGHT_ACTIVE_TARGETS = tuple(
    (slug, fetcher)
    for slug, fetcher in MINDSIGHT_TARGETS
    if not MINDSIGHT_BOARD_CONFIGS[slug].get("paused")
)

for _slug, _fetcher in MINDSIGHT_FETCHERS.items():
    globals()[f"fetch_{_slug}"] = _fetcher


def fetch_all_mindsight_boards(boards=None):
    """Collect every active board in parallel, isolating per-board failures.

    Paused boards (azify) are skipped, never reactivated here. The registry
    keeps one source per board (pipeline isolation and
    last-valid-snapshot preservation per source are unchanged); this
    aggregator is the bounded-parallel path for collecting the whole seed
    at once. Row format/source names are identical to the per-board
    fetchers. An allow-empty board (fiotec) returning no rows is recorded
    as empty, not as a failure.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    configs = MINDSIGHT_BOARD_CONFIGS if boards is None else boards
    active = {
        slug: config for slug, config in configs.items() if not config.get("paused")
    }
    rows, failures, boards_ok, boards_empty = [], [], 0, 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {
            pool.submit(
                _fetch_mindsight_board, slug, config["company"],
                allow_empty=bool(config.get("allow_empty")),
            ): slug
            for slug, config in active.items()
        }
        for future in as_completed(futures):
            slug = futures[future]
            try:
                board_rows = future.result()
            except Exception as error:  # noqa: BLE001 - isolated per board, recorded below
                failures.append(
                    {"board": slug, "error": f"{type(error).__name__}: {error}"[:200]}
                )
                continue
            boards_ok += 1
            if not board_rows:
                boards_empty += 1
            rows.extend(board_rows)
    failures.sort(key=lambda failure: failure["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": len(active),
        "boards_ok": boards_ok,
        "boards_failed": len(failures),
        "boards_empty": boards_empty,
        "catalog_jobs": len(rows),
    }
    print(
        f"    [mindsight] catalogs: {boards_ok} ok, {len(failures)} failed, "
        f"{boards_empty} empty (of {len(active)} boards)"
    )
    for failure in failures:
        print(f"    [mindsight:{failure['board']}] FAILED {failure['error'][:120]}")
    return rows
