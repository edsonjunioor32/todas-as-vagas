# -*- coding: utf-8 -*-
"""Public vacancies from InfoVagas and company boards hosted by Quickin."""
import html
import json
import os
import re
import urllib.error
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

from . import _detail_cache as detail_cache
from ._common import clean_board_company, iso_date, job, strip_html, work_model_label
from ._errors import SourceFormatError
from ._http import get_text
from ._html import PublicPageParser, job_posting
from ._rendered import rendered_paginated_links


BASE_URL = "https://jobs.quickin.io"
LIST_URL = f"{BASE_URL}/infovagas/jobs"
QUICKIN_PAGE_SIZE = 10
# Board catalogs are fetched in parallel with a bounded pool when collecting
# every company board at once: with hundreds of boards, fetching them one by
# one (rendered pagination included) would hold up every board behind a
# single slow one. The pipeline registry keeps one source per board, so
# per-source isolation/preservation there is unchanged.
CATALOG_MAX_WORKERS = max(1, min(16, int(os.environ.get("QUICKIN_CATALOG_WORKERS", "5"))))
SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "quickin_boards_seed.json"
DETAIL_RE = re.compile(r"/infovagas/jobs/([a-z0-9]{12,})(?:[/?#]|$)", re.I)
NUXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NUXT_DATA__["\'][^>]*>([\s\S]*?)</script>',
    re.I,
)
def _detail_pattern(board):
    return re.compile(
        rf"/{re.escape(board)}/jobs/([a-z0-9]{{12,}})(?:[/?#]|$)",
        re.I,
    )


LEVEL_RE = re.compile(
    r"\b(j[uú]nior|jr\.?|pleno|mid(?:[- ]level)?|s[eê]nior|sr\.?|"
    r"especialista|lead|gerente|coordenador|trainee)\b",
    re.I,
)
PCD_RE = re.compile(r"\bpcd\b|pessoa(?:s)?\s+com\s+defici", re.I)
CONTRACT_RE = re.compile(
    r"\b(CLT|PJ|full[- ]?time|part[- ]?time|contract(?:or)?|"
    r"tempor[aá]rio|est[aá]gio)\b",
    re.I,
)


def _text(value):
    if isinstance(value, dict):
        for key in ("name", "label", "value", "text", "description", "city"):
            if value.get(key) not in (None, ""):
                return _text(value[key])
        return " ".join(_text(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return ", ".join(_text(item) for item in value if item not in (None, ""))
    return str(value or "").strip()


def _posting_location(posting):
    value = posting.get("jobLocation") or posting.get("jobLocations") or {}
    if isinstance(value, list):
        value = value[0] if value else {}
    value = value if isinstance(value, dict) else {}
    address = value.get("address") or value
    address = address if isinstance(address, dict) else {}
    return (
        _text(address.get("addressLocality") or address.get("city")),
        _text(address.get("addressRegion") or address.get("state")),
        _text(address.get("addressCountry") or "BR"),
    )


def _header_location(header):
    text = re.sub(r"R\$\s*[\d.,]+(?:\s*\([^)]*\))?\s*,?", "", header or "", flags=re.I)
    text = re.sub(
        r"\b(?:clt|pj|full[- ]?time|part[- ]?time|contract(?:or)?|"
        r"tempor[aá]rio|est[aá]gio)\b\s*,?",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\b(?:remote|remoto|remota|hybrid|h[ií]brido|h[ií]brida|"
        r"on[- ]?site|onsite|presencial)\b",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(r"\s+", " ", text).strip(" ,-|")
    if not text:
        return "", ""
    match = re.search(
        r"^(.*?)(?:\s*[-,]\s*|\s*/\s*)([A-Z]{2})$",
        text,
        re.I,
    )
    if match:
        city = match.group(1).strip(" ,-|")
        if len(city) <= 80 and not any(ch in city for ch in (".", ";", ":")):
            return city, match.group(2).upper()
        return "", ""
    if (
        len(text) > 100
        or len(text.split()) > 6
        or any(ch in text for ch in (".", ";", ":"))
    ):
        return "", ""
    return text, ""


def _title(parser, fallback):
    for value in parser.headings:
        normalized = value.casefold().strip()
        if normalized not in {"jobs", "requirements", "benefits", "apply"}:
            return value.strip()
    return strip_html(html.unescape(fallback or "")).strip()


def _header(parser, title):
    headings = [value.strip() for value in parser.headings if value.strip()]
    for index, value in enumerate(headings):
        if value == title:
            for candidate in headings[index + 1:]:
                if work_model_label(raw=candidate) or CONTRACT_RE.search(candidate):
                    return candidate
            break
    text = parser.visible_text
    if title and title in text:
        text = text.split(title, 1)[1]
    return text[:500]


def _contract_types(header):
    result = []
    for match in CONTRACT_RE.finditer(header or ""):
        value = match.group(1).strip()
        normalized = {
            "full time": "Full-time",
            "part time": "Part-time",
            "contractor": "Contract",
            "temporary": "Temporário",
            "estágio": "Estágio",
        }.get(value.casefold(), value)
        if normalized not in result:
            result.append(normalized)
    return result


def _normalize(url, markup, fallback_title="", source="infovagas", detail_re=DETAIL_RE,
              company_override=""):
    match = detail_re.search(url)
    if not match:
        return None
    parser = PublicPageParser()
    parser.feed(markup or "")
    posting = job_posting(markup or "")
    title = _text(posting.get("title")) or _title(parser, fallback_title)
    if not title:
        return None

    header = _header(parser, title)
    raw_text = parser.visible_text
    work_model = work_model_label(raw=header)
    if not work_model:
        work_model = work_model_label(raw=raw_text[:1200])

    city, state, country = _posting_location(posting)
    if not city:
        header_city, header_state = _header_location(header)
        city = header_city
        state = state or header_state
    if not city:
        city = "Brasil" if work_model == "remote" else ""
    if not country:
        country = "BR"

    description = strip_html(_text(posting.get("description")))
    if not description:
        description = strip_html(raw_text)
    levels = list(dict.fromkeys(
        found.group(1).title() for found in LEVEL_RE.finditer(f"{title} {description}")
    ))
    organization = posting.get("hiringOrganization") or {}
    company = _text(organization.get("name")) if isinstance(organization, dict) else ""
    # "Vagas Consultoria" é o nome de exibição genérico do board; o
    # controlador declarado no aviso de privacidade do próprio board é a
    # Efficace Pessoas & Negócios (validado em 2026-12-29). Mapeamento
    # exato e fechado, só quando a fonte já está configurada como Efficace.
    if company == "Vagas Consultoria" and company_override == "Efficace Pessoas & Negócios":
        company = company_override
    company = clean_board_company(company, company_override)
    meta_date = (
        parser.meta.get("dateposted")
        or parser.meta.get("article:published_time")
        or parser.meta.get("og:published_time")
    )
    default_company = "InfoVagas" if source == "infovagas" else source
    return job(
        source,
        match.group(1),
        title=title,
        company=company or company_override or default_company,
        url=url.split("?", 1)[0],
        work_model=work_model,
        city=city,
        state=state,
        country=country,
        market="BR",
        published_date=iso_date(posting.get("datePosted") or meta_date),
        expires_date=iso_date(posting.get("validThrough")),
        description=description,
        levels=levels,
        categories=["InfoVagas"] if source == "infovagas" else [],
        contract_types=_contract_types(header),
        pcd=bool(PCD_RE.search(f"{title} {description}")),
    )


def _catalog_page(markup, board="infovagas", detail_re=None):
    detail_re = detail_re or _detail_pattern(board)
    parser = PublicPageParser()
    parser.feed(markup or "")
    detail_links, page_links = [], []
    seen_details, seen_pages = set(), set()
    for href, label in parser.anchors:
        absolute = urljoin(BASE_URL, html.unescape(href).strip())
        detail = detail_re.search(absolute)
        if detail:
            if detail.group(1).casefold() not in seen_details:
                seen_details.add(detail.group(1).casefold())
                detail_links.append((absolute, strip_html(html.unescape(label))))
            continue
        parsed = urlparse(absolute)
        if (
            parsed.netloc.casefold() == "jobs.quickin.io"
            and parsed.path.rstrip("/").casefold() == f"/{board}/jobs"
            and absolute not in seen_pages
        ):
            seen_pages.add(absolute)
            page_links.append(absolute)
    return detail_links, page_links


def _merge_links(links, additional, detail_re):
    merged = list(links)
    known_ids = {
        detail_re.search(url).group(1).casefold()
        for url, _ in merged
        if detail_re.search(url)
    }
    for url, label in additional:
        match = detail_re.search(url)
        if not match:
            continue
        native_id = match.group(1).casefold()
        if native_id in known_ids:
            continue
        known_ids.add(native_id)
        merged.append((url, strip_html(label)))
    return merged


_CACHE_FIELDS = (
    "title", "company", "work_model", "city", "state", "country", "market",
    "published_date", "expires_date", "levels", "categories", "contract_types",
    "pcd",
)


def _fetch_detail(url, label, source="infovagas", detail_re=DETAIL_RE,
                  company_override=""):
    match = detail_re.search(url or "")
    native_id = match.group(1) if match else ""
    if native_id:
        cached = detail_cache.get(source, native_id)
        if cached and cached.get("title"):
            return job(
                source,
                native_id,
                title=cached["title"],
                company=clean_board_company(
                    "Efficace Pessoas & Negócios"
                    if cached.get("company") == "Vagas Consultoria"
                    and company_override == "Efficace Pessoas & Negócios"
                    else cached.get("company"),
                    company_override,
                ) or ("InfoVagas" if source == "infovagas" else source),
                url=url.split("?", 1)[0],
                work_model=cached.get("work_model", ""),
                city=cached.get("city", ""),
                state=cached.get("state", ""),
                country=cached.get("country", "BR"),
                market=cached.get("market", "BR"),
                published_date=cached.get("published_date", ""),
                expires_date=cached.get("expires_date", ""),
                levels=list(cached.get("levels") or []),
                categories=list(cached.get("categories") or []),
                contract_types=list(cached.get("contract_types") or []),
                pcd=bool(cached.get("pcd")),
            )
    try:
        markup = get_text(url, timeout=35, retries=2)
        row = _normalize(
            url, markup, label, source=source, detail_re=detail_re,
            company_override=company_override,
        )
    except Exception:
        return None
    if row and row.get("native_id"):
        detail_cache.put(
            source,
            row["native_id"],
            {field: row[field] for field in _CACHE_FIELDS},
        )
    return row


# Boards validated live empty on 2026-12-12 (also allow_empty in the
# seed): zero vacancies clears the source instead of failing it.
ALLOW_EMPTY_BOARDS = frozenset({"indiq", "rhville", "voerh"})


def _resolve_nuxt(markup):
    """Resolve Nuxt's compact reference-array payload into Python values."""
    match = NUXT_DATA_RE.search(markup or "")
    if not match:
        return None
    try:
        payload = json.loads(html.unescape(match.group(1)))
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, list):
        return None
    memo = {}
    visiting = set()
    wrappers = {"Reactive", "ShallowReactive", "Set"}

    def resolve_index(index):
        if not isinstance(index, int) or isinstance(index, bool):
            return index
        if index < 0 or index >= len(payload):
            return index
        if index in memo:
            return memo[index]
        if index in visiting:
            return None
        visiting.add(index)
        entry = payload[index]
        # Devalue semantics: references live inside containers; a stored
        # primitive entry (e.g. total=0 or total=7) is the literal value,
        # never another reference to follow.
        value = resolve(entry) if isinstance(entry, (dict, list)) else entry
        visiting.remove(index)
        memo[index] = value
        return value

    def resolve(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return resolve_index(value)
        if isinstance(value, list):
            if value and value[0] in wrappers:
                return [resolve(item) for item in value[1:]]
            return [resolve(item) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        return value

    return resolve_index(0)


def _walk_payload(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_payload(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_payload(child)


def _confirmed_empty_catalog(markup):
    """True only when the Nuxt payload confirms docs=[] and total=0.

    The static HTML never carries vacancy links, so without this check an
    empty (or dead) board burned up to 120s of rendered Chromium just to
    confirm there was nothing there. Anything ambiguous -- no payload,
    a non-empty docs list, a positive total, nested or conflicting catalogs --
    returns False and the caller keeps the rendered path; an empty render
    without authoritative confirmation is a failure.
    """
    root = _resolve_nuxt(markup)
    if root is None:
        try:
            root = json.loads(markup or "")
        except (TypeError, ValueError):
            return False
    if not isinstance(root, dict) or root.get("docs") != []:
        return False
    total = root.get("total")
    if type(total) is not int or total != 0:
        return False
    return not any(
        value is not root and ("docs" in value or "total" in value)
        for value in _walk_payload(root) if isinstance(value, dict)
    )


def _fetch_board(board, source=None, company_override="", allow_empty=False):
    source = source or board
    list_url = f"{BASE_URL}/{board}/jobs"
    detail_re = _detail_pattern(board)
    catalog_error = None
    try:
        first_markup = get_text(
            list_url,
            headers={
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
                "User-Agent": "Mozilla/5.0 (compatible; todas-as-vagas/1.0)",
            },
            timeout=45,
            retries=3,
        )
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            # Board encerrado/movido: falhar rápido, sem queimar até 120s
            # de Chromium renderizando uma página que não existe. Não é
            # vazio legítimo, nem mesmo para boards allow_empty.
            raise SourceFormatError(
                f"Quickin/{source} board respondeu HTTP {error.code}"
                " (board encerrado ou movido); sem renderização"
            ) from error
        first_markup = ""
        catalog_error = error
    except Exception as error:
        first_markup = ""
        catalog_error = error

    links, page_links = _catalog_page(first_markup, board, detail_re)
    first_page_count = len(links)

    # Board vazio confirmado pelo payload Nuxt (docs=[]/total=0): não
    # renderizar Chromium só para confirmar o vazio. allow_empty limpa a
    # fonte; os demais falham rápido, preservando o snapshot anterior.
    if not links and _confirmed_empty_catalog(first_markup):
        if allow_empty:
            return []
        raise RuntimeError(
            f"Quickin/{source} returned no public vacancy links"
            " (payload Nuxt confirma catálogo vazio: docs=[]/total=0)"
        )

    # Keep the cheap HTTP path when the board exposes real page links in HTML.
    # Do not fabricate ?page=N URLs: Quickin's current UI does not guarantee
    # that query-string contract and that fallback silently repeated page 1.
    pages_to_visit = list(page_links)
    visited_pages = {list_url}
    for page_url in pages_to_visit:
        if page_url in visited_pages:
            continue
        visited_pages.add(page_url)
        try:
            markup = get_text(page_url, timeout=35, retries=2)
        except Exception:
            continue
        page_links_found, additional_pages = _catalog_page(markup, board, detail_re)
        links = _merge_links(links, page_links_found, detail_re)
        for additional in additional_pages:
            if additional not in visited_pages and additional not in pages_to_visit:
                pages_to_visit.append(additional)

    # Quickin currently shows 10 vacancies per page. A full first page is not
    # evidence of a complete catalogue: verify it by navigating the visible
    # pagination controls in a browser and merge every discovered vacancy.
    # If that verification fails, propagate the failure so the pipeline keeps
    # the last valid snapshot instead of publishing a partial 10-job board.
    if not links or first_page_count >= QUICKIN_PAGE_SIZE:
        rendered = rendered_paginated_links(
            list_url,
            rf"/{re.escape(board)}/jobs/[a-z0-9]{{12,}}(?:[/?#]|$)",
            timeout=120,
            max_pages=100,
        )
        links = _merge_links(links, rendered, detail_re)

    if not links:
        detail = f": {catalog_error}" if catalog_error else ""
        raise RuntimeError(
            f"Quickin/{source} returned no public vacancy links{detail}"
        )

    rows = []
    with ThreadPoolExecutor(max_workers=min(8, len(links))) as pool:
        futures = {
            pool.submit(
                _fetch_detail, url, label, source, detail_re, company_override
            ): (url, label)
            for url, label in links
        }
        for future in as_completed(futures):
            row = future.result()
            if row:
                rows.append(row)
    if not rows:
        raise RuntimeError(
            f"{source} public catalogue contained no readable vacancies"
        )
    rows.sort(key=lambda row: row["native_id"])
    return rows


def fetch():
    return _fetch_board("infovagas", "infovagas")


def fetch_finayatech():
    return _fetch_board("finayatech", "finayatech", company_override="FinayaTech")


def fetch_company(board, source=None, company="", allow_empty=False):
    """Collect every public vacancy from one Quickin company board."""
    return _fetch_board(
        board,
        source=source or board,
        company_override=company,
        allow_empty=allow_empty,
    )


COMPANY_LABELS = {
    "acegaming": "Apostou",
    "addvisor": "Addvisor",
    "afonsofranca": "Afonso França",
    "ag3solutions": "AG3 Solutions",
    "agenciaf2f": "Agência F2F",
    "airessoares": "Aires Soares",
    "alifenino": "Alife Nino",
    "alyconsultoria": "ALY Consultoria",
    "am53": "AM53",
    "anerd": "A Nerd",
    "avanttibr": "Avantti",
    "bancobari": "Banco Bari",
    "bemcriar": "Bem Criar",
    "beyondhr": "Beyond HR",
    "brsupply": "BR Supply",
    "brwgroup": "BRW Group",
    "cdludi": "CD Ludi",
    "cgtech": "CG Tech",
    "ci": "CI",
    "conexgp": "CONEX",
    "cprocco": "Cprocco",
    "crhconsultoria": "CRH Consultoria",
    "crp": "CRP",
    "domvsit": "Domvs IT",
    "drhairfranchising": "Dr. Hair Franchising",
    "drhservicos": "DRH Serviços",
    "ehdesenvolvimentohumano": "EH Desenvolvimento Humano",
    "elaw": "eLaw",
    "escolacamb": "Escola Camba",
    "evertecinc": "Evertec Brasil",
    "evtit": "EVT",
    "extrafruti": "ExtraFruti",
    "felexrh": "Felex RH",
    "fitoag": "Fito Ag",
    "flynowdigital": "Flynow Digital",
    "fpdhconsultoria": "FPDH Consultoria",
    "futurach": "Futura Capital Humano",
    "gbase": "Gbase",
    "genica": "Genica",
    "gestaoinovada": "Gestão Inovada",
    "globalti": "Global TI",
    "graficamalires": "Gráfica Malires",
    "grupoepa": "Grupo EPA",
    "grupofenix": "Grupo Fênix",
    "grupolivemed": "Grupo Livemed",
    "grupowish": "Grupo Wish",
    "h2club": "H2 Club",
    "healthbit": "HealthBit",
    "hrin": "HRin",
    "humtech": "Humtech",
    "hyper": "Hyper",
    "iebtinovacao": "IEBT Inovação",
    "igma": "Igma",
    "imaginebeyond": "Imagine Beyond",
    "indiq": "Indiq",
    "infox": "Infox",
    "inoveben": "InoveBen",
    "iob": "IOB",
    "ipm": "IPM",
    "ittwoyou": "IT Two You",
    "jobi-hub": "Jobí Hub",
    "jobterceirizacao": "Job Terceirização",
    "klubi": "Klubi",
    "koria": "Koria",
    "lagoazuldistribuicao": "Lago Azul Distribuição",
    "lenarge": "Lenarge",
    "lifentechpeopleinnovation": "Life n Tech People Innovation",
    "lmveterinaria": "LM Veterinária",
    "ludwigpoloni": "Ludwig Poloni",
    "m2consult": "M2 Consult",
    "matec": "Matec",
    "matrizrh": "Matriz RH",
    "megabrasilrh": "Mega Brasil RH",
    "metododeconversao": "Método de Conversão",
    "metrisdho": "Metris DHO",
    "meutudo": "meutudo",
    "modaxo": "Modaxo",
    "mollicait": "Mollica IT",
    "moovgenteegestao": "Moov Gente e Gestão",
    "mperfetto": "M Perfetto",
    "nacaodigital": "Nação Digital",
    "nansen": "Nansen",
    "nddtech": "NDD Tech",
    "npwdigital": "NPW Digital",
    "peoplecapitalhumano": "People Capital Humano",
    "peoplemeet": "People Meet",
    "pipastudios": "Pipa Studios",
    "po2hc": "PO2HC",
    "prefeituramunicipaldexaxim": "Prefeitura Municipal de Xaxim",
    "prestorh": "Presto RH",
    "principiaskin": "Principia Skin",
    "prologapp": "Prolog App",
    "prosperi": "Prosperi",
    "r2ventures": "R2 Ventures",
    "rcstecnologia": "RCS Tecnologia",
    "recrutify": "Recrutify",
    "relourh": "Relou RH",
    "reply": "Reply",
    "reponto": "Reponto",
    "resfriar": "Resfriar",
    "rhgrandestalentos": "RH Grandes Talentos",
    "rhshopping": "RH Shopping",
    "rhville": "RH Ville",
    "rodriguesassessoria": "Rodrigues Assessoria",
    "sacavalcante": "Sá Cavalcante",
    "salesimpact": "Sales Impact",
    "salesleadersgroup": "Sales Leaders Group",
    "sapiens": "Sapiens",
    "saulopedrosocoach": "Saulo Pedroso Coach",
    "seidor": "SEIDOR",
    "selbetti": "Selbetti",
    "sinqia": "Sinqia",
    "sioux": "Sioux",
    "snd": "SND",
    "sougrupodj": "Sou Grupo DJ",
    "soulemure": "Soulemure",
    "stetsom": "Stetsom",
    "supergirodistribuidora": "Super Giro Distribuidora",
    "tagna": "Tagna",
    "talentworksrh": "Talent Works RH",
    "tatianalisehumana": "Tatiana Lise Humana",
    "tec2cloud": "Tec2Cloud",
    "tecadi": "Tecadi",
    "tecnocomp": "Tecnocomp",
    "telesilengenharia": "Telesil Engenharia",
    "thesgp": "The SGP",
    "topmed": "TopMed",
    "topmind": "TopMind",
    "toptalent": "Top Talent",
    "trivenhraasconsultoriagestaoestrategica": "Triven HR AAS Consultoria e Gestão Estratégica",
    "uniflexgroup": "Uniflex Group",
    "vagasautomotivas": "Vagas Automotivas",
    "vagasconsultoria": "Efficace Pessoas & Negócios",
    "verity": "Verity",
    "verus": "Verus",
    "viabilizenegocios": "Viabilize Negócios",
    "vitaedesenvolvimento": "Vitae Desenvolvimento",
    "voerh": "VOE RH",
    "weemais": "WeeMais",
    "workrequest": "Work Request",
    "yukaline": "Yuka Line",
    "evoluetreinamento": "Evolue Treinamento",
    "levelcinco": "Level Cinco",
    "lotusict": "Lotus ICT",
    "postogalo": "Posto Galo",
    "xlevel": "Xlevel",
}

# Fallback used only if the external seed is missing or invalid: the 155
# company boards collected before the 2026-12-11 enumeration.
FALLBACK_TENANTS = [
    "meutudo",
    "igma",
    "verity",
    "jobi-hub",
    "relourh",
    "futurach",
    "healthbit",
    "salesleadersgroup",
    "verus",
    "avanttibr",
    "flynowdigital",
    "evtit",
    "agenciaf2f",
    "addvisor",
    "acegaming",
    "rhgrandestalentos",
    "topmind",
    "domvsit",
    "hrin",
    "conexgp",
    "tagna",
    "tecnocomp",
    "salesimpact",
    "iob",
    "infox",
    "seidor",
    "sioux",
    "megabrasilrh",
    "rhshopping",
    "sinqia",
    "recrutify",
    "beltis",
    "conscer",
    "nddtech",
    "grupofenix",
    "r2ventures",
    "drhairfranchising",
    "trivenhraasconsultoriagestaoestrategica",
    "evertecinc",
    "metrisdho",
    "grupoepa",
    "koria",
    "prologapp",
    "ipm",
    "modaxo",
    "brwgroup",
    "iebtinovacao",
    "weemais",
    "tec2cloud",
    "grupolivemed",
    "talentworksrh",
    "sacavalcante",
    "beyondhr",
    "h2club",
    "reply",
    "peoplemeet",
    "imaginebeyond",
    "elaw",
    "bymomagroup",
    "ehdesenvolvimentohumano",
    "npwdigital",
    "matec",
    "nansen",
    "divinavaga",
    "felexrh",
    "fpdhconsultoria",
    "anerd",
    "supergirodistribuidora",
    "cadmus",
    "inoveben",
    "matrizrh",
    "lmveterinaria",
    "connectforpeople",
    "fitoag",
    "principiaskin",
    "ci",
    "hyper",
    "graficamalires",
    "alifenino",
    "grupowish",
    "airessoares",
    "klubi",
    "humtech",
    "am53",
    "selbetti",
    "tecadi",
    "prosperi",
    "diskpan",
    "peoplecapitalhumano",
    "arauz",
    "escolacamb",
    "metododeconversao",
    "yukaline",
    "rodriguesassessoria",
    "rhville",
    "po2hc",
    "viabilizenegocios",
    "prefeituramunicipaldexaxim",
    "carone",
    "globalti",
    "soulemure",
    "lifentechpeopleinnovation",
    "workrequest",
    "pipastudios",
    "brsupply",
    "gbase",
    "afonsofranca",
    "tatianalisehumana",
    "moovgenteegestao",
    "rcstecnologia",
    "lenarge",
    "crhconsultoria",
    "lagoazuldistribuicao",
    "stetsom",
    "saulopedrosocoach",
    "bemcriar",
    "cgtech",
    "reponto",
    "snd",
    "mollicait",
    "topmed",
    "evangelizar",
    "indiq",
    "vagasconsultoria",
    "telesilengenharia",
    "toptalent",
    "drhservicos",
    "m2consult",
    "crp",
    "ittwoyou",
    "uniflexgroup",
    "ludwigpoloni",
    "cdludi",
    "voerh",
    "sapiens",
    "mperfetto",
    "extrafruti",
    "alyconsultoria",
    "vagasautomotivas",
    "jobterceirizacao",
    "resfriar",
    "sougrupodj",
    "thesgp",
    "nacaodigital",
    "vitaedesenvolvimento",
    "ag3solutions",
    "prestorh",
    "genica",
    "gestaoinovada",
    "evoluetreinamento",
    "levelcinco",
    "lotusict",
    "postogalo",
    "xlevel",
    "bancobari",
]


def company_label(tenant):
    return COMPANY_LABELS.get(
        tenant,
        re.sub(r"[-_]+", " ", tenant).strip().title(),
    )


def _make_company_fetcher(tenant, company, source=None, allow_empty=False):
    def _fetch():
        return fetch_company(
            tenant, source=source or tenant, company=company,
            allow_empty=allow_empty,
        )

    safe_name = re.sub(r"[^a-z0-9_]+", "_", tenant.lower()).strip("_")
    _fetch.__name__ = f"fetch_{safe_name}"
    _fetch.__qualname__ = _fetch.__name__
    return _fetch


def _load_boards():
    """Load company boards from the external seed, falling back to the 155.

    Seed format (jobs-dashboard/data/quickin_boards_seed.json), mirroring
    totvs_boards_seed.json: {"schema_version": 1, "boards": [{"board": slug,
    "company": name, "source": optional registry name, "allow_empty": true
    for boards validated live empty}, ...]}. Extra seed
    fields (board_title, jobs_at_discovery, validated_on, company_confirmed)
    are audit metadata from discovery and are ignored here. ``source`` is
    only set when the slug would collide with an existing/paused source
    name (quickin-assefaz, quickin-stone); otherwise source == board, as
    before. InfoVagas, finayatech and blacklion are collected outside this
    seed and are not duplicated here.
    """
    try:
        with open(SEED_PATH, encoding="utf-8") as handle:
            entries = json.load(handle).get("boards") or []
        boards = {}
        seen_sources = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("board") or "").strip()
            company = str(entry.get("company") or "").strip() or company_label(slug)
            source = str(entry.get("source") or slug).strip()
            if not slug or slug in boards or source in seen_sources:
                continue
            config = {"company": company, "source": source}
            if entry.get("allow_empty") or slug in ALLOW_EMPTY_BOARDS:
                config["allow_empty"] = True
            boards[slug] = config
            seen_sources.add(source)
        if boards:
            return boards
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return {
        tenant: {
            "company": company_label(tenant),
            "source": tenant,
            **({"allow_empty": True} if tenant in ALLOW_EMPTY_BOARDS else {}),
        }
        for tenant in FALLBACK_TENANTS
    }


QUICKIN_BOARDS = _load_boards()
QUICKIN_TENANTS = list(QUICKIN_BOARDS)

# Per-board failures/stats from the most recent fetch_all_company_boards(),
# for inspection by the pipeline/tests. A failed board is isolated (it does
# not drop the others) but is always recorded here and printed.
LAST_CATALOG_FAILURES = []
LAST_CATALOG_STATS = {}


COMPANY_FETCHERS = {
    config["source"]: _make_company_fetcher(
        board, config["company"], config["source"],
        allow_empty=bool(config.get("allow_empty")),
    )
    for board, config in QUICKIN_BOARDS.items()
}

COMPANY_TARGETS = tuple(
    (config["source"], COMPANY_FETCHERS[config["source"]])
    for config in QUICKIN_BOARDS.values()
)


def fetch_all_company_boards(boards=None):
    """Collect every company board in parallel, isolating per-board failures.

    The registry keeps one source per board (pipeline isolation and
    last-valid-snapshot preservation per source are unchanged); this
    aggregator is the bounded-parallel path for collecting the whole seed
    at once. Row format/source names are identical to the per-board
    fetchers.
    """
    global LAST_CATALOG_FAILURES, LAST_CATALOG_STATS
    boards = QUICKIN_BOARDS if boards is None else boards
    rows, failures, boards_ok, boards_empty = [], [], 0, 0
    with ThreadPoolExecutor(max_workers=CATALOG_MAX_WORKERS) as pool:
        futures = {
            pool.submit(
                fetch_company, board,
                source=config["source"], company=config["company"],
                allow_empty=bool(config.get("allow_empty")),
            ): board
            for board, config in boards.items()
        }
        for future in as_completed(futures):
            board = futures[future]
            try:
                board_rows = future.result()
            except Exception as error:  # noqa: BLE001 - isolated per board, recorded below
                failures.append(
                    {"board": board, "error": f"{type(error).__name__}: {error}"[:200]}
                )
                continue
            boards_ok += 1
            if not board_rows:
                boards_empty += 1
            rows.extend(board_rows)
    failures.sort(key=lambda failure: failure["board"])
    LAST_CATALOG_FAILURES = failures
    LAST_CATALOG_STATS = {
        "boards_total": len(boards),
        "boards_ok": boards_ok,
        "boards_failed": len(failures),
        "boards_empty": boards_empty,
        "catalog_jobs": len(rows),
    }
    print(
        f"    [quickin] catalogs: {boards_ok} ok, {len(failures)} failed "
        f"(of {len(boards)} boards)"
    )
    for failure in failures:
        print(f"    [quickin:{failure['board']}] FAILED {failure['error'][:120]}")
    return rows
