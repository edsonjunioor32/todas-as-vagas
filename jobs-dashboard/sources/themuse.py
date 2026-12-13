# -*- coding: utf-8 -*-
"""The Muse — public API (key optional). Valuable because it ships STRUCTURED
seniority (`levels[]`) and area (`categories[]`), which the classifier prefers
over title regexes. Docs: https://www.themuse.com/developers/api/v2

A via direta (API pública) é sempre a primeira. Quando ela falha — em
2026-12-12 respondia 403 Cloudflare "Just a moment..." — as páginas
restantes são consultadas renderizando a mesma URL pública da API via
Browserless (orçamento compartilhado em ``_rendered``), preservando o
formato JSON e os campos estruturados. Sem Browserless configurado, a
fonte degrada para o comportamento atual: falha isolada e última coleta
preservada pelo pipeline.
"""
import html
import json
import re
import time

from ._http import get_json
from ._common import strip_html, iso_date, work_model_label, job
from ._rendered import BrowserlessRows, BrowserlessUnavailable, browserless_content, browserless_sources_enabled

BASE = "https://www.themuse.com/api/public/jobs"
MAX_PAGES = 45   # the feed exposes ~20k pages; 45 × 20 ≈ 900 recent jobs


def _page_url(page):
    return f"{BASE}?page={page}&descending=true"


def _validate_page(payload):
    if not isinstance(payload, dict) or not isinstance(
        payload.get("results"), list
    ):
        raise ValueError("The Muse retornou payload sem lista de resultados")
    return payload


def _parse_rendered_api(markup):
    """Extrai o JSON da API renderizado pelo Chromium (``<pre>`` ou texto)."""
    match = re.search(r"<pre\b[^>]*>(.*?)</pre>", markup or "", re.I | re.S)
    text = html.unescape(match.group(1) if match else (markup or "")).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("página renderizada do The Muse sem JSON da API")
        text = text[start:end + 1]
    return _validate_page(json.loads(text))


def _append_page(out, payload):
    results = payload.get("results", [])
    for j in results:
        locs = [l.get("name", "") for l in (j.get("locations") or [])]
        loc_txt = ", ".join(locs)
        company = (j.get("company", {}) or {}).get("name", "")
        levels = [l.get("name", "") for l in (j.get("levels") or [])]
        cats = [c.get("name", "") for c in (j.get("categories") or [])]
        remote = any("remote" in l.lower() or "flexible" in l.lower() for l in locs)
        out.append(job(
            "themuse", j.get("id"),
            title=j.get("name", ""), company=company,
            url=(j.get("refs", {}) or {}).get("landing_page", ""),
            work_model=work_model_label(remote, loc_txt),
            city=locs[0] if locs else "",
            country=("Remote" if remote else (locs[0] if locs else "")),
            market="Global remote" if remote else "Global",
            published_date=iso_date(j.get("publication_date")),
            description=strip_html(j.get("contents", "")),
            levels=[l for l in levels if l],
            categories=[c for c in cats if c],
        ))
    return results


def _is_last_page(payload, page, results):
    return not results or (
        payload.get("page_count") and page >= payload["page_count"] - 1
    )


def fetch():
    out = []
    health = None
    direct_error = None
    use_browserless = False
    for page in range(0, MAX_PAGES):
        payload = None
        if not use_browserless:
            try:
                payload = _validate_page(get_json(_page_url(page)))
            except (RuntimeError, OSError, ValueError) as error:
                if not browserless_sources_enabled():
                    raise
                # Via direta falhou (ex.: 403 Cloudflare): não insistir nela
                # nas páginas seguintes; o restante vai via Browserless.
                direct_error = error
                use_browserless = True
        if use_browserless:
            try:
                markup, health = browserless_content(
                    _page_url(page),
                    source="themuse",
                    wait_selector="pre",
                )
                payload = _parse_rendered_api(markup)
            except BrowserlessUnavailable as error:
                health = error.health
                if not out and direct_error is not None:
                    # Sem nenhuma página lida, degrada para o erro direto
                    # atual, com o uso/motivo do Browserless registrado.
                    direct_error.browserless_health = error.browserless_health
                    raise direct_error
                failure = RuntimeError(
                    "themuse: via direta falhou"
                    + (f" ({direct_error})" if direct_error else "")
                    + f"; Browserless indisponível na página {page} "
                    f"({error.reason}): {error}"
                )
                failure.rows = out
                failure.browserless_health = error.browserless_health
                raise failure from error
            except (ValueError, TypeError) as error:
                failure = RuntimeError(
                    f"themuse: JSON renderizado inválido na página {page}: {error}"
                )
                failure.rows = out
                if health is not None:
                    failure.browserless_health = {"browserless": health}
                raise failure from error
        results = _append_page(out, payload)
        if _is_last_page(payload, page, results):
            break
        if not use_browserless:
            time.sleep(0.4)
    if health is not None:
        return BrowserlessRows(out, health)
    return out
