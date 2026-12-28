# -*- coding: utf-8 -*-
"""Coletor genérico Pandapé (boards públicos ``{slug}.pandape.infojobs.com.br``).

Enumeração de 2026-12-15: 3.687 boards de clientes vivos validados ao
vivo (seed externa ``pandape_boards_seed.json``; seed não é censo).
``{slug}.pandape.catho.com.br`` é o MESMO board — um domínio só.
Slugs internos/demo são recusados mesmo se entrarem na seed, e aliases
duplicados (mesmo título de board, mesmo total e mesma vaga de exemplo
na enumeração) ficam registrados como ``alias_of`` e fora da coleta.

FATIADO: a coleta geral já leva ~1h e board grande tem 400+ páginas
(20 vagas/página). A fatia 1 ativa só boards com até
``PANDAPE_MAX_BOARD_JOBS`` vagas na descoberta (padrão 50: 2.903 boards,
~39 mil vagas, ~3,7 mil páginas). Os 4 boards legados são coletados
separadamente (minsait/positivosmais/elis/metalfrio), sem esse teto.
Boards acima do teto ficam na seed como pendentes de fatia seguinte e
são contados/impressos a cada execução — nunca silenciosos. Há
orçamento de tempo (``PANDAPE_TIME_BUDGET_SECONDS``, padrão 1500) e de
páginas (``PANDAPE_MAX_PAGES``, padrão 4500) por execução, com
paralelismo baixo entre boards (``PANDAPE_WORKERS``, padrão 4, teto 8)
e backoff em HTTP 429 via ``get_text``. Qualquer falha ou esgotamento
do orçamento faz a fonte agregada falhar, evitando publicar parcial. Truncamento
(cards únicos < total declarado) falha o board, nunca é silencioso.

Migração dos 4 legados: as vagas deles mantêm ``source`` e
``native_id`` históricos (ex.: ``minsait`` + ID do ``/Detail/``), então
IDs e histórico não quebram; cada legado mantém sua fonte independente.
Vagas novas usam
``source="pandape"`` e ``native_id="{slug}:{detail_id}"``.

Filtro Brasil no cliente pela localização do card: UF brasileira
válida ou Brasil explícito mantém; país estrangeiro explícito ou
sufixo não-UF descarta e conta; localização desconhecida mantém e
conta (``LAST_LOCATION_STATS``). Board pequeno/vazio na descoberta
(<=2 vagas, incluindo os 52 vazios) é ``allow_empty``: zerar não
falha o board. Nomes ``company`` são o título do board, não nome
normalizado confirmado. Sobreposição com InfoJobs (mesmo grupo) NÃO
foi medida: a deduplicação entre fontes existente só sinaliza, e o
ganho líquido só será medido na primeira coleta real.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urljoin

from snapshot_contract import local_today

from ._common import is_brazil_location, job, strip_html, work_model_label
from ._http import get_text

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "pandape_boards_seed.json"
REFUSED_SLUGS = frozenset({
    "pandapeexecutiv", "infojobs-carreiras", "infojobs",
    "pandapefit", "rennerteste",
})
LEGACY_SOURCES = {
    "minsaitbrasil": "minsait",
    "positivosmais": "positivosmais",
    "elisbrasil": "elis",
    "metalfriosolutions": "metalfrio",
}
PAGE_SIZE = 20
BRAZIL_STATES = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
FOREIGN_RE = re.compile(
    r"\b(argentina|chile|col[oô]mbia|m[eé]xico|peru|portugal|espanha|"
    r"estados unidos|uruguai|paraguai|bol[ií]via|equador|venezuela)\b", re.I)
CARD_RE = re.compile(
    r'<a[^>]+class="card card-vacancy[^"]*"[^>]+href="(/Detail/(\d+))"[^>]*>(.*?)</a>',
    re.I | re.S)
TOTAL_RE = re.compile(r'"subTotal"\s*:\s*(\d+)')
TOTAL_ELEMENT_RE = re.compile(r'<span\b[^>]*\bid\s*=\s*["\']subTotal["\'][^>]*>\s*(\d[\d.]*)\s*</span\s*>', re.I)
TOTAL_TEXT_RE = re.compile(r"(\d[\d.]*)\s+Vagas de Emprego", re.I)
LOCATION_RE = re.compile(r"^(.+?)\s+-\s*([A-Za-z]{2})$")
MONTHS = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
          "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}

LAST_LOCATION_STATS = {"brazil": 0, "unknown": 0, "foreign_discarded": 0}
LAST_RUN_STATS = {}
_LOCK = threading.Lock()


def _env_int(name, default, minimum=1, maximum=None):
    try:
        value = int(os.environ.get(name, "") or default)
    except ValueError:
        value = default
    value = max(minimum, value)
    return min(value, maximum) if maximum else value


def _load_boards():
    boards = {}
    try:
        payload = json.loads(SEED_PATH.read_text(encoding="utf-8"))
        rows = payload.get("boards") or []
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Pandapé: seed inválida ou indisponível: {error}") from error
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Pandapé: seed sem boards válidos")
    for row in rows:
        slug, company, jobs, allow_empty, alias_of, legacy = (list(row) + [""] * 6)[:6]
        slug = str(slug).strip().casefold()
        if not slug or slug in REFUSED_SLUGS:
            continue
        boards[slug] = {
            "slug": slug, "company": str(company).strip() or slug,
            "jobs_at_discovery": int(jobs or 0),
            "allow_empty": bool(allow_empty),
            "alias_of": str(alias_of or ""),
            "legacy_source": str(legacy or LEGACY_SOURCES.get(slug, "")),
        }
    if not boards:
        raise RuntimeError("Pandapé: seed sem boards válidos")
    return boards


try:
    BOARDS = _load_boards()
    _SEED_ERROR = None
except (RuntimeError, ValueError, TypeError, AttributeError) as error:
    # Não impedir o carregamento das outras fontes do registro.
    BOARDS = {}
    _SEED_ERROR = error


def max_board_jobs():
    return _env_int("PANDAPE_MAX_BOARD_JOBS", 50)


def active_boards(cap=None):
    cap = max_board_jobs() if cap is None else cap
    return {slug: b for slug, b in BOARDS.items()
            if not b["alias_of"] and (b["legacy_source"] or b["jobs_at_discovery"] <= cap)}


def pending_boards(cap=None):
    cap = max_board_jobs() if cap is None else cap
    return {slug: b for slug, b in BOARDS.items()
            if not b["alias_of"] and not b["legacy_source"]
            and b["jobs_at_discovery"] > cap}


def _card_value(block, icon):
    match = re.search(rf"{icon}.*?</div>\s*([^<]+)", block, re.I | re.S)
    return strip_html(html.unescape(match.group(1))) if match else ""


def _parse_date(text):
    """Interpreta dia/mês no ano corrente local, sem atribuir ano anterior.

    O significado de vacancy-date (publicação ou atualização) não foi
    confirmado; o ano também não vem no card e é apenas uma aproximação.
    Datas que seriam futuras ficam vazias por serem ambíguas.
    """
    match = re.search(r"(\d{1,2})\s+([a-zç]{3})", str(text or "").lower())
    if not match or match.group(2) not in MONTHS:
        return ""
    from datetime import date
    today = local_today()
    month = MONTHS[match.group(2)]
    try:
        candidate = date(today.year, month, int(match.group(1)))
        return candidate.isoformat() if candidate <= today else ""
    except ValueError:
        return ""


def classify_location(location):
    """Return (kind, city, state): kind in brazil/unknown/foreign."""
    text = re.sub(r"\s+", " ", str(location or "")).strip()
    if not text:
        return "unknown", "", ""
    if FOREIGN_RE.search(text):
        return "foreign", text, ""
    match = LOCATION_RE.match(text)
    if match:
        city, suffix = match.group(1).strip(), match.group(2).upper()
        if suffix in BRAZIL_STATES:
            return "brazil", city, suffix
        return "foreign", city, suffix
    if is_brazil_location(text):
        return "brazil", text, ""
    return "unknown", text, ""


def parse_page(page, board, seen_ids=None):
    """Parse one board page; return (rows, total_or_None, stats)."""
    base = f"https://{board['slug']}.pandape.infojobs.com.br/"
    total_match = TOTAL_ELEMENT_RE.search(page) or TOTAL_RE.search(page) or TOTAL_TEXT_RE.search(page)
    total = int(total_match.group(1).replace(".", "")) if total_match else None
    rows, stats = [], {"brazil": 0, "unknown": 0, "foreign_discarded": 0}
    for path, detail_id, block in CARD_RE.findall(page):
        title_match = re.search(r'<h3[^>]+title="([^"]+)"', block, re.I)
        title = strip_html(html.unescape(title_match.group(1))) if title_match else ""
        if not title:
            continue
        if seen_ids is not None:
            if detail_id in seen_ids:
                continue
            seen_ids.add(detail_id)
        location = _card_value(block, "icon-location-pin-1")
        kind, city, state = classify_location(location)
        if kind == "foreign":
            stats["foreign_discarded"] += 1
            continue
        stats[kind] += 1
        legacy = board["legacy_source"]
        rows.append(job(
            legacy or "pandape",
            detail_id if legacy else f"{board['slug']}:{detail_id}",
            title=title, company=board["company"],
            url=urljoin(base, path),
            work_model=work_model_label(raw=_card_value(block, "icon-buildings")),
            city=city or "Brasil", state=state, country="BR", market="BR",
            published_date=_parse_date(
                (re.search(r"vacancy-date[^>]*>([^<]+)", block, re.I) or [None, ""])[1]),
            contract_types=[c] if (c := _card_value(block, "icon-sheet")) else [],
            categories=[board["company"]],
            pcd=bool(re.search(r"\bpcd\b|pessoa com deficiência", title, re.I)),
        ))
    return rows, total, stats


class _Budget:
    def __init__(self, deadline, max_pages):
        self.deadline, self.max_pages, self.pages = deadline, max_pages, 0

    def claim_page(self):
        with _LOCK:
            if time.monotonic() >= self.deadline or self.pages >= self.max_pages:
                return False
            self.pages += 1
            return True


def fetch_board(slug, budget=None, cap=None, board=None):
    board = board if board is not None else BOARDS[slug]
    if slug in REFUSED_SLUGS or board["alias_of"]:
        raise ValueError(f"Pandapé board recusado: {slug}")
    cap = max_board_jobs() if cap is None else cap
    base = f"https://{slug}.pandape.infojobs.com.br/"
    budget = budget or _Budget(time.monotonic() + 1500, 4500)
    if not budget.claim_page():
        raise TimeoutError(f"Pandapé/{slug}: orçamento esgotado antes da 1ª página")
    page = get_text(base, timeout=35, retries=2)
    seen_ids = set()
    rows, total, stats = parse_page(page, board, seen_ids)
    if total is None:
        raise RuntimeError(f"Pandapé/{slug}: total de vagas não reconhecido")
    if total == 0:
        if board["allow_empty"]:
            return [], stats
        raise RuntimeError(f"Pandapé/{slug}: board zerou sem allow_empty")
    if total > cap and not board["legacy_source"]:
        raise RuntimeError(
            f"Pandapé/{slug}: {total} vagas acima do teto da fatia ({cap}); "
            "board pendente de fatia seguinte")
    seen = {row["native_id"] for row in rows}
    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    for number in range(2, pages + 1):
        if not budget.claim_page():
            raise TimeoutError(
                f"Pandapé/{slug}: orçamento esgotado na página {number}/{pages}")
        more, page_total, more_stats = parse_page(
            get_text(f"{base}?PageNumber={number}", timeout=35, retries=2), board, seen_ids)
        if page_total is None:
            raise RuntimeError(f"Pandapé/{slug}: total não reconhecido na página {number}")
        if page_total != total:
            raise RuntimeError(
                f"Pandapé/{slug}: total mudou de {total} para {page_total} na página {number}")
        for key in stats:
            stats[key] += more_stats[key]
        for row in more:
            if row["native_id"] not in seen:
                seen.add(row["native_id"])
                rows.append(row)
    accounted = len(seen_ids)
    if accounted < total:
        raise RuntimeError(
            f"Pandapé/{slug}: truncamento — {accounted} de {total} vagas expostas")
    return rows, stats


class PartialCollectionError(RuntimeError):
    """Falha da fonte com vagas válidas disponíveis para consumidores compatíveis."""

    def __init__(self, message, rows):
        super().__init__(message)
        self.rows = rows


def fetch():
    if _SEED_ERROR is not None:
        raise RuntimeError(f"Pandapé: seed inválida: {_SEED_ERROR}") from _SEED_ERROR
    cap = max_board_jobs()
    active, pending = active_boards(cap), pending_boards(cap)
    active = {slug: board for slug, board in active.items() if not board["legacy_source"]}
    budget = _Budget(
        time.monotonic() + _env_int("PANDAPE_TIME_BUDGET_SECONDS", 1500),
        _env_int("PANDAPE_MAX_PAGES", 4500))
    workers = _env_int("PANDAPE_WORKERS", 4, maximum=8)
    ordered = sorted(active, key=lambda s: (-active[s]["jobs_at_discovery"], s))
    rows, failures, skipped = [], [], []
    stats = {"brazil": 0, "unknown": 0, "foreign_discarded": 0}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_board, slug, budget, cap): slug
                   for slug in ordered}
        for future in as_completed(futures):
            slug = futures[future]
            try:
                board_rows, board_stats = future.result()
            except TimeoutError as error:
                skipped.append((slug, str(error)))
                continue
            except Exception as error:  # noqa: BLE001 - isola erros de cada board e sinaliza coleta parcial
                # A fronteira do worker pode propagar erros heterogêneos de HTTP,
                # parsing e normalização; nenhum deles pode produzir sucesso parcial.
                failures.append((slug, f"{type(error).__name__}: {error}"))
                continue
            rows.extend(board_rows)
            for key in stats:
                stats[key] += board_stats[key]
    LAST_LOCATION_STATS.update(stats)
    LAST_RUN_STATS.update({
        "active_boards": len(active), "pending_big_boards": len(pending),
        "pending_big_jobs_at_discovery": sum(
            b["jobs_at_discovery"] for b in pending.values()),
        "failed_boards": len(failures), "skipped_budget_boards": len(skipped),
        "pages_fetched": budget.pages, "rows": len(rows), **stats})
    print(
        f"  [pandape] fatia teto={cap}: {len(active)} boards ativos, "
        f"{len(pending)} boards grandes pendentes de fatia seguinte "
        f"({LAST_RUN_STATS['pending_big_jobs_at_discovery']} vagas na descoberta), "
        f"{len(failures)} falhas isoladas, {len(skipped)} sem orçamento, "
        f"{budget.pages} páginas, localização {stats}")
    for slug, error in failures[:20]:
        print(f"  [pandape] FALHA {slug}: {error}")
    incomplete = len(failures) + len(skipped)
    if not rows or incomplete:
        raise PartialCollectionError(
            f"Pandapé: {incomplete} de {len(active)} boards incompletos "
            f"({len(failures)} falhas, {len(skipped)} sem orçamento); "
            "fonte falha para preservar o snapshot anterior", rows)
    return rows


def _fetch_legacy(slug):
    board = BOARDS.get(slug) or {
        "slug": slug, "company": slug, "jobs_at_discovery": 0,
        "allow_empty": False, "alias_of": "", "legacy_source": LEGACY_SOURCES[slug],
    }
    rows, _stats = fetch_board(slug, board=board)
    return rows


def fetch_minsait():
    return _fetch_legacy("minsaitbrasil")


def fetch_positivosmais():
    return _fetch_legacy("positivosmais")


def fetch_elis():
    return _fetch_legacy("elisbrasil")


def fetch_metalfrio():
    return _fetch_legacy("metalfriosolutions")


FETCHERS = {"pandape": fetch}
TARGETS = [("pandape", fetch)]
