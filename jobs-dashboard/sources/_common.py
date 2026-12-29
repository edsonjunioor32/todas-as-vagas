# -*- coding: utf-8 -*-
"""Helpers shared by every portal adapter."""
import html as ihtml
import re
import unicodedata
from datetime import datetime, timezone

def strip_html(value, limit=6000):
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = ihtml.unescape(text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text[:limit]

def iso_date(value):
    """Normalize a portal date while preserving a supplied publication time."""
    if value is None or value == "":
        return ""
    try:
        seconds = int(value)
        if seconds > 10_000_000:
            if seconds > 10_000_000_000:
                seconds /= 1000
            return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    text = str(value).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:T|\s)\d{2}:\d{2}", text):
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat(timespec="seconds")
        except ValueError:
            pass
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else ""

BRAZIL_LOCATION_RE = re.compile(
    r"\b(?:brasil|brazil|acre|alagoas|amap[aá]|amazonas|bahia|cear[aá]|"
    r"distrito federal|esp[ií]rito santo|goi[aá]s|maranh[aã]o|minas gerais|"
    r"mato grosso(?: do sul)?|par[aá]iba|paran[aá]|pernambuco|piau[ií]|"
    r"rio de janeiro|rio grande do norte|rio grande do sul|rond[oô]nia|"
    r"roraima|santa catarina|s[aã]o paulo|sergipe|tocantins|"
    r"belo horizonte|bras[ií]lia|curitiba|porto alegre|recife|fortaleza|"
    r"salvador|florian[oó]polis|campinas|goi[aâ]nia|vit[oó]ria|jo[aã]o pessoa|"
    r"manaus|bel[eé]m|natal|macei[oó]|aracaju|cuiab[aá]|campo grande|"
    r"joinville|uberl[aâ]ndia|barueri|jundia[ií]|s[aã]o jos[eé] dos campos|"
    r"santos|ribeir[aã]o preto|s[aã]o bernardo do campo|s[aã]o caetano do sul|"
    r"s[aã]o leopoldo|caxias do sul|londrina|maring[aá]|niter[oó]i|"
    r"duque de caxias|osasco|contagem|guarulhos|sorocaba|s[aã]o lu[ií]s|"
    r"teresina|cabo frio|praia grande|s[aã]o carlos|piracicaba|"
    r"s[aã]o jos[eé] do rio preto)\b",
    re.I,
)


def is_brazil_location(value):
    """Require an explicit country or Brazilian city, never an ambiguous UF code."""
    return bool(BRAZIL_LOCATION_RE.search(str(value or "")))


# Looser substring match (no word boundaries) kept for the Workday and
# JSON-LD adapters that historically combined it with ``is_brazil_location``.
BRAZIL_WORDS = re.compile(
    r"brasil|brazil|s[aã]o paulo|rio de janeiro|campinas|curitiba|recife|"
    r"bras[ií]lia|belo horizonte|salvador|fortaleza|porto alegre|paran[aá]|"
    r"santa catarina|minas gerais|bahia|pernambuco|cear[aá]",
    re.I,
)


def work_model_label(remote_flag=None, raw=None):
    if remote_flag is True:
        return "remote"
    text = (raw or "").lower()
    if any(k in text for k in ("remote", "remoto", "anywhere", "home office", "home-office")):
        return "remote"
    if any(k in text for k in ("hybrid", "híbrido", "hibrido")):
        return "hybrid"
    if any(k in text for k in ("on-site", "onsite", "presencial", "in office", "in-office")):
        return "on-site"
    return ""

def split_location(value):
    parts = [part.strip() for part in str(value or "").split(",") if part.strip()]
    city = parts[0] if parts else ""
    state = parts[-2] if len(parts) >= 3 and len(parts[-2]) <= 3 else ""
    country = parts[-1] if len(parts) >= 2 and len(parts[-1]) <= 3 else ""
    return city, state, country

# Slogans de board que alguns tenants publicam colados ao nome da empresa
# no hiringOrganization ("Atacadão Dia a Dia - Faça parte do nosso time").
# Lista fechada: só corta quando o prefixo é exatamente o nome configurado
# da fonte, para nunca fundir unidade legítima ("Grupo X: Unidade Y").
_BOARD_SLOGAN_RE = re.compile(
    r"^(?:fa[çc]a parte do nosso time|junte-se (?:a n[óo]s|[àa] nossa equipe|ao nosso time)|"
    r"trabalhe conosco|venha fazer parte(?: do nosso time)?|vem fazer parte(?: do nosso time)?)"
    r"[!¡.\s]*$",
    re.IGNORECASE,
)


def _name_key(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def clean_board_company(detail_name, configured_name):
    """Nome do detalhe sem slogan de board, quando o prefixo é o configurado.

    Devolve o nome configurado apenas se o nome do detalhe for exatamente
    ``<configurado> <separador> <slogan de lista fechada>``; em qualquer
    outro caso devolve o nome do detalhe intacto. Nenhum nome é inventado:
    o resultado é sempre um dos dois nomes de entrada.
    """
    detail = str(detail_name or "").strip()
    configured = str(configured_name or "").strip()
    if not detail or not configured:
        return detail or configured
    parts = re.split(r"\s+(?:[-–—|:])\s+|\s*:\s+", detail, maxsplit=1)
    if len(parts) == 2 and _name_key(parts[0]) == _name_key(configured) \
            and _BOARD_SLOGAN_RE.match(parts[1].strip()):
        return configured
    return detail


def job(source, native_id, title, company, url, **extra):
    data = {"source":source,"native_id":str(native_id) if native_id is not None else "","title":(title or "").strip(),"company":(company or "").strip(),"url":url or "","work_model":"","city":"","state":"","country":"","market":"","salary_min":None,"salary_max":None,"salary_currency":None,"published_date":"","expires_date":"","skills":[],"description":"","levels":[],"categories":[],"contract_types":[],"pcd":False,"blind_selection":False}
    data.update(extra)
    return data
