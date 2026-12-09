# -*- coding: utf-8 -*-
"""
Coleta isolada de vagas públicas do LinkedIn, sem filtro por tipo de candidatura.
Projetado para rodar localmente ou via GitHub Actions para o projeto 'Todas as Vagas'.
Estratégia aberta e não-restritiva: coleta ampla em todo o Brasil (presencial, híbrida
e remota) sem depender de listas fixas de palavras-chave.
"""

import argparse
import json
import math
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit


# Limites operacionais da coleta aberta. JobSpy aceita offset para continuar
# a busca; usamos lotes controlados para ultrapassar o primeiro resultado sem
# criar uma consulta ilimitada ou concentrar todas as requisições em uma única chamada.
DEFAULT_RESULTS_LIMIT = 1000
# Candidate budget for a keyword-based pass; the query does not prove modality.
DEFAULT_REMOTE_RESULTS_LIMIT = 1200
JOBSPY_MAX_RESULTS_PER_QUERY = 1000
MAX_UNIQUE_RESULTS_PER_RUN = 1200
MAX_JOBS_PER_COMPANY = 25
# Tech clusters:
# 1. Engenharia de Software/Backend/Fullstack ("Software")
# 2. Frontend & Mobile ("Frontend")
# 3. Dados & IA ("Dados")
# 4. Produto & UX ("Produto")
# 5. DevOps & Segurança ("DevOps")
# 6. QA & Automação ("QA")
DEFAULT_PRIORITY_TERMS = (
    "Software",
    "Frontend",
    "Dados",
    "Produto",
    "DevOps",
    "QA",
)
# These keywords discover candidates only; modality still needs per-job evidence.
REMOTE_SEARCH_TERM = 'remoto OR remota OR remote OR "home office" OR "work from home"'
# Verified against public LinkedIn job descriptions or user-provided evidence.
VERIFIED_WORKPLACE_OVERRIDES = {
    "4486898930": "remote",
    "4478138443": "on-site",
    "4479109326": "remote",
    # Public job description explicitly states "Modalidade: Remota" (2026-11-06).
    "4484868146": "remote",
}
VERIFIED_APPLICATION_OVERRIDES = {
    # User screenshot on 2026-11-03 shows "Candidatura simplificada".
    "4479109326": ("easy_apply", True, "user_screenshot_2026-11-03"),
}
CAPTURED_LINKEDIN_WORKPLACE = {}
CAPTURED_LINKEDIN_APPLICATION = {}
WORKPLACE_EVIDENCE_PRIORITY = {
    "linkedin_badge": 40,
    "manual_override": 30,
    "query_filter_f_WT": 20,
    "description_explicit": 10,
}
_CURRENT_PASS_F_WT = None
_CURRENT_EASY_APPLY = False
# Orçamento de tempo da coleta: o workflow mata o job em 45 min e descarta
# tudo. Passado o prazo, nenhuma página nova é pedida e o snapshot parcial
# é gravado. ``None`` (padrão fora de collect_linkedin) não limita.
TIME_BUDGET_ENV = "LINKEDIN_TIME_BUDGET_MINUTES"
DEFAULT_TIME_BUDGET_MINUTES = 32.0
_DEADLINE = None


def _time_budget_minutes():
    try:
        value = float(os.environ.get(TIME_BUDGET_ENV, DEFAULT_TIME_BUDGET_MINUTES))
    except (TypeError, ValueError):
        return DEFAULT_TIME_BUDGET_MINUTES
    return value if value > 0 else None


def _time_budget_exhausted():
    return _DEADLINE is not None and time.monotonic() >= _DEADLINE
APPLICATION_EVIDENCE_PRIORITY = {
    "manual_override": 50,
    "user_screenshot_2026-11-03": 50,
    "easy_apply_badge": 40,
    "external_apply_marker": 30,
    "external_apply_link": 25,
    "query_filter_f_AL": 20,
    "conflicting_signals": 5,
    "no_public_evidence": 0,
}
DEFAULT_HOURS_OLD = 1440
JOBSPY_BATCH_SIZE = 100
LINKEDIN_BRAZIL_GEO_ID = "106057199"


def _f_tpr_from_hours(hours_old=None):
    """Converte a janela em horas para o parâmetro público f_TPR do LinkedIn."""
    if hours_old is None:
        return "r604800"
    try:
        hours = float(hours_old)
    except (TypeError, ValueError):
        return "r604800"
    if not math.isfinite(hours) or hours <= 0:
        return "r604800"
    return f"r{max(3600, int(round(hours * 3600)))}"


def _inject_linkedin_search_params(params, scraper_input=None):
    """Aplica filtros públicos do LinkedIn sem depender da biblioteca JobSpy."""
    if not isinstance(params, dict):
        return params
    loc = str(
        (scraper_input and getattr(scraper_input, "location", None))
        or params.get("location", "")
        or ""
    ).casefold()
    if "brazil" in loc or "brasil" in loc or not loc:
        params["geoId"] = LINKEDIN_BRAZIL_GEO_ID
    hours_old = getattr(scraper_input, "hours_old", None) if scraper_input is not None else None
    if hours_old is not None or not params.get("f_TPR"):
        params["f_TPR"] = _f_tpr_from_hours(hours_old)
    params["sortBy"] = "DD"
    if (scraper_input and getattr(scraper_input, "easy_apply", False)) or _CURRENT_EASY_APPLY:
        params["f_AL"] = "true"
    else:
        params.pop("f_AL", None)
    if _CURRENT_PASS_F_WT:
        params["f_WT"] = str(_CURRENT_PASS_F_WT)
    else:
        params.pop("f_WT", None)
    return params

# Importações condicionais para permitir que módulos de validação/testes importem
# funções utilitárias (ex: normalize_linkedin_job) mesmo em ambientes de CI leves
# onde pandas e jobspy não estão instalados no catálogo principal.
try:
    import pandas as pd
except ImportError:
    pd = None

def _workplace_type_from_text(value):
    """Converte o selo de modalidade da página do LinkedIn para o modelo interno."""
    text = re.sub(r"\s+", " ", str(value or "")).strip().casefold()
    if not text:
        return ""
    if re.search(r"\b(remote|remoto|home office|work from home|wfh|teletrabalho)\b", text):
        return "remote"
    if re.search(r"\b(hybrid|híbrido|hibrido)\b", text):
        return "hybrid"
    if re.search(r"\b(on[\s-]?site|onsite|presencial|in office|no escritório|no escritorio)\b", text):
        return "on-site"
    return ""


class _WorkplaceInsightParser(HTMLParser):
    """Extrai texto apenas dos elementos de insight/modalidade do cartão da vaga."""
    _MARKERS = ("job-insight", "workplace", "work-from-home")
    _VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._active_depth = 0
        self._buffer = []
        self.insights = []

    def handle_starttag(self, tag, attrs):
        attributes = {
            str(name).casefold(): str(value or "")
            for name, value in attrs
        }
        marker_text = " ".join(
            attributes.get(name, "")
            for name in ("class", "data-test-id", "data-testid", "aria-label")
        ).casefold()
        is_container = (
            any(marker in marker_text for marker in self._MARKERS)
            or bool(_workplace_type_from_text(attributes.get("aria-label")))
        )
        if str(tag).casefold() in self._VOID_TAGS:
            return
        if self._active_depth:
            self._active_depth += 1
        elif is_container:
            self._active_depth = 1
            self._buffer = []

    def handle_data(self, data):
        if self._active_depth:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if str(tag).casefold() in self._VOID_TAGS:
            return
        if not self._active_depth:
            return
        self._active_depth -= 1
        if self._active_depth == 0:
            text = " ".join(self._buffer)
            if text.strip():
                self.insights.append(text)
            self._buffer = []


def _extract_workplace_type_from_html(html):
    """Lê Remote/Hybrid/On-site no cartão público da vaga, sem usar a descrição."""
    if not html:
        return ""
    parser = _WorkplaceInsightParser()
    try:
        parser.feed(str(html))
        parser.close()
    except Exception:
        return ""
    for insight in parser.insights:
        workplace_type = _workplace_type_from_text(insight)
        if workplace_type:
            return workplace_type
    return ""


_APPLICATION_EASY_APPLY_RE = re.compile(
    r"\b(?:easy\s*apply|inapply|candidatura\s+simplificada|"
    r"aplicacao\s+simplificada|candidature\s+simplifiee|solicitud\s+sencilla)\b"
)
_APPLICATION_CTA_RE = re.compile(
    r"\b(?:apply|application|candidat\w*|candidate|inscrev\w*|submit)\b"
)
_APPLICATION_EXTERNAL_MARKERS = (
    r"\b(?:external\s+application|apply\s+externally|"
    r"apply\s+outside\s+(?:linkedin|the\s+platform))\b",
    r"\bapply\s+(?:on|via|through)\s+(?:the\s+)?"
    r"(?:company|employer)(?:'s)?\s+(?:website|site|portal)\b",
    r"\b(?:candidatura\s+externa|candidatar\s+se\s+externamente|"
    r"candidate\s+se\s+externamente)\b",
    r"\b(?:candidatar\s+se|candidate\s+se|inscreva\s+se|inscrever\s+se)\s+"
    r"(?:no|na|pelo|pela|atraves\s+(?:do|da))\s+"
    r"(?:site|portal)\s+(?:da|do)\s+empresa\b",
    r"\b(?:inscreva\s+se|candidate\s+se|candidatar\s+se)\s+diretamente\s+"
    r"(?:no|na)\s+(?:site|portal)\s+(?:da|do)\s+empresa\b",
)
_APPLICATION_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


def _normalize_application_text(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold().replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", text).strip()


_APPLICATION_IGNORED_MARKERS = (
    "similar-jobs", "similar", "carousel", "recommended-jobs", "recommended",
    "related-jobs", "related", "contextual-sign-in", "sign-in-modal",
)
_APPLICATION_TOP_CARD_MARKERS = (
    "top-card-layout", "top-card", "topcard", "unified-top-card"
)
_APPLICATION_APPLY_BUTTON_MARKERS = (
    "apply-button", "jobs-apply-button", "apply-link"
)

_EASY_APPLY_TRACKING_RE = re.compile(
    r"apply-link-(?:simple_)?onsite", re.IGNORECASE
)
_EXTERNAL_TRACKING_RE = re.compile(
    r"apply-link-offsite", re.IGNORECASE
)
_EXTERNAL_MODAL_RE = re.compile(
    r"job-details-topcard-apply-modal|apply-modal", re.IGNORECASE
)
_EXTERNAL_SVG_RE = re.compile(
    r"apply-button__offsite-apply-icon-svg|offsite-apply", re.IGNORECASE
)


class _ApplicationCTAParser(HTMLParser):
    """Captures text/attributes from apply controls, never from job prose or similar cards."""

    _CONTROL_TAGS = {"a", "button"}
    _CONTROL_MARKERS = ("apply", "application", "candidate")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._elements = []
        self._active_controls = []
        self.controls = []
        self._ignored_depth = 0
        self._top_card_depth = 0

    def handle_starttag(self, tag, attrs):
        tag_name = str(tag).casefold()
        attributes = {
            str(name).casefold(): str(value or "")
            for name, value in attrs
        }
        markers = " ".join(
            attributes.get(name, "")
            for name in (
                "class", "id", "data-control-name", "data-tracking-control-name",
                "data-test-id", "data-testid", "data-modal", "data-svg-class-name",
                "data-impression-id", "trk", "aria-label", "title", "role",
            )
        ).casefold()
        is_void = tag_name in _APPLICATION_VOID_TAGS

        is_ignored_start = any(m in markers for m in _APPLICATION_IGNORED_MARKERS)
        if is_ignored_start and not is_void:
            self._ignored_depth += 1

        is_top_card_start = any(m in markers for m in _APPLICATION_TOP_CARD_MARKERS)
        if is_top_card_start and not is_void:
            self._top_card_depth += 1

        if self._ignored_depth > 0:
            if not is_void:
                self._elements.append({
                    "tag": tag_name,
                    "control": None,
                    "ignored_start": is_ignored_start,
                    "top_card_start": False,
                })
            return

        for active in self._active_controls:
            for k, v in attributes.items():
                active["all_attributes"].setdefault(k, []).append(v)

        is_apply_button = any(m in markers for m in _APPLICATION_APPLY_BUTTON_MARKERS)
        in_top_card = self._top_card_depth > 0

        is_control = (
            tag_name in self._CONTROL_TAGS
            or attributes.get("role", "").casefold() == "button"
            or any(marker in markers for marker in self._CONTROL_MARKERS)
        )
        control = {
            "tag": tag_name,
            "attributes": attributes,
            "all_attributes": {k: [v] for k, v in attributes.items()},
            "text": [],
            "in_top_card": in_top_card,
            "is_apply_button": is_apply_button,
        } if is_control else None

        if control:
            self._active_controls.append(control)
        if not is_void:
            self._elements.append({
                "tag": tag_name,
                "control": control,
                "ignored_start": False,
                "top_card_start": is_top_card_start,
            })
        elif control:
            self._finish_control(control)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if str(tag).casefold() not in _APPLICATION_VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self._ignored_depth > 0:
            return
        for control in self._active_controls:
            control["text"].append(data)

    def handle_endtag(self, tag):
        tag_name = str(tag).casefold()
        if tag_name in _APPLICATION_VOID_TAGS:
            return
        for index in range(len(self._elements) - 1, -1, -1):
            if self._elements[index]["tag"] != tag_name:
                continue
            closing = self._elements[index:]
            del self._elements[index:]
            for element in reversed(closing):
                if element.get("ignored_start"):
                    self._ignored_depth = max(0, self._ignored_depth - 1)
                if element.get("top_card_start"):
                    self._top_card_depth = max(0, self._top_card_depth - 1)
                control = element.get("control")
                if control:
                    self._finish_control(control)
            return

    def _finish_control(self, control):
        for index in range(len(self._active_controls) - 1, -1, -1):
            if self._active_controls[index] is control:
                del self._active_controls[index]
                break
        self.controls.append(control)


def _is_verified_external_apply_url(value):
    try:
        url = str(value or "").strip()
        parsed = urlsplit("https:" + url if url.startswith("//") else url)
    except ValueError:
        return False
    host = (parsed.hostname or "").casefold().rstrip(".")
    if parsed.scheme.casefold() not in {"http", "https"} or not host:
        return False
    # LinkedIn short links are not proof of the final employer destination.
    linkedin_hosts = ("linkedin.com", "linkedin.cn", "lnkd.in")
    if any(host == domain or host.endswith("." + domain) for domain in linkedin_hosts):
        return False
    return True


def _extract_application_evidence_from_html(html):
    """Classify a job only from explicit application controls in its detail HTML."""
    unknown = ("unknown", False, "no_public_evidence")
    if not html:
        return unknown

    parser = _ApplicationCTAParser()
    try:
        parser.feed(str(html))
        parser.close()
    except Exception:
        return unknown

    apply_controls = [c for c in parser.controls if c.get("is_apply_button")]
    if apply_controls:
        top_apply = [c for c in apply_controls if c.get("in_top_card")]
        candidate_controls = top_apply if top_apply else apply_controls
    else:
        top_card_controls = [c for c in parser.controls if c.get("in_top_card")]
        candidate_controls = top_card_controls if top_card_controls else parser.controls

    signals = set()
    evidence = set()
    for control in candidate_controls:
        attributes = control["attributes"]
        all_attr_values = []
        for values in control.get("all_attributes", {}).values():
            all_attr_values.extend(values)
        all_attrs_combined = " ".join(all_attr_values).casefold()

        label = _normalize_application_text(
            " ".join(
                control["text"]
                + [
                    attributes.get(name, "")
                    for name in (
                        "aria-label", "title", "data-control-name",
                        "data-tracking-control-name", "data-test-id", "data-testid",
                        "class", "value", "name",
                    )
                ]
            )
        )
        has_easy_apply_attr = bool(_EASY_APPLY_TRACKING_RE.search(all_attrs_combined))
        has_easy_apply_text = bool(_APPLICATION_EASY_APPLY_RE.search(label))
        if has_easy_apply_attr or has_easy_apply_text:
            signals.add("easy_apply")
            evidence.add("easy_apply_badge")

        has_external_attr = (
            bool(_EXTERNAL_TRACKING_RE.search(all_attrs_combined))
            or bool(_EXTERNAL_MODAL_RE.search(all_attrs_combined))
            or bool(_EXTERNAL_SVG_RE.search(all_attrs_combined))
        )
        explicit_external = any(
            re.search(pattern, label) for pattern in _APPLICATION_EXTERNAL_MARKERS
        )
        external_link = (
            bool(_APPLICATION_CTA_RE.search(label))
            and _is_verified_external_apply_url(attributes.get("href"))
        )
        if has_external_attr or explicit_external:
            signals.add("external")
            evidence.add("external_apply_marker")
        elif external_link:
            signals.add("external")
            evidence.add("external_apply_link")

    if len(signals) > 1:
        return ("unknown", False, "conflicting_signals")
    if signals == {"easy_apply"}:
        return ("easy_apply", True, "easy_apply_badge")
    if signals == {"external"}:
        evidence_type = (
            "external_apply_marker"
            if "external_apply_marker" in evidence
            else "external_apply_link"
        )
        return ("external", True, evidence_type)
    return unknown


_EXPLICIT_WORKPLACE_PATTERNS = {
    "remote": (
        r"\b100\s*%\s*(?:remot[oae]|home[\s-]?office)\b",
        r"\bfully[\s-]+remote\b",
        r"\bwork[\s-]+from[\s-]+home\b",
        r"\bwork[\s-]+(?:from\s+)?anywhere\b",
        r"\bremote\s+flexibility\b",
        r"\bremote\s*,\s*full[\s-]?time\b",
        r"\bfull[\s-]?time\s*,\s*remote\b",
        r"\bremote\s*(?:in|from|across|\-|\,|\||\()\s*brazil\b",
        r"\bremote\s+(?:role|position|opportunity|job|work)\b",
        r"\b(?:role|position|opportunity|job)\s*[:\-]?\s*100\s*%\s*remote\b",
        r"\b(?:work\s+model|work\s+mode|workplace\s+type|workplace|location|local|job\s+type|regime|modalidade|modelo)(?:\s+de\s+trabalho)?\s*[:\-]?\s*(?:remot[oae]|home[\s-]?office)\b",
        r"\baux[ií]lio\s+home[\s-]?office\b",
    ),
    "hybrid": (
        r"\b100\s*%\s*h[ií]brid[oa]\b",
        r"\b(?:work\s+model|work\s+mode|workplace\s+type|workplace|location|local|job\s+type|regime|modalidade|modelo)(?:\s+de\s+trabalho)?\s*[:\-]?\s*(?:h[ií]brid[oa]|hybrid)\b",
        r"\bhybrid\s+(?:role|position|opportunity|job|work|workplace|model)\b",
    ),
    "on-site": (
        r"\b100\s*%\s*(?:presencial|on[\s-]?site)\b",
        r"\b(?:work\s+model|work\s+mode|workplace\s+type|workplace|location|local|job\s+type|regime|modalidade|modelo)(?:\s+de\s+trabalho)?\s*[:\-]?\s*(?:presencial|on[\s-]?site)\b",
        r"\bon[\s-]?site\s+(?:role|position|opportunity|job|work|workplace|model)\b",
    ),
}


def _explicit_workplace_type_from_description(description):
    """Classifica somente declarações textuais explícitas e não ambíguas."""
    text = re.sub(r"\s+", " ", str(description or "")).strip().casefold()
    if not text:
        return ""

    # Seções de benefícios (ex: vale-transporte), encontros ocasionais ou negações
    # não devem anular a declaração de trabalho remoto.
    text_for_onsite = text
    text_for_onsite = re.sub(
        r"\bvale[\s-]?transporte\b[^\.\n;]*", " ", text_for_onsite
    )
    text_for_onsite = re.sub(
        r"\b(?:encontros?|eventos?|visitas?|reuni[oõ]es?|treinamentos?|integra[cç][aã]o)\s+presenciais?\b",
        " ",
        text_for_onsite,
    )
    text_for_onsite = re.sub(
        r"\b(?:n[aã]o|dispensa|sem)\s+(?:[eé]|ser[aá]|necessidade|atua[cç][aã]o)?\s*presencial\b",
        " ",
        text_for_onsite,
    )

    mentioned = set()
    if re.search(
        r"\b(?:remot[oae]|home[\s-]?office|fully[\s-]+remote|work[\s-]+from[\s-]+home|"
        r"work[\s-]+(?:from\s+)?anywhere|remote\s+flexibility|aux[ií]lio\s+home[\s-]?office)\b",
        text,
    ):
        mentioned.add("remote")
    if re.search(r"\b(?:h[ií]brid[oa]|hybrid)\b", text):
        mentioned.add("hybrid")
    if re.search(r"\b(?:presencial|on[\s-]?site|onsite)\b", text_for_onsite):
        mentioned.add("on-site")
    if len(mentioned) > 1:
        return ""

    matches = [
        workplace_type
        for workplace_type, patterns in _EXPLICIT_WORKPLACE_PATTERNS.items()
        if any(re.search(pattern, text) for pattern in patterns)
    ]
    return matches[0] if len(matches) == 1 else ""


def _is_linkedin_job_detail_url(url, job_id):
    """Recognize a LinkedIn job-detail URL regardless of query or trailing slash."""
    try:
        parsed = urlsplit(str(url or ""))
    except ValueError:
        return False

    hostname = (parsed.hostname or "").casefold().rstrip(".")
    if parsed.scheme.casefold() not in {"http", "https"} or not hostname:
        return False
    if hostname != "linkedin.com" and not hostname.endswith(".linkedin.com"):
        return False

    match = re.fullmatch(r"/jobs/view/(\d+)/?", parsed.path, re.IGNORECASE)
    return bool(match and match.group(1) == str(job_id))


def _fetch_details_with_workplace_capture(session, job_id, fetch_details):
    """Capture and parse the detail response used by JobSpy itself."""
    captured = {}
    job_key = str(job_id or "").strip()
    if job_key:
        CAPTURED_LINKEDIN_WORKPLACE.pop(job_key, None)
        CAPTURED_LINKEDIN_APPLICATION.pop(job_key, None)
    original_get = session.get

    def _capture_get(url, *args, **kwargs):
        response = original_get(url, *args, **kwargs)
        response_url = getattr(response, "url", "")
        if response_url and _is_linkedin_job_detail_url(response_url, job_id):
            captured["html"] = getattr(response, "text", "")
        return response

    session.get = _capture_get
    try:
        details = fetch_details() or {}
    finally:
        session.get = original_get

    html = captured.get("html", "")
    workplace_type = _extract_workplace_type_from_html(html)
    if job_key and workplace_type:
        CAPTURED_LINKEDIN_WORKPLACE[job_key] = workplace_type
    if job_key:
        CAPTURED_LINKEDIN_APPLICATION[job_key] = (
            _extract_application_evidence_from_html(html)
        )
    return details


MAX_LINKEDIN_RETRY_WAIT_SECONDS = 30.0


def _linkedin_retry_wait(resp, attempt, max_wait=MAX_LINKEDIN_RETRY_WAIT_SECONDS):
    """Retorna o tempo de espera para HTTP 429 limitado ao teto operacional."""
    headers = getattr(resp, "headers", None) or {}
    retry_after = headers.get("Retry-After")
    if retry_after and str(retry_after).strip().isdigit():
        return float(min(max_wait, float(str(retry_after).strip())))
    return float(min(max_wait, 5.0 * (2 ** attempt)))


try:
    from jobspy import scrape_jobs
    from jobspy.linkedin import LinkedIn
    import jobspy.linkedin as jl

    # Configura atraso adaptativo entre páginas (2.5s a 3.0s) para evitar 429
    LinkedIn.delay = (2.5, 3.0)


    # O JobSpy já abre a página de detalhes quando fetch_description=True.
    # Capturamos o HTML dessa mesma requisição para ler o selo de modalidade,
    # evitando uma segunda chamada à vaga e sem depender de login/cookies.
    _orig_linkedin_fetch_details = LinkedIn._fetch_details

    def _patched_linkedin_fetch_details(self, job_id):
        return _fetch_details_with_workplace_capture(
            self.session,
            job_id,
            lambda: _orig_linkedin_fetch_details(self, job_id),
        )

    LinkedIn._fetch_details = _patched_linkedin_fetch_details

    # Injeta parâmetros otimizados nas buscas públicas do LinkedIn
    if hasattr(LinkedIn, "_search_params"):
        _orig_linkedin_search_params = LinkedIn._search_params

        def _patched_linkedin_search_params(self):
            params = _orig_linkedin_search_params(self)
            return _inject_linkedin_search_params(params, self.scraper_input)

        LinkedIn._search_params = _patched_linkedin_search_params

    # Interceptador resiliente para tratar HTTP 429 com backoff exponencial e Retry-After
    if hasattr(jl, "create_session"):
        _orig_create_session = jl.create_session

        def _resilient_create_session(session, scraper_input, headers=None):
            sess = _orig_create_session(session, scraper_input, headers)
            orig_get = sess.get

            def _resilient_get(url, *args, **kwargs):
                if "jobs-guest/jobs/api/seeMoreJobPostings/search" in str(url):
                    params = kwargs.setdefault("params", {})
                    _inject_linkedin_search_params(params, scraper_input)
                max_retries = 3
                for attempt in range(max_retries):
                    resp = orig_get(url, *args, **kwargs)
                    if resp.status_code == 429:
                        if _time_budget_exhausted():
                            return resp
                        wait_time = _linkedin_retry_wait(resp, attempt)
                        print(
                            f"  [LinkedIn Throttling] HTTP 429 detectado no start={kwargs.get('params', {}).get('start', '?')}. "
                            f"Aplicando backoff de {wait_time:.1f}s (tentativa {attempt + 1}/{max_retries})..."
                        )
                        time.sleep(wait_time)
                        continue
                    return resp
                return resp

            sess.get = _resilient_get
            return sess

        jl.create_session = _resilient_create_session
except ImportError:
    scrape_jobs = None
    LinkedIn = None


def clean_value(val):
    """Limpa nulos e tipos não serializáveis."""
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return ""
    if pd is not None and pd.isna(val):
        return ""
    if str(val) in ("NaT", "nan", "NaN"):
        return ""
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


_ANONYMOUS_COMPANY_NAMES = {
    "",
    "empresa nao informada",
    "empresa confidencial",
    "confidencial",
    "nao informado",
    "nao informada",
    "empresa anonima",
    "anonimo",
    "anonima",
}


def _normalize_company_name(name):
    """Normaliza nome da empresa para cálculo do teto contra monopólio de agregadores."""
    clean = unicodedata.normalize("NFKD", str(name or ""))
    clean = "".join(c for c in clean if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", clean).strip().casefold()


def normalize_linkedin_job(
    raw_job,
    *,
    query_filter_easy_apply=False,
    query_filter_workplace_type=None,
):
    """
    Converte o registro bruto do JobSpy para a estrutura padronizada
    do projeto 'Todas as Vagas'.
    """
    raw_url = clean_value(raw_job.get("job_url")) or ""
    native_id = clean_value(raw_job.get("id")) or ""
    job_id = None
    if "view/" in raw_url:
        job_id = raw_url.split("view/")[1].split("/")[0].split("?")[0]
    elif native_id:
        job_id = str(native_id).replace("li-", "")

    if job_id:
        url = f"https://www.linkedin.com/jobs/view/{job_id}"
        native_id = f"li-{job_id}"
    else:
        url = raw_url

    title = clean_value(raw_job.get("title")) or "Vaga sem título"
    company = clean_value(raw_job.get("company")) or "Empresa não informada"
    location = clean_value(raw_job.get("location")) or "Brazil"

    # Search terms and generic JobSpy fields are not workplace evidence.
    # Accept detail-page badge, verified override, native query filter (f_WT), or explicit text.
    workplace_type = CAPTURED_LINKEDIN_WORKPLACE.get(str(job_id or ""))
    workplace_evidence = "linkedin_badge" if workplace_type else ""
    if not workplace_type:
        workplace_type = VERIFIED_WORKPLACE_OVERRIDES.get(str(job_id or ""))
        if workplace_type:
            workplace_evidence = "manual_override"
    if not workplace_type and query_filter_workplace_type:
        workplace_type = query_filter_workplace_type
        workplace_evidence = "query_filter_f_WT"
    if not workplace_type:
        workplace_type = _explicit_workplace_type_from_description(
            raw_job.get("description")
        )
        if workplace_type:
            workplace_evidence = "description_explicit"

    application_type, application_verified, application_evidence = (
        CAPTURED_LINKEDIN_APPLICATION.get(
            str(job_id or ""), ("unknown", False, "no_public_evidence")
        )
    )
    if str(job_id or "") in VERIFIED_APPLICATION_OVERRIDES:
        application_type, application_verified, application_evidence = (
            VERIFIED_APPLICATION_OVERRIDES[str(job_id)]
        )
    elif query_filter_easy_apply and application_type == "unknown":
        application_type = "easy_apply"
        application_verified = True
        application_evidence = "query_filter_f_AL"

    # Data de publicação
    date_posted = clean_value(raw_job.get("date_posted")) or ""
    if date_posted and "T" not in str(date_posted):
        date_posted = f"{date_posted}T00:00:00Z"

    # Salário
    min_amount = clean_value(raw_job.get("min_amount"))
    max_amount = clean_value(raw_job.get("max_amount"))
    currency = clean_value(raw_job.get("currency")) or "BRL"

    return {
        "source": "linkedin",
        "sourceLabel": "LinkedIn",
        "native_id": str(native_id),
        "title": str(title).strip(),
        "company": str(company).strip(),
        "url": url,
        "location": location,
        "workplaceType": workplace_type,
        "workplaceVerified": bool(workplace_type),
        "workplaceEvidence": workplace_evidence,
        "applicationType": application_type,
        "applicationVerified": application_verified,
        "applicationEvidence": application_evidence,
        "publishedAt": date_posted,
        "collectedAt": datetime.now(timezone.utc).isoformat(),
        "salaryMin": float(min_amount) if min_amount else None,
        "salaryMax": float(max_amount) if max_amount else None,
        "currency": currency if (min_amount or max_amount) else None,
        # A descrição não é publicada neste snapshot; é usada apenas para enriquecer o JobSpy.
        "description": "",
    }



def _snapshot_job_key(job):
    native_id = str(job.get("native_id") or "").strip().casefold().removeprefix("li-")
    return f"id:{native_id}" if native_id else f"url:{str(job.get('url') or '').strip()}"


def merge_previous_snapshot(collected, previous_path, keep_days, now=None):
    """Acrescenta vagas recentes do snapshot anterior que esta coleta não trouxe.

    A coleta diária pede só as últimas horas; sem isso, cada execução
    substituiria o catálogo inteiro. Vagas novas prevalecem, mas preservam
    evidências mais fortes de modalidade/candidatura já verificadas no
    snapshot anterior; do snapshot anterior ficam só as publicadas há até
    ``keep_days`` dias.
    """
    if not keep_days or keep_days <= 0:
        return collected, 0
    try:
        with open(previous_path, encoding="utf-8") as handle:
            previous = json.load(handle).get("jobs") or []
    except (OSError, ValueError, AttributeError):
        return collected, 0
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=keep_days)).isoformat()
    previous_by_key = {}
    for prev_job in previous:
        if isinstance(prev_job, dict):
            previous_by_key.setdefault(_snapshot_job_key(prev_job), prev_job)

    merged_collected = []
    seen = set()
    for item in collected:
        key = _snapshot_job_key(item)
        seen.add(key)
        prev = previous_by_key.get(key)
        if prev is not None and isinstance(item, dict):
            enriched = dict(item)
            new_wp_prio = WORKPLACE_EVIDENCE_PRIORITY.get(
                str(enriched.get("workplaceEvidence") or ""), 0
            )
            old_wp_prio = WORKPLACE_EVIDENCE_PRIORITY.get(
                str(prev.get("workplaceEvidence") or ""), 0
            )
            if (
                prev.get("workplaceType")
                and prev.get("workplaceVerified") is True
                and (not enriched.get("workplaceType") or old_wp_prio > new_wp_prio)
            ):
                enriched["workplaceType"] = prev["workplaceType"]
                enriched["workplaceVerified"] = True
                enriched["workplaceEvidence"] = prev.get("workplaceEvidence") or ""

            new_app_prio = APPLICATION_EVIDENCE_PRIORITY.get(
                str(enriched.get("applicationEvidence") or ""), 0
            )
            old_app_prio = APPLICATION_EVIDENCE_PRIORITY.get(
                str(prev.get("applicationEvidence") or ""), 0
            )
            if (
                prev.get("applicationType")
                and prev.get("applicationType") != "unknown"
                and prev.get("applicationVerified") is True
                and (
                    enriched.get("applicationType") in (None, "", "unknown")
                    or old_app_prio > new_app_prio
                )
            ):
                enriched["applicationType"] = prev["applicationType"]
                enriched["applicationVerified"] = True
                enriched["applicationEvidence"] = prev.get("applicationEvidence") or ""
            merged_collected.append(enriched)
        else:
            merged_collected.append(item)

    kept = []
    for job in previous:
        if not isinstance(job, dict):
            continue
        published = str(job.get("publishedAt") or "")
        if not published or published.replace("Z", "+00:00") < cutoff:
            continue
        key = _snapshot_job_key(job)
        if key in seen:
            continue
        seen.add(key)
        kept.append(job)
    return merged_collected + kept, len(kept)


def _raw_linkedin_job_key(raw):
    """Build a tracking-independent key for one LinkedIn ad."""
    native_id = str(clean_value(raw.get("id")) or "").strip()
    if native_id:
        return f"id:{native_id.casefold().removeprefix('li-')}"

    raw_url = str(clean_value(raw.get("job_url")) or "").strip()
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        parsed = None
    if parsed:
        match = re.fullmatch(r"/jobs/view/(\d+)/?", parsed.path, re.IGNORECASE)
        if match:
            return f"id:{match.group(1)}"
        if parsed.hostname:
            return (
                f"url:{parsed.hostname.casefold().rstrip('.')}:{parsed.path.rstrip('/')}"
            )

    title = str(clean_value(raw.get("title")) or "").strip().casefold()
    company = str(clean_value(raw.get("company")) or "").strip().casefold()
    location = str(clean_value(raw.get("location")) or "").strip().casefold()
    return f"fallback:{title}::{company}::{location}"


def _scrape_jobs_in_pages(
    *, results_limit, max_results=JOBSPY_MAX_RESULTS_PER_QUERY, coverage=None, **kwargs
):
    """Paginate within one query budget; enforce the unique-run cap after deduplication."""
    requested_target = max(0, int(results_limit))
    pass_budget = max(0, int(max_results))
    query_target = min(requested_target, JOBSPY_MAX_RESULTS_PER_QUERY)
    target = min(query_target, pass_budget)
    clamped_by_query_limit = requested_target > JOBSPY_MAX_RESULTS_PER_QUERY
    clamped_by_pass_budget = query_target > pass_budget

    if target == 0:
        if coverage is not None:
            coverage.update({
                "requested_limit": requested_target,
                "effective_limit": 0,
                "pass_budget": pass_budget,
                "clamped_by_query_limit": clamped_by_query_limit,
                "clamped_by_pass_budget": clamped_by_pass_budget,
                "returned": 0,
                "pages": 0,
                "source_exhausted": True,
                "stopped_without_progress": False,
                "limit_reached": False,
            })
        return []

    batch_size = min(JOBSPY_BATCH_SIZE, target)
    max_pages = math.ceil(target / batch_size)
    records = []
    seen_keys = set()
    page_count = 0
    source_exhausted = False
    stopped_without_progress = False
    stopped_by_time_budget = False

    for page_number in range(max_pages):
        if _time_budget_exhausted():
            stopped_by_time_budget = True
            print("  -> Orçamento de tempo esgotado; nenhuma página nova será pedida.")
            break
        offset = page_number * batch_size
        page_kwargs = dict(kwargs)
        page_kwargs["results_wanted"] = min(batch_size, target - offset)
        page_kwargs["offset"] = offset
        print(
            f"  -> Lote {page_number + 1}/{max_pages} "
            f"(offset={offset}, limite={page_kwargs['results_wanted']})"
        )
        df = scrape_jobs(**page_kwargs)
        page_count += 1
        if df is None or df.empty:
            source_exhausted = True
            break

        batch = df.to_dict(orient="records")
        if not batch:
            source_exhausted = True
            break

        new_records = 0
        for raw in batch:
            key = _raw_linkedin_job_key(raw)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            records.append(raw)
            new_records += 1

        print(
            f"     Página retornou {len(batch)} vagas brutas; "
            f"{new_records} novas; total único acumulado={len(records)}."
        )

        if len(batch) == 0:
            source_exhausted = True
            break
        if new_records == 0:
            stopped_without_progress = True
            break
        if len(records) >= target:
            break
        if page_number < max_pages - 1:
            time.sleep(2)
    else:
        if len(batch) < page_kwargs["results_wanted"]:
            source_exhausted = True

    collected = records[:target]
    # Atingir todas as páginas da janela pedida é um limite mesmo se
    # deduplicação reduzir a quantidade única abaixo do alvo.
    limit_reached = (
        (len(records) >= target or (page_count >= max_pages and not source_exhausted))
        and not stopped_without_progress
        and not stopped_by_time_budget
    )
    if coverage is not None:
        coverage.update({
            "requested_limit": requested_target,
            "effective_limit": target,
            "pass_budget": pass_budget,
            "clamped_by_query_limit": clamped_by_query_limit,
            "clamped_by_pass_budget": clamped_by_pass_budget,
            "returned": len(collected),
            "pages": page_count,
            "source_exhausted": source_exhausted,
            "stopped_without_progress": stopped_without_progress,
            "stopped_by_time_budget": stopped_by_time_budget,
            "limit_reached": limit_reached,
        })
    return collected


def build_linkedin_search_params(
    location="Brazil",
    easy_apply=False,
    f_wt=None,
    hours_old=None,
):
    """Gera parâmetros canônicos de busca pública do LinkedIn."""
    params = {"location": location}
    loc = str(location or "").casefold()
    if "brazil" in loc or "brasil" in loc or not loc:
        params["geoId"] = LINKEDIN_BRAZIL_GEO_ID
    params["f_TPR"] = _f_tpr_from_hours(hours_old)
    params["sortBy"] = "DD"
    if easy_apply:
        params["f_AL"] = "true"
    if f_wt:
        params["f_WT"] = str(f_wt)
    return params


def collect_linkedin(
    terms=None,
    location="Brazil",
    results_limit=DEFAULT_RESULTS_LIMIT,
    remote_results_limit=DEFAULT_REMOTE_RESULTS_LIMIT,
    hours_old=DEFAULT_HOURS_OLD,
    out_path="docs/data/linkedin_vagas.json",
    include_remote_pass=True,
    include_hybrid_pass=False,
    hybrid_results_limit=None,
    easy_apply=False,
    max_jobs_per_company=MAX_JOBS_PER_COMPANY,
    priority_terms=None,
    merge_previous_days=0,
):
    if scrape_jobs is None:
        raise RuntimeError("A biblioteca 'python-jobspy' é necessária para executar collect_linkedin")

    global _CURRENT_EASY_APPLY, _DEADLINE
    prev_easy_apply = _CURRENT_EASY_APPLY
    prev_deadline = _DEADLINE
    _CURRENT_EASY_APPLY = bool(easy_apply)
    budget_minutes = _time_budget_minutes()
    _DEADLINE = time.monotonic() + budget_minutes * 60 if budget_minutes else None
    try:
        return _collect_linkedin_impl(
            terms=terms,
            location=location,
            results_limit=results_limit,
            remote_results_limit=remote_results_limit,
            hours_old=hours_old,
            out_path=out_path,
            include_remote_pass=include_remote_pass,
            include_hybrid_pass=include_hybrid_pass,
            hybrid_results_limit=hybrid_results_limit,
            easy_apply=easy_apply,
            max_jobs_per_company=max_jobs_per_company,
            priority_terms=priority_terms,
            merge_previous_days=merge_previous_days,
            budget_minutes=budget_minutes,
        )
    finally:
        _CURRENT_EASY_APPLY = prev_easy_apply
        _DEADLINE = prev_deadline


def _collect_linkedin_impl(
    *,
    terms=None,
    location="Brazil",
    results_limit=DEFAULT_RESULTS_LIMIT,
    remote_results_limit=DEFAULT_REMOTE_RESULTS_LIMIT,
    hours_old=DEFAULT_HOURS_OLD,
    out_path="docs/data/linkedin_vagas.json",
    include_remote_pass=True,
    include_hybrid_pass=False,
    hybrid_results_limit=None,
    easy_apply=False,
    max_jobs_per_company=MAX_JOBS_PER_COMPANY,
    priority_terms=None,
    merge_previous_days=0,
    budget_minutes=None,
):
    print(f"[Tempo] Orçamento da coleta: {budget_minutes or 'sem limite'} min.")
    requested_general_limit = max(0, int(results_limit))
    requested_remote_limit = max(0, int(remote_results_limit))
    CAPTURED_LINKEDIN_WORKPLACE.clear()
    CAPTURED_LINKEDIN_APPLICATION.clear()
    filter_mode_label = (
        "Candidatura Simplificada (Easy Apply via f_AL=true)"
        if easy_apply
        else "sem filtro por candidatura (aberta)"
    )
    print("=== [LinkedIn Jobs Collector] Iniciando coleta pública aberta ===")
    print(
        f"Critérios: Localização='{location}' (geoId={LINKEDIN_BRAZIL_GEO_ID}), "
        f"Horas={hours_old} (~{hours_old//24} dias), modo={filter_mode_label}."
    )
    print(
        f"[Limites] Busca geral solicitada={requested_general_limit}; "
        f"candidatos na busca por palavras de modalidade="
        f"{requested_remote_limit if include_remote_pass else 0}; "
        f"máximo por consulta={JOBSPY_MAX_RESULTS_PER_QUERY}; "
        f"teto agregado={MAX_UNIQUE_RESULTS_PER_RUN} vagas únicas; "
        f"teto por empresa={max_jobs_per_company or 'ilimitado'}."
    )

    all_jobs_dict = {}
    collection_errors = []
    pass_coverage = []
    company_counts = {}

    def scrape_pass(name, limit, max_results=JOBSPY_MAX_RESULTS_PER_QUERY, f_wt=None, **kwargs):
        global _CURRENT_PASS_F_WT
        prev_f_wt = _CURRENT_PASS_F_WT
        _CURRENT_PASS_F_WT = f_wt
        try:
            coverage = {}
            remaining_unique_before_pass = (
                MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)
            )
            records = _scrape_jobs_in_pages(
                results_limit=limit,
                max_results=max_results,
                coverage=coverage,
                **kwargs,
            )
            coverage["name"] = name
            coverage["remaining_unique_before_pass"] = remaining_unique_before_pass
            pass_coverage.append(coverage)

            if coverage["effective_limit"] < coverage["requested_limit"]:
                reasons = []
                if coverage["clamped_by_query_limit"]:
                    reasons.append(
                        f"limite por consulta ({JOBSPY_MAX_RESULTS_PER_QUERY})"
                    )
                if coverage["clamped_by_pass_budget"]:
                    reasons.append(
                        f"orçamento da busca ({coverage['pass_budget']})"
                    )
                print(
                    f"  [Aviso] Busca '{name}': solicitado="
                    f"{coverage['requested_limit']}, efetivo="
                    f"{coverage['effective_limit']} ({' e '.join(reasons)})."
                )
            if coverage.get("limit_reached"):
                print(
                    f"  [Aviso] A busca '{name}' atingiu seu limite efetivo de "
                    f"{coverage['effective_limit']} resultados; podem existir "
                    f"vagas fora do lote consultado."
                )
            if coverage.get("stopped_by_time_budget"):
                print(
                    f"  [Aviso] A busca '{name}' foi interrompida pelo orçamento de tempo; snapshot parcial."
                )
            if coverage.get("stopped_without_progress"):
                print(
                    f"  [Aviso] A busca '{name}' parou sem novos IDs; cobertura potencialmente incompleta."
                )
            return records
        finally:
            _CURRENT_PASS_F_WT = prev_f_wt

    def add_records(
        records,
        *,
        pass_name,
        query_filter_easy_apply=False,
        query_filter_workplace_type=None,
    ):
        added = 0
        duplicates = 0
        workplace_enriched_duplicates = 0
        skipped_after_unique_cap = 0
        skipped_company_cap = 0
        for raw in records:
            normalized = normalize_linkedin_job(
                raw,
                query_filter_easy_apply=query_filter_easy_apply,
                query_filter_workplace_type=query_filter_workplace_type,
            )
            job_key = (
                normalized["native_id"]
                or normalized["url"]
                or f"{normalized['title']}::{normalized['company']}::{normalized['location']}"
            ).casefold()
            existing = all_jobs_dict.get(job_key)
            if existing is not None:
                duplicates += 1
                same_listing = (
                    bool(existing.get("native_id"))
                    and existing.get("native_id") == normalized.get("native_id")
                ) or (
                    bool(existing.get("url"))
                    and existing.get("url") == normalized.get("url")
                )
                old_evidence = str(existing.get("workplaceEvidence") or "")
                new_evidence = str(normalized.get("workplaceEvidence") or "")
                old_priority = WORKPLACE_EVIDENCE_PRIORITY.get(old_evidence, 0)
                new_priority = WORKPLACE_EVIDENCE_PRIORITY.get(new_evidence, 0)
                should_enrich_workplace = (
                    same_listing
                    and normalized.get("workplaceType")
                    and normalized.get("workplaceVerified") is True
                    and new_priority > old_priority
                )
                if should_enrich_workplace:
                    existing["workplaceType"] = normalized["workplaceType"]
                    existing["workplaceVerified"] = True
                    existing["workplaceEvidence"] = new_evidence
                    workplace_enriched_duplicates += 1

                old_app_evidence = str(existing.get("applicationEvidence") or "")
                new_app_evidence = str(normalized.get("applicationEvidence") or "")
                old_app_priority = APPLICATION_EVIDENCE_PRIORITY.get(old_app_evidence, 0)
                new_app_priority = APPLICATION_EVIDENCE_PRIORITY.get(new_app_evidence, 0)
                should_enrich_application = (
                    same_listing
                    and normalized.get("applicationType")
                    and normalized.get("applicationVerified") is True
                    and new_app_priority > old_app_priority
                )
                if should_enrich_application:
                    existing["applicationType"] = normalized["applicationType"]
                    existing["applicationVerified"] = True
                    existing["applicationEvidence"] = new_app_evidence
                continue
            if len(all_jobs_dict) >= MAX_UNIQUE_RESULTS_PER_RUN:
                skipped_after_unique_cap += 1
                continue

            company_key = _normalize_company_name(normalized.get("company"))
            if (
                max_jobs_per_company
                and company_key
                and company_key not in _ANONYMOUS_COMPANY_NAMES
                and company_counts.get(company_key, 0) >= max_jobs_per_company
            ):
                skipped_company_cap += 1
                continue

            all_jobs_dict[job_key] = normalized
            if company_key:
                company_counts[company_key] = company_counts.get(company_key, 0) + 1
            added += 1
        coverage = pass_coverage[-1] if pass_coverage else None
        if coverage is not None:
            coverage.update({
                "added_unique": added,
                "duplicates": duplicates,
                "workplace_enriched_duplicates": workplace_enriched_duplicates,
                "skipped_after_unique_cap": skipped_after_unique_cap,
                "skipped_company_cap": skipped_company_cap,
                "unique_count_after": len(all_jobs_dict),
                "unique_cap_reached": len(all_jobs_dict) >= MAX_UNIQUE_RESULTS_PER_RUN,
            })
        print(
            f"  -> Busca '{pass_name}': {added} novos anúncios únicos; "
            f"{duplicates} duplicatas; modalidades recuperadas em "
            f"{workplace_enriched_duplicates} duplicatas; "
            f"{skipped_company_cap} além do teto por empresa; "
            f"{skipped_after_unique_cap} novos registros além do teto; "
            f"total agregado={len(all_jobs_dict)}."
        )

    scrape_kwargs = {}
    if easy_apply:
        scrape_kwargs["easy_apply"] = True

    if terms:
        print(f"[Modo Direcionado] Consultando termos específicos ({len(terms)}): {terms}")
        for i, term in enumerate(terms, 1):
            if len(all_jobs_dict) >= MAX_UNIQUE_RESULTS_PER_RUN:
                print(
                    f"  [Aviso] Teto agregado de {MAX_UNIQUE_RESULTS_PER_RUN} "
                    "vagas únicas atingido; termos restantes não consultados."
                )
                break
            print(f"\n[{i}/{len(terms)}] Consultando LinkedIn para: '{term}'...")
            try:
                records = scrape_pass(
                    f"termo:{term}",
                    requested_general_limit,
                    site_name=["linkedin"],
                    search_term=term,
                    location=location,
                    hours_old=hours_old,
                    description_format="markdown",
                    fetch_description=True,
                    verbose=0,
                    **scrape_kwargs,
                )
                if records:
                    add_records(
                        records,
                        pass_name=f"termo:{term}",
                        query_filter_easy_apply=easy_apply,
                    )
                else:
                    print(f"  -> Nenhuma vaga encontrada para '{term}'.")
            except Exception as error:
                print(f"  [Aviso] Falha ao consultar '{term}': {error}")
                collection_errors.append(f"termo '{term}': {error}")
            if i < len(terms) and len(all_jobs_dict) < MAX_UNIQUE_RESULTS_PER_RUN:
                time.sleep(2)
    else:
        if priority_terms:
            print(
                f"\n[Fase 1] Consultando termos prioritários "
                f"({len(priority_terms)}): {priority_terms}"
            )
            for pterm in priority_terms:
                if len(all_jobs_dict) >= MAX_UNIQUE_RESULTS_PER_RUN:
                    print(
                        f"  [Aviso] Teto agregado de {MAX_UNIQUE_RESULTS_PER_RUN} "
                        "vagas únicas atingido; termos prioritários restantes não consultados."
                    )
                    break
                remaining = MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)
                pterm_budget = min(remaining, JOBSPY_BATCH_SIZE)
                time.sleep(2)
                try:
                    records = scrape_pass(
                        f"prioritario:{pterm}",
                        pterm_budget,
                        max_results=pterm_budget,
                        site_name=["linkedin"],
                        search_term=pterm,
                        location=location,
                        hours_old=hours_old,
                        description_format="markdown",
                        fetch_description=True,
                        verbose=0,
                        **scrape_kwargs,
                    )
                    if records:
                        add_records(
                            records,
                            pass_name=f"prioritario:{pterm}",
                            query_filter_easy_apply=easy_apply,
                        )
                    else:
                        print(f"  -> Nenhuma vaga encontrada para termo prioritário '{pterm}'.")
                except Exception as error:
                    print(f"  [Aviso] Falha ao consultar termo prioritário '{pterm}': {error}")
                    collection_errors.append(f"termo prioritário '{pterm}': {error}")

        remaining = MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)
        if requested_general_limit > 0 and remaining > 0:
            phase_label = "[Fase Geral]" if priority_terms else "[Fase 1/2]"
            print(
                f"\n{phase_label} Executando Varredura Aberta Geral "
                "(todo o Brasil, sem filtro de palavras-chave)..."
            )
            general_budget = min(remaining, requested_general_limit)
            try:
                records = scrape_pass(
                    "general",
                    requested_general_limit,
                    max_results=general_budget,
                    site_name=["linkedin"],
                    search_term=None,
                    location=location,
                    hours_old=hours_old,
                    description_format="markdown",
                    fetch_description=True,
                    verbose=0,
                    **scrape_kwargs,
                )
                if records:
                    add_records(
                        records,
                        pass_name="general",
                        query_filter_easy_apply=easy_apply,
                    )
                else:
                    print("  -> Nenhuma vaga encontrada na varredura geral.")
            except Exception as error:
                print(f"  [Aviso] Falha na varredura geral: {error}")
                collection_errors.append(f"busca geral: {error}")
        elif requested_general_limit > 0:
            print(
                f"  [Aviso] Varredura geral não executada: teto agregado de "
                f"{MAX_UNIQUE_RESULTS_PER_RUN} vagas únicas já atingido."
            )

        remaining = MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)
        if (
            include_remote_pass
            and requested_remote_limit > 0
            and remaining > 0
        ):
            time.sleep(2)
            print(
                "\n[Fase Final] Buscando candidatos por palavras de modalidade "
                "(remoto/remota/remote/home office; f_WT=2)..."
            )
            phase2_limit = min(remaining, JOBSPY_MAX_RESULTS_PER_QUERY)
            try:
                records = scrape_pass(
                    "remote_keyword_candidates",
                    requested_remote_limit,
                    max_results=phase2_limit,
                    site_name=["linkedin"],
                    search_term=REMOTE_SEARCH_TERM,
                    location=location,
                    hours_old=hours_old,
                    description_format="markdown",
                    fetch_description=True,
                    verbose=0,
                    f_wt="2",
                    **scrape_kwargs,
                )
                if records:
                    add_records(
                        records,
                        pass_name="remote_keyword_candidates",
                        query_filter_easy_apply=easy_apply,
                        query_filter_workplace_type="remote",
                    )
                else:
                    print("  -> Nenhum candidato encontrado pela busca de palavras de modalidade.")
            except Exception as error:
                print(f"  [Aviso] Falha na busca por palavras de modalidade: {error}")
                collection_errors.append(f"busca de candidatos por modalidade: {error}")
        elif include_remote_pass and requested_remote_limit > 0:
            print(
                f"  [Aviso] Busca remota não executada: teto agregado de "
                f"{MAX_UNIQUE_RESULTS_PER_RUN} vagas únicas já atingido."
            )

        remaining = MAX_UNIQUE_RESULTS_PER_RUN - len(all_jobs_dict)
        if (
            include_hybrid_pass
            and (hybrid_results_limit or requested_remote_limit) > 0
            and remaining > 0
        ):
            time.sleep(2)
            print(
                "\n[Fase Híbrida] Buscando vagas híbridas via filtro nativo (f_WT=3)..."
            )
            hybrid_limit = hybrid_results_limit or requested_remote_limit
            phase_hybrid_limit = min(remaining, JOBSPY_MAX_RESULTS_PER_QUERY)
            try:
                records = scrape_pass(
                    "hybrid_pass",
                    hybrid_limit,
                    max_results=phase_hybrid_limit,
                    site_name=["linkedin"],
                    search_term=None,
                    location=location,
                    hours_old=hours_old,
                    description_format="markdown",
                    fetch_description=True,
                    verbose=0,
                    f_wt="3",
                    **scrape_kwargs,
                )
                if records:
                    add_records(
                        records,
                        pass_name="hybrid_pass",
                        query_filter_easy_apply=easy_apply,
                        query_filter_workplace_type="hybrid",
                    )
                else:
                    print("  -> Nenhuma vaga híbrida encontrada.")
            except Exception as error:
                print(f"  [Aviso] Falha na busca híbrida: {error}")
                collection_errors.append(f"busca híbrida: {error}")
        elif include_hybrid_pass and (hybrid_results_limit or requested_remote_limit) > 0:
            print(
                f"  [Aviso] Busca híbrida não executada: teto agregado de "
                f"{MAX_UNIQUE_RESULTS_PER_RUN} vagas únicas já atingido."
            )

    if collection_errors:
        details = "; ".join(collection_errors)
        raise RuntimeError(
            "Coleta LinkedIn incompleta; o snapshot anterior foi preservado: "
            + details
        )

    collected_list = list(all_jobs_dict.values())
    if not collected_list:
        raise RuntimeError("Nenhuma vaga pública do LinkedIn foi coletada")
    if len(collected_list) > MAX_UNIQUE_RESULTS_PER_RUN:
        raise RuntimeError("Teto agregado de vagas únicas excedido")

    if len(collected_list) >= MAX_UNIQUE_RESULTS_PER_RUN:
        print(
            f"[Aviso] Teto agregado de {MAX_UNIQUE_RESULTS_PER_RUN} "
            "vagas únicas atingido; podem existir anúncios não coletados."
        )

    collected_list, kept_previous = merge_previous_snapshot(
        collected_list, out_path, merge_previous_days
    )
    if merge_previous_days:
        print(
            f"[Incremental] {kept_previous} vagas mantidas do snapshot anterior "
            f"(até {merge_previous_days} dias); total {len(collected_list)}."
        )
    collected_list.sort(key=lambda job: job.get("publishedAt") or "", reverse=True)

    remotes_count = sum(1 for job in collected_list if job.get("workplaceType") == "remote")
    hybrids_count = sum(1 for job in collected_list if job.get("workplaceType") == "hybrid")
    onsites_count = sum(1 for job in collected_list if job.get("workplaceType") == "on-site")
    application_counts = {
        application_type: sum(
            1 for job in collected_list
            if job.get("applicationType") == application_type
        )
        for application_type in ("easy_apply", "external", "unknown")
    }

    print("\n==========================================")
    print(f"[Sucesso] Total de vagas únicas coletadas: {len(collected_list)}")
    print(
        f"[Modalidade] Remotas: {remotes_count} | "
        f"Híbridas: {hybrids_count} | Presenciais: {onsites_count}"
    )
    print(
        "[Candidatura] Easy Apply: "
        f"{application_counts['easy_apply']} | Externa: "
        f"{application_counts['external']} | Desconhecida: "
        f"{application_counts['unknown']}"
    )
    print("==========================================")

    payload = {
        "schema_version": 1,
        "source": "linkedin",
        "filter": "easy_apply" if easy_apply else "public_brazil",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(collected_list),
        "limits": {
            "max_results_per_query": JOBSPY_MAX_RESULTS_PER_QUERY,
            "max_unique_per_run": MAX_UNIQUE_RESULTS_PER_RUN,
            "max_jobs_per_company": max_jobs_per_company,
            "requested_general": requested_general_limit,
            "requested_remote": requested_remote_limit if include_remote_pass else 0,
            "requested_hybrid": (hybrid_results_limit or requested_remote_limit) if include_hybrid_pass else 0,
            "easy_apply": bool(easy_apply),
        },
        "incremental": {
            "merge_previous_days": merge_previous_days,
            "kept_from_previous": kept_previous,
        },
        "coverage": pass_coverage,
        "jobs": collected_list,
    }

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as snapshot_file:
        json.dump(payload, snapshot_file, ensure_ascii=False, indent=2)

    print(f"[Arquivo] Snapshot salvo em: {out_path}")

    github_step_summary = os.getenv("GITHUB_STEP_SUMMARY")
    if github_step_summary and os.path.exists(github_step_summary):
        with open(github_step_summary, "a", encoding="utf-8") as summary:
            summary.write("### 🚀 Coleta Aberta de Vagas LinkedIn (Vagas Públicas)\n\n")
            summary.write(
                f"- **Data/Hora:** "
                f"{datetime.now(timezone.utc).strftime('%d/%m/%Y %H:%M UTC')}\n"
            )
            summary.write(
                f"- **Vagas únicas coletadas:** {len(collected_list)} "
                f"(máximo agregado: {MAX_UNIQUE_RESULTS_PER_RUN})\n"
            )
            summary.write(
                f"- **Modalidade verificada:** Remotas {remotes_count}, "
                f"híbridas {hybrids_count}, presenciais {onsites_count}.\n"
            )
            summary.write(
                f"- **Tipo de candidatura:** Easy Apply "
                f"{application_counts['easy_apply']}, externa "
                f"{application_counts['external']}, desconhecida "
                f"{application_counts['unknown']}. Itens desconhecidos "
                "permanecem no snapshot.\n"
            )
            summary.write(
                f"- **Limites informados:** geral solicitado "
                f"{requested_general_limit}, candidatos da busca por modalidade solicitados "
                f"{requested_remote_limit if include_remote_pass else 0}; "
                f"máximo por consulta {JOBSPY_MAX_RESULTS_PER_QUERY}; "
                f"teto de únicos {MAX_UNIQUE_RESULTS_PER_RUN}.\n\n"
            )
            summary.write(
                "- **Classificação de modalidade:** somente selo real da vaga, "
                "descrição explícita não ambígua, filtro nativo de busca (f_WT) ou override manual verificado; "
                "a busca por palavras serve apenas para descobrir candidatos.\n\n"
            )
            summary.write(
                f"- **Filtros:** Brasil (geoId={LINKEDIN_BRAZIL_GEO_ID}), "
                f"últimas {hours_old//24} dias, {filter_mode_label}.\n\n"
            )
            for item in pass_coverage:
                statuses = []
                if item.get("clamped_by_query_limit"):
                    statuses.append(
                        f"corte por consulta em {JOBSPY_MAX_RESULTS_PER_QUERY}"
                    )
                if item.get("clamped_by_pass_budget"):
                    statuses.append(
                        f"corte pelo teto agregado {MAX_UNIQUE_RESULTS_PER_RUN}"
                    )
                if item.get("stopped_by_time_budget"):
                    statuses.append("interrompida pelo orçamento de tempo")
                elif item.get("source_exhausted"):
                    statuses.append("fonte encerrou antes do limite")
                elif item.get("stopped_without_progress"):
                    statuses.append("paginação sem novos IDs; cobertura incerta")
                elif item.get("limit_reached"):
                    statuses.append("limite efetivo atingido; podem existir mais vagas")
                else:
                    statuses.append("consulta concluída")
                summary.write(
                    f"- Busca {item['name']}: solicitado "
                    f"{item['requested_limit']}, efetivo "
                    f"{item['effective_limit']}, retornado "
                    f"{item['returned']} em {item['pages']} páginas — "
                    f"{'; '.join(statuses)}.\n"
                )
            summary.write("\n")
            summary.write("| # | Vaga | Empresa | Local / Modelo | Data |\n")
            summary.write("|---|---|---|---|---|\n")
            for index, job in enumerate(collected_list[:25], 1):
                title = f"[{job['title']}]({job['url']})" if job["url"] else job["title"]
                date_str = job["publishedAt"].split("T")[0] if job["publishedAt"] else "Recente"
                summary.write(
                    f"| {index} | {title} | {job['company']} | "
                    f"{job['location']} ({job['workplaceType']}) | {date_str} |\n"
                )
            if len(collected_list) > 25:
                summary.write(
                    f"\n*... e mais {len(collected_list) - 25} vagas registradas no snapshot.*\n"
                )

    return collected_list



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Coletor isolado de vagas do LinkedIn")
    parser.add_argument("--terms", nargs="*", default=None, help="Termos específicos opcionais (padrão: busca aberta ampla)")
    parser.add_argument("--location", type=str, default="Brazil", help="País ou localização")
    parser.add_argument(
        "--results-limit",
        "--results-wanted",
        "--results-per-term",
        dest="results_limit",
        type=int,
        default=DEFAULT_RESULTS_LIMIT,
        help="Limite solicitado; no máximo 1.000 por consulta e 1.200 únicos por execução",
    )
    parser.add_argument(
        "--remote-results-limit",
        type=int,
        default=DEFAULT_REMOTE_RESULTS_LIMIT,
        help="Orçamento de candidatos da busca por palavras de modalidade; não classifica vagas; máximo 1.000 por consulta e 1.200 únicos por execução",
    )
    parser.add_argument("--hours-old", type=int, default=DEFAULT_HOURS_OLD, help="Horas desde a publicação (1440 = 60 dias)")
    parser.add_argument(
        "--merge-previous-days", type=int, default=0,
        help="Mantém vagas do snapshot anterior publicadas há até N dias (0 = substituir)",
    )
    parser.add_argument("--output", type=str, default="docs/data/linkedin_vagas.json", help="Caminho do arquivo de saída")
    parser.add_argument("--skip-remote-pass", action="store_true", help="Pular a busca complementar por vagas remotas (f_WT=2)")
    parser.add_argument(
        "--include-hybrid-pass",
        action="store_true",
        help="Executar busca complementar por vagas híbridas (f_WT=3)",
    )
    parser.add_argument(
        "--hybrid-results-limit",
        type=int,
        default=DEFAULT_REMOTE_RESULTS_LIMIT,
        help="Orçamento para busca complementar de vagas híbridas (f_WT=3)",
    )
    parser.add_argument(
        "--easy-apply",
        action="store_true",
        help="Filtrar por Candidatura Simplificada (Easy Apply via f_AL=true)",
    )
    parser.add_argument(
        "--max-jobs-per-company",
        type=int,
        default=MAX_JOBS_PER_COMPANY,
        help="Teto de vagas por empresa para evitar monopólio de agregadores",
    )
    parser.add_argument(
        "--priority-terms",
        nargs="*",
        default=list(DEFAULT_PRIORITY_TERMS),
        help="Clusters prioritários de tecnologia para consulta direcionada (ex: Software Frontend Dados Produto DevOps QA)",
    )
    parser.add_argument(
        "--skip-priority-terms",
        action="store_true",
        help="Pular a consulta aos termos prioritários padrão",
    )
    args = parser.parse_args()

    priority_terms = None if args.skip_priority_terms else args.priority_terms
    collect_linkedin(
        terms=args.terms,
        location=args.location,
        results_limit=args.results_limit,
        remote_results_limit=args.remote_results_limit,
        hours_old=args.hours_old,
        out_path=args.output,
        merge_previous_days=args.merge_previous_days,
        include_remote_pass=not args.skip_remote_pass,
        include_hybrid_pass=args.include_hybrid_pass,
        hybrid_results_limit=args.hybrid_results_limit,
        easy_apply=args.easy_apply,
        max_jobs_per_company=args.max_jobs_per_company,
        priority_terms=priority_terms,
    )
