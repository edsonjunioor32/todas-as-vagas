# -*- coding: utf-8 -*-
"""Coletor genérico Benway: fonte agregada única alimentada pelo sitemap.

A Benway (plataforma brasileira de RH para PMEs, sem API JSON pública)
publica todas as vagas abertas no sitemap oficial
``https://benway.com.br/sitemap-vagas.xml`` (771 vagas de 444 tenants em
2026-12-29, conferido ao vivo), com ``lastmod`` por URL e padrão
``/vaga/{tenant}/{id}/{slug}`` (slug final obrigatório). O sitemap é a
seed viva da fonte ``benway``: tenant novo entra sozinho no ciclo
seguinte e tenant que some do sitemap sai, sem seed manual defasada.
As URLs ``/carreiras/{código}/{slug}`` do mesmo sitemap são ignoradas
(o slug de carreiras nem sempre é o slug do tenant e contaria aliases
em dobro).

O detalhe de cada vaga é lido do JobPosting JSON-LD embutido no HTML
(confirmado ao vivo em 2026-12-29 em amostra de tenants distintos,
incluindo a vaga da Grupo Fazolli Ltda): título, descrição, empresa
(``hiringOrganization``), ``datePosted``, localização
(``jobLocation``/``jobLocationType``/``applicantLocationRequirements``),
``employmentType``, salário mensal quando divulgado (``baseSalary``) e
nível em ``qualifications``. Não há ``validThrough`` nem categoria: a
vaga não expira na plataforma (a da Fazolli, publicada em 2026-07-24,
seguia listada em dezembro), por isso o corte de frescor é nosso, na
janela de publicação do portal (incluindo os dias de janela estendida):
``lastmod`` anterior ao corte
descarta sem buscar o detalhe e ``datePosted`` anterior ao corte
descarta depois de buscar (edição recente de vaga antiga não a torna
nova); descartadas por idade são contadas em ``LAST_STATS``.

Filtro Brasil no cliente, no padrão do repo: país estrangeiro explícito
descarta e conta, localização desconhecida mantém e conta. Falha de uma
vaga é isolada e registrada em ``LAST_FAILURES``; havendo qualquer
falha, a fonte sinaliza erro parcial ao pipeline com as linhas
saudáveis, para o snapshot anterior ser preservado em vez de publicar
parcial como sucesso. Sitemap ilegível, vazio ou acima do teto de
segurança falha a fonte (truncamento registrado em
``LAST_TRUNCATIONS``), nunca sucesso parcial silencioso. Zero vagas
após os filtros, com o sitemap íntegro e sem falhas, é vazio legítimo
(``allow_empty`` no pipeline): tenant que some do sitemap limpa suas
vagas em vez de preservar snapshot velho. Paralelismo baixo (4) e
backoff em HTTP 429 honrando ``Retry-After`` via ``get_text``.
Tenants de teste conhecidos são excluídos e contados; a própria Benway
é empregadora real e entra como tenant comum.
"""

import os
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import xml.etree.ElementTree as ET

from ._common import is_brazil_location, iso_date, job, strip_html, work_model_label
from ._http import get_text


SOURCE = "benway"
SITEMAP_URL = "https://benway.com.br/sitemap-vagas.xml"
HOST = "benway.com.br"
MAX_SITEMAP_VAGAS = 5000
MAX_WORKERS = 4
FRESH_MONTHS = 2
# Tenants de teste evidentes no sitemap de 2026-12-29 (inferência pelo
# slug, declarada no PR): não são empregadores e não entram no catálogo.
TEST_TENANTS = frozenset({
    "anticolapso-testing-1",
    "anticolapso-testing-2",
    "simone-teste",
    "teste-11",
})
BRAZIL_COUNTRIES = {"br", "brazil", "brasil"}
VAGA_URL_RE = re.compile(
    r"^https://benway\.com\.br/vaga/(?P<tenant>[a-z0-9][a-z0-9-]*)/"
    r"(?P<id>[A-Za-z0-9]+)/(?P<slug>[^/?#]+)/?$"
)
JSON_LD_RE = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.I | re.S,
)
PCD_PATTERN = re.compile(r"\bpcd\b|pessoas?\s+com\s+defici", re.I)

# Contadores da coleta mais recente: sitemap, pré-filtro, filtro Brasil,
# frescor e falhas. Nada é descartado em silêncio.
LAST_STATS = {}
LAST_FAILURES = []
LAST_TRUNCATIONS = []
_TRUNCATIONS_LOCK = threading.Lock()


def _record_truncation(kind, detail):
    entry = {"kind": kind, "detail": detail}
    with _TRUNCATIONS_LOCK:
        LAST_TRUNCATIONS.append(entry)
    print(f"::warning::[benway] truncamento {kind}: {detail}")


def freshness_cutoff(today=None):
    """Use a data local e a mesma regra da publicação do catálogo."""
    import storage

    months = max(0, int(os.environ.get("JOBS_MAX_AGE_MONTHS") or FRESH_MONTHS))
    return date.fromisoformat(storage.publication_cutoff(today, max_age_months=months))


def _local_name(tag):
    return str(tag or "").rsplit("}", 1)[-1].casefold()


def parse_sitemap(payload):
    """Lê o sitemap-vagas e devolve (vagas, inválidas, carreiras).

    Sitemap truncado/ilegível, sem nenhuma vaga ou acima do teto de
    segurança levanta ``RuntimeError``: a fonte falha e o pipeline
    preserva o snapshot, em vez de publicar parcial como sucesso.
    """
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as error:
        _record_truncation("sitemap_parse", f"XML ilegível: {error}")
        raise RuntimeError(
            f"Benway sitemap ilegível/truncado: {error}"
        ) from error
    if _local_name(root.tag) != "urlset":
        raise RuntimeError("Benway sitemap sem estrutura urlset esperada")
    vagas = []
    invalid = []
    carreiras = 0
    seen = set()
    for node in root:
        if _local_name(node.tag) != "url":
            continue
        loc = ""
        lastmod = ""
        for child in node:
            name = _local_name(child.tag)
            if name == "loc":
                loc = (child.text or "").strip()
            elif name == "lastmod":
                lastmod = (child.text or "").strip()
        if "/carreiras/" in loc:
            carreiras += 1
            continue
        match = VAGA_URL_RE.match(loc)
        if not match:
            invalid.append(loc)
            continue
        key = (match.group("tenant"), match.group("id"))
        if key in seen:
            continue
        seen.add(key)
        vagas.append({
            "tenant": match.group("tenant"),
            "id": match.group("id"),
            "url": loc,
            "lastmod": lastmod,
        })
    if not vagas:
        raise RuntimeError(
            "Benway sitemap sem nenhuma URL de vaga reconhecível; "
            "recusando catálogo vazio de sitemap suspeito"
        )
    if len(vagas) > MAX_SITEMAP_VAGAS:
        _record_truncation(
            "safety_cap",
            f"sitemap com {len(vagas)} vagas acima do teto de "
            f"segurança {MAX_SITEMAP_VAGAS}",
        )
        raise RuntimeError(
            f"Benway sitemap excede o teto de segurança "
            f"({len(vagas)} > {MAX_SITEMAP_VAGAS}); recusando parcial"
        )
    return vagas, invalid, carreiras


def _job_posting(html):
    for block in JSON_LD_RE.findall(html or ""):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        candidates = data if isinstance(data, list) else [data]
        for item in candidates:
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                candidates.extend(graph)
            if item.get("@type") == "JobPosting":
                return item
    return None


def _text(value):
    return str(value or "").strip()


def _salary(posting):
    salary = posting.get("baseSalary")
    if not isinstance(salary, dict):
        return None, None, None
    value = salary.get("value")
    if not isinstance(value, dict):
        return None, None, None
    unit = _text(value.get("unitText")).upper()
    if unit and unit != "MONTH":
        # Só salário mensal confirmado na amostra; outra unidade fica
        # vazia em vez de converter por suposição.
        return None, None, None

    def _number(raw):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None
        return float(raw) if raw > 0 else None

    low = _number(value.get("minValue"))
    high = _number(value.get("maxValue"))
    single = _number(value.get("value"))
    if low is None and high is None:
        low = high = single
    if low is None and high is None:
        return None, None, None
    currency = _text(salary.get("currency")) or "BRL"
    return low, high, currency


def _items(value):
    return value if isinstance(value, list) else [value]


def _location_name(value):
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() if isinstance(value, str) else ""


def _address_options(places):
    for place in _items(places):
        if not isinstance(place, dict):
            continue
        for address in _items(place.get("address")):
            if not isinstance(address, dict):
                continue
            city = _location_name(address.get("addressLocality"))
            state = _location_name(address.get("addressRegion"))
            country = _location_name(address.get("addressCountry"))
            if not (city or state or country):
                continue
            if country:
                kind = "brazil" if country.casefold() in BRAZIL_COUNTRIES else "foreign"
            elif is_brazil_location(f"{city} {state}"):
                kind = "brazil"
            else:
                kind = "unrecognized"
            yield city, state, country, kind


def _eligibility(requirements):
    """Só Country explícito permite excluir por país de candidatura."""
    foreign = ""
    ambiguous = False
    for area in _items(requirements):
        name = _location_name(area)
        if not name:
            continue
        if name.casefold() in BRAZIL_COUNTRIES:
            return name, "brazil"
        if isinstance(area, dict) and _text(area.get("@type")).casefold() == "country":
            foreign = name
        elif is_brazil_location(name):
            return "BR", "brazil"
        else:
            ambiguous = True
    if ambiguous:
        return "", "unrecognized"
    if foreign:
        return foreign, "foreign"
    return "", None


def _location(posting):
    """Escolhe um endereço coerente e respeita a elegibilidade remota."""
    priority = {"brazil": 2, "unrecognized": 1, "foreign": 0}
    city, state, country, kind = max(
        _address_options(posting.get("jobLocation")),
        key=lambda option: priority[option[3]],
        default=("", "", "", "unrecognized"),
    )
    remote = _text(posting.get("jobLocationType")).upper() == "TELECOMMUTE"
    model = "remote" if remote else ("on-site" if city or state or country else "")
    required, eligibility = _eligibility(posting.get("applicantLocationRequirements"))
    if remote and kind == "foreign" and eligibility in ("brazil", "unrecognized"):
        # A sede estrangeira não determina onde o candidato pode residir.
        city = state = ""
        country, kind = required, eligibility
    elif eligibility in ("brazil", "foreign") and (remote or kind == "unrecognized"):
        country, kind = required, eligibility
    if remote and kind == "brazil" and not city:
        city = "Brasil"
    return city, state, country, kind, model


def normalize_detail(entry, html, cutoff, stats):
    """Normaliza o detalhe de uma vaga; ``None`` = descartada contada."""
    posting = _job_posting(html)
    if posting is None:
        raise RuntimeError("detalhe sem JobPosting JSON-LD reconhecível")
    identifier = posting.get("identifier")
    native = ""
    if isinstance(identifier, dict):
        native = _text(identifier.get("value"))
    if native and native != entry["id"]:
        raise RuntimeError(
            f"identifier {native!r} diverge do id da URL {entry['id']!r}"
        )
    title = _text(posting.get("title"))
    organization = posting.get("hiringOrganization")
    company = ""
    if isinstance(organization, dict):
        company = _text(organization.get("name"))
    if not company and isinstance(identifier, dict):
        company = _text(identifier.get("name"))
    if not title or not company:
        raise RuntimeError("detalhe sem título ou empresa no JobPosting")
    published = iso_date(posting.get("datePosted"))
    if published:
        if date.fromisoformat(published[:10]) < cutoff:
            stats["discarded_by_age"] += 1
            return None
    else:
        stats["unknown_date"] += 1
    city, state, country, classification, model = _location(posting)
    if classification == "foreign":
        stats["discarded_foreign_location"] += 1
        return None
    if classification == "unrecognized":
        stats["unrecognized_location"] += 1
    if not model:
        model = work_model_label(raw=title)
    description = strip_html(posting.get("description"))
    salary_min, salary_max, salary_currency = _salary(posting)
    employment = posting.get("employmentType")
    if isinstance(employment, list):
        contracts = [_text(part) for part in employment if _text(part)]
    else:
        contracts = [_text(employment)] if _text(employment) else []
    levels = []
    qualifications = _text(posting.get("qualifications"))
    if ";" in qualifications:
        level = qualifications.rsplit(";", 1)[-1].strip()
        if level:
            levels.append(level)
    return job(
        SOURCE,
        f"{entry['tenant']}:{entry['id']}",
        title=title,
        company=company,
        url=entry["url"],
        work_model=model,
        city=city,
        state=state,
        country="BR" if classification == "brazil" else "",
        market="BR",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        published_date=published,
        description=description,
        skills=[],
        levels=levels,
        categories=[],
        contract_types=contracts,
        pcd=bool(PCD_PATTERN.search(" ".join((title, description)))),
    )


def _empty_stats():
    return {
        "sitemap_vagas": 0,
        "sitemap_carreiras_ignoradas": 0,
        "sitemap_invalidas": 0,
        "excluded_test_tenant": 0,
        "discarded_by_age_prefilter": 0,
        "discarded_by_age": 0,
        "discarded_foreign_location": 0,
        "unrecognized_location": 0,
        "unknown_date": 0,
        "unknown_lastmod": 0,
        "detail_failures": 0,
        "rows": 0,
    }


def _fetch_detail(entry):
    html = get_text(
        entry["url"],
        headers={"Accept": "text/html"},
        timeout=30,
        retries=3,
    )
    return entry, html


class BenwayPartialError(RuntimeError):
    """Falhas isoladas por vaga; carrega as linhas saudáveis."""

    def __init__(self, failures, rows):
        super().__init__(
            f"Benway incomplete: {len(failures)} vaga(s) falharam"
        )
        self.rows = rows


def fetch(today=None):
    global LAST_STATS, LAST_FAILURES
    LAST_STATS = _empty_stats()
    LAST_FAILURES = []
    with _TRUNCATIONS_LOCK:
        LAST_TRUNCATIONS.clear()
    cutoff = freshness_cutoff(today)
    payload = get_text(
        SITEMAP_URL,
        headers={"Accept": "application/xml, text/xml"},
        timeout=45,
        retries=3,
    )
    vagas, invalid, carreiras = parse_sitemap(payload)
    stats = _empty_stats()
    stats["sitemap_vagas"] = len(vagas)
    stats["sitemap_carreiras_ignoradas"] = carreiras
    stats["sitemap_invalidas"] = len(invalid)
    failures = [
        {"tenant": "", "id": "", "url": url,
         "error": "URL de vaga fora do padrão /vaga/{tenant}/{id}/{slug}"}
        for url in invalid
    ]
    candidates = []
    for entry in vagas:
        if entry["tenant"] in TEST_TENANTS:
            stats["excluded_test_tenant"] += 1
            continue
        try:
            lastmod_date = date.fromisoformat(iso_date(entry["lastmod"])[:10])
        except ValueError:
            # lastmod é uma dica de pré-filtro. Ainda há datePosted no detalhe.
            lastmod_date = None
        if lastmod_date:
            if lastmod_date < cutoff:
                stats["discarded_by_age_prefilter"] += 1
                continue
        else:
            stats["unknown_lastmod"] += 1
        candidates.append(entry)
    rows_by_id = {}
    detail_stats = _empty_stats()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(_fetch_detail, entry): entry
            for entry in candidates
        }
        for future in as_completed(futures):
            entry = futures.pop(future)  # release completed HTML during the scan
            try:
                _entry, html = future.result()
                row = normalize_detail(entry, html, cutoff, detail_stats)
            except Exception as error:  # noqa: BLE001 - fronteira de isolamento por vaga
                failures.append({
                    "tenant": entry["tenant"],
                    "id": entry["id"],
                    "url": entry["url"],
                    "error": str(error)[:300],
                })
                print(
                    f"::warning::[benway:{entry['tenant']}] vaga "
                    f"{entry['id']} FAILED {str(error)[:180]}"
                )
                continue
            if row:
                rows_by_id[row["native_id"]] = row
    for key in (
        "discarded_by_age",
        "discarded_foreign_location",
        "unrecognized_location",
        "unknown_date",
    ):
        stats[key] = detail_stats[key]
    stats["detail_failures"] = len(failures) - len(invalid)
    rows = [rows_by_id[key] for key in sorted(rows_by_id)]
    stats["rows"] = len(rows)
    LAST_STATS = stats
    LAST_FAILURES = failures
    print(
        f"[benway] sitemap: {stats['sitemap_vagas']} vagas, "
        f"{len(candidates)} candidatas após pré-filtro, {len(rows)} "
        f"mantidas, {stats['discarded_by_age_prefilter']} descartadas "
        f"por idade no pré-filtro, {stats['discarded_by_age']} por "
        f"idade no detalhe, "
        f"{stats['discarded_foreign_location']} estrangeiras explícitas, "
        f"{stats['unrecognized_location']} localização desconhecida "
        f"(mantidas), {len(failures)} falha(s) isolada(s)"
    )
    if failures:
        raise BenwayPartialError(failures, rows)
    return rows
