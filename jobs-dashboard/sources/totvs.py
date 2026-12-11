# -*- coding: utf-8 -*-
"""Public career portals hosted on the TOTVS Atração de Talentos platform.

The main Vem Pra TOTVS catalog and the requested customer career pages share
the same public card/detail markup. Individual customer pages can be retired
without affecting the remaining companies or the regular portal update.
"""
import concurrent.futures
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

from . import _detail_cache as detail_cache
from ._common import job, strip_html, work_model_label
from ._http import get_text


BASE_URL = "https://atracaodetalentos.totvs.app"
MIN_EXPECTED_TOTVS_JOBS = 20
MAX_WORKERS = max(1, int(os.environ.get("TOTVS_WORKERS", "10")))
# Catalog pages are fetched in parallel too: with hundreds of boards, fetching
# them one by one (45s timeout, 3 retries each) would hold up every board
# behind a single slow one. Bounded so the platform is not hammered.
CATALOG_MAX_WORKERS = max(1, min(32, int(os.environ.get("TOTVS_CATALOG_WORKERS", "10"))))
SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "totvs_boards_seed.json"

# Fallback used only if the external seed is missing or invalid. The first
# entry is the primary, official TOTVS board; the remaining pages were
# explicitly requested and are retried on every general update.
FALLBACK_BOARDS = {
    "vempratotvs": {"company": "TOTVS", "catalog": "extended", "required": True},
    "universoecommerce": {"company": "Universo E-commerce", "catalog": "extended"},
    "vidya": {"company": "Vidya", "catalog": "extended"},
    "grupobridger": {"company": "Grupo Bridger", "catalog": "extended"},
    "vagasolor": {"company": "Solor Tecnologia", "catalog": "extended"},
    "cesed": {"company": "CESED", "catalog": "extended"},
    "oncomed": {"company": "Oncomed", "catalog": "extended"},
    "bramoffshore": {"company": "Bram Offshore", "catalog": "extended"},
    "vagashtri": {"company": "HTRI", "catalog": "extended"},
    "trabalhenagnatus": {"company": "Gnatus", "catalog": "extended"},
    "einscricao": {"company": "eInscrição", "catalog": "extended"},
    "afin": {"company": "AFIN Assessoria Fiscal e Contábil", "catalog": "extended"},
    "vempratechfin": {"company": "Techfin", "catalog": "extended"},
    "estuda": {"company": "Estuda", "catalog": "extended"},
    "om30": {"company": "OM30", "catalog": "extended"},
    "vagaconfidencialbrasil": {"company": "Empresa confidencial", "catalog": "extended"},
    "facapartedogrupoconsulth": {"company": "Grupo Consulth", "catalog": "extended"},
    "concremat": {"company": "Concremat", "catalog": "extended"},
    "vagasavaeducacao": {"company": "AVA Educação", "catalog": "extended"},
    "selbetti": {"company": "Selbetti", "catalog": "extended"},
    "netratecnologia": {"company": "Netra Tecnologia", "catalog": "extended"},
    "vagasecomex": {"company": "eCOMEX", "catalog": "extended"},
}


def _load_boards():
    """Load boards from the external seed, falling back to the original 22.

    Seed format (jobs-dashboard/data/totvs_boards_seed.json), mirroring
    greenhouse_br_companies.json: {"schema_version": 1, "boards": [
    {"board": slug, "company": name, "catalog": "extended",
     "required": true only for the primary board}, ...]}.
    Extra seed fields (board_title, jobs_at_discovery) are audit metadata
    from discovery and are ignored here.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        boards = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("board") or "").strip()
            company = str(entry.get("company") or "").strip()
            if not slug or not company or slug in boards:
                continue
            config = {"company": company, "catalog": entry.get("catalog") or "extended"}
            if entry.get("required"):
                config["required"] = True
            boards[slug] = config
        if not boards:
            return dict(FALLBACK_BOARDS)
        # The primary board must always be present and required, even if a
        # future seed edit drops it.
        primary = boards.get("vempratotvs")
        if primary is None:
            boards = {"vempratotvs": dict(FALLBACK_BOARDS["vempratotvs"]), **boards}
        else:
            primary["required"] = True
        return boards
    except (OSError, ValueError, TypeError, AttributeError):
        return dict(FALLBACK_BOARDS)


BOARDS = _load_boards()

# Per-board catalog failures/stats from the most recent fetch(), for
# inspection by the pipeline/tests. A failed non-required board is isolated
# (it does not drop the others) but is always recorded here and printed.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


class CatalogParser(HTMLParser):
    """Read only public job cards from one configured TOTVS board."""

    def __init__(self, board, company):
        super().__init__(convert_charrefs=True)
        self.board = board
        self.company = company
        self.rows = []
        self.item = None
        self.depth = 0
        self.in_job_link = False
        self.link_parts = []
        self.job_url_re = re.compile(
            rf"^https://atracaodetalentos\.totvs\.app/{re.escape(board)}/(\d+)/[^/?#]+/?$",
            re.I,
        )

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = values.get("class", "")
        if tag == "div" and self.item is None and "index__job-opportunities__grid__item" in classes:
            self.item = values
            self.depth = 1
            self.in_job_link = False
            self.link_parts = []
            return
        if self.item is None:
            return
        if tag == "div":
            self.depth += 1
        elif tag == "a" and values.get("data-cy") == "job-opportunity-link":
            href = urljoin(BASE_URL, values.get("href", ""))
            if self.job_url_re.match(href):
                self.item["job_url"] = href
                self.item["link_title"] = values.get("data-title", "")
                self.in_job_link = True

    def handle_endtag(self, tag):
        if self.item is None:
            return
        if tag == "a":
            self.in_job_link = False
        elif tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self._finish_item()

    def handle_data(self, data):
        if self.in_job_link and data.strip():
            self.link_parts.append(data.strip())

    def _finish_item(self):
        href = self.item.get("job_url", "")
        match = self.job_url_re.match(href)
        title = self.item.get("data-title") or self.item.get("link_title") or " ".join(self.link_parts)
        if match and title.strip():
            remote = self.item.get("data-hide-location", "").lower() == "true"
            city = "" if remote else self.item.get("data-city-name", "").strip()
            state = "" if remote else self.item.get("data-state-small-name", "").strip().upper()
            self.rows.append(
                job(
                    "totvs",
                    f"{self.board}:{match.group(1)}",
                    title=title.strip(),
                    company=self.company,
                    url=href,
                    work_model=work_model_label(
                        remote_flag=True if remote else None,
                        raw=title,
                    ),
                    city=city,
                    state=state,
                    country="BR",
                    market="BR",
                    pcd="pcd" in title.lower() or "pessoa com defici" in title.lower(),
                )
            )
        self.item = None
        self.depth = 0
        self.in_job_link = False
        self.link_parts = []


def _tag_text(markup, attribute_pattern):
    match = re.search(
        rf"<(?:p|div)\b(?=[^>]*{attribute_pattern})[^>]*>(.*?)</(?:p|div)>",
        markup or "",
        re.I | re.S,
    )
    return strip_html(match.group(1)) if match else ""


def _contracts(regime):
    values = []
    patterns = (
        ("CLT", r"\bclt\b"),
        ("PJ", r"\bpj\b|pessoa jur[ií]dica"),
        ("Cooperado", r"cooperad"),
        ("Freelancer", r"freelanc"),
        ("Temporário", r"tempor[aá]ri"),
        ("Estágio", r"est[aá]gio"),
        ("Aprendiz", r"aprendiz"),
    )
    for label, pattern in patterns:
        if re.search(pattern, regime or "", re.I):
            values.append(label)
    return values


def parse_detail(markup):
    subtitle = _tag_text(markup, r'class=["\'][^"\']*job-opportunity__subtitle[^"\']*["\']')
    regime = _tag_text(markup, r'data-cy=["\']mobile-regime["\']')
    work_model = work_model_label(raw=subtitle)
    city = state = ""
    for part in [value.strip() for value in subtitle.split("|")]:
        match = re.match(r"^(.+?)\s*-\s*([A-Z]{2})$", part)
        if match:
            city, state = match.group(1).strip(), match.group(2)
            break
    return {
        "work_model": work_model,
        "city": city,
        "state": state,
        "contract_types": _contracts(regime),
    }


def _enrich(row):
    native_id = str(row.get("native_id") or "").strip()
    cached = detail_cache.get("totvs", native_id) if native_id else None
    if cached is not None:
        details = cached
    else:
        try:
            details = parse_detail(get_text(row["url"], timeout=25, retries=2))
        except Exception:
            return row, False
        if native_id and (
            details["work_model"] or details["city"] or details["contract_types"]
        ):
            detail_cache.put("totvs", native_id, details)
    if details.get("work_model"):
        row["work_model"] = details["work_model"]
    if details.get("city"):
        row["city"] = details["city"]
        row["state"] = details.get("state", "")
    if details.get("contract_types"):
        row["contract_types"] = list(details["contract_types"])
    return row, bool(
        details.get("work_model") or details.get("city") or details.get("contract_types")
    )


def _catalog_url(board, config):
    suffix = config.get("catalog")
    return f"{BASE_URL}/{board}/{suffix}" if suffix else f"{BASE_URL}/{board}/"


def _fetch_board(board, config):
    parser = CatalogParser(board, config["company"])
    parser.feed(get_text(_catalog_url(board, config), timeout=45, retries=3))
    return parser.rows


def fetch():
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    boards = _load_boards()
    rows = []
    primary_rows = None
    failures = []
    empty_boards = []
    boards_ok = 0
    required_error = None

    with concurrent.futures.ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as executor:
        futures = {
            executor.submit(_fetch_board, board, config): (board, config)
            for board, config in boards.items()
        }
        for future in concurrent.futures.as_completed(futures):
            board, config = futures[future]
            try:
                board_rows = future.result()
            except Exception as error:  # isolated per board, recorded below
                failures.append(
                    {"board": board, "error": f"{type(error).__name__}: {error}"[:200]}
                )
                if config.get("required"):
                    required_error = error
                    for pending in futures:
                        pending.cancel()
                continue

            boards_ok += 1
            if config.get("required"):
                primary_rows = board_rows
            elif not board_rows:
                empty_boards.append(board)
            rows.extend(board_rows)

    failures.sort(key=lambda failure: failure["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": len(boards),
        "boards_ok": boards_ok,
        "boards_failed": len(failures),
        "boards_empty": len(empty_boards),
        "catalog_jobs": len(rows),
    }
    print(
        f"    [totvs] catalogs: {boards_ok} ok, {len(failures)} failed, "
        f"{len(empty_boards)} empty (of {len(boards)} boards)"
    )
    for failure in failures:
        print(f"    [totvs:{failure['board']}] FAILED {failure['error'][:120]}")

    if required_error is not None:
        raise RuntimeError(f"TOTVS primary catalog failed: {required_error}") from required_error

    if primary_rows is None or len(primary_rows) < MIN_EXPECTED_TOTVS_JOBS:
        count = len(primary_rows or [])
        raise RuntimeError(
            f"TOTVS returned only {count} official job links; refusing a partial primary catalog"
        )

    enriched = []
    details_ok = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(_enrich, row) for row in rows]
        for future in concurrent.futures.as_completed(futures):
            row, parsed = future.result()
            enriched.append(row)
            details_ok += int(parsed)

    if not details_ok:
        raise RuntimeError("TOTVS job details did not expose location, modality or contract type")

    return sorted(enriched, key=lambda row: (row["company"].casefold(), row["native_id"]))
