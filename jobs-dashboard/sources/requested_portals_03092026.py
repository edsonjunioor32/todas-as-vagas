# -*- coding: utf-8 -*-
"""Company-level career feeds requested on 2026-09-03.

Individual Quickin job and application URLs identify the tenant that owns the
posting.  We register each tenant once and collect its complete public board,
so a single example URL never limits the company to one vacancy.  The same
module also contains the rendered Pandapé boards requested in this batch.
"""
import html
import re
import time
from datetime import date
from urllib.parse import urljoin

from . import compleo as compleo_source
from . import quickin as quickin_source
from ._common import iso_date, job, strip_html, work_model_label


PANDAPE_URL = "https://minsaitbrasil.pandape.infojobs.com.br/"
POSITIVOSMAIS_URL = "https://positivosmais.pandape.infojobs.com.br/"
PANDAPE_DETAIL_RE = re.compile(r"/Detail/(\d+)(?:[/?#]|$)", re.I)
PANDAPE_LOCATION_RE = re.compile(r"^(.+?)\s+-\s*([A-Z]{2})$", re.I)
PANDAPE_MONTHS = {
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
    "ene": 1, "feb": 2, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
PANDAPE_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+([a-z]{3,4})\b", re.I
)


def _new_pandape_driver():
    """Use the shared bounded Chromium launcher for this rendered source."""
    from ._rendered import _webdriver

    return _webdriver()

def _pandape_card_rows(driver):
    return driver.execute_script(
        """
        return [...document.querySelectorAll('a[href*="/Detail/"]')].map(anchor => {
          const heading = anchor.querySelector("h1,h2,h3,h4,h5,h6");
          return {
            href: anchor.href,
            title: (heading && (heading.innerText || heading.textContent) || "").trim(),
            text: (anchor.innerText || anchor.textContent || "").trim()
          };
        });
        """
    )


def _pandape_total(driver):
    text = driver.execute_script("return document.body ? document.body.innerText : '';") or ""
    match = re.search(r"\b(\d+)\s+(?:vagas?(?:\s+de\s+emprego)?|jobs?)\b", text, re.I)
    return int(match.group(1)) if match else 0


def _pandape_click_consent(driver):
    for button in driver.find_elements("tag name", "button"):
        label = re.sub(r"\s+", " ", button.text or "").strip()
        if re.fullmatch(r"(?:aceitar|agree and close)", label, re.I):
            try:
                driver.execute_script("arguments[0].click();", button)
            except Exception:
                pass
            return


def _pandape_more_button(driver):
    for button in driver.find_elements("tag name", "button"):
        label = re.sub(r"\s+", " ", button.text or "").strip()
        if re.search(r"(?:mostrar|show).*?(?:vagas?|jobs?)", label, re.I):
            return button
    return None


def _pandape_rendered_cards(base_url=PANDAPE_URL, portal_label="Minsait"):
    driver = _new_pandape_driver()
    try:
        try:
            driver.set_page_load_timeout(65)
            driver.get(base_url)
        except Exception:
            # An eager page-load timeout can still leave a usable rendered DOM.
            pass
        deadline = time.monotonic() + 90
        previous_count = 0
        for _ in range(40):
            if time.monotonic() >= deadline:
                break
            _pandape_click_consent(driver)
            cards = _pandape_card_rows(driver)
            total = _pandape_total(driver)
            if not cards:
                time.sleep(1)
                continue
            if total and len(cards) >= total:
                break
            button = _pandape_more_button(driver)
            if button is None:
                break
            before = len(cards)
            try:
                driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center'});", button
                )
                driver.execute_script("arguments[0].click();", button)
            except Exception:
                break
            for _ in range(20):
                time.sleep(0.5)
                if len(_pandape_card_rows(driver)) > before:
                    break
            current_count = len(_pandape_card_rows(driver))
            if current_count <= before or current_count == previous_count:
                break
            previous_count = current_count
        cards = _pandape_card_rows(driver)
        total = _pandape_total(driver)
        if not cards:
            raise RuntimeError(
                f"Pandapé/{portal_label} rendered no public vacancy cards"
            )
        if total and len(cards) < total:
            raise RuntimeError(
                f"Pandapé/{portal_label} exposed only {len(cards)} of "
                f"{total} public vacancies"
            )
        return cards
    finally:
        from ._rendered import _close_driver
        _close_driver(driver)


def _pandape_date(text):
    match = PANDAPE_DATE_RE.search(text or "")
    if not match:
        return ""
    month = PANDAPE_MONTHS.get(match.group(2).casefold())
    if not month:
        return ""
    today = date.today()
    try:
        value = date(today.year, month, int(match.group(1)))
    except ValueError:
        return ""
    if value > today:
        value = value.replace(year=today.year - 1)
    return iso_date(value.isoformat())


def _pandape_contracts(text):
    values = []
    for label, pattern in (
        ("CLT", r"\b(?:efetivo\s*[–-]\s*)?clt\b"),
        ("Jovem Aprendiz", r"\bjovem aprendiz\b"),
        ("Temporário", r"\btempor[aá]ri[oa]\b"),
        ("Estágio", r"\best[aá]gio\b"),
    ):
        if re.search(pattern, text or "", re.I):
            values.append(label)
    return values


def _pandape_work_model(text):
    model = work_model_label(raw=text)
    if model:
        return model
    # Pandapé's English rendering uses "Presential" for the same value that
    # the Portuguese rendering exposes as "Presencial".
    if re.search(r"\bpresential\b", text or "", re.I):
        return "on-site"
    return ""


def _pandape_row(
    raw,
    source="minsait",
    company="Minsait Brasil",
    base_url=PANDAPE_URL,
):
    url = html.unescape(str(raw.get("href") or "")).strip()
    match = PANDAPE_DETAIL_RE.search(url)
    if not match:
        return None
    text = str(raw.get("text") or "")
    title = strip_html(str(raw.get("title") or "")).strip()
    lines = [
        re.sub(r"\s+", " ", part).strip()
        for part in re.split(r"[\r\n]+", text)
        if re.sub(r"\s+", " ", part).strip()
    ]
    if not title:
        title = lines[0] if lines else ""
    if not title or title.casefold() in {"exibir vaga", "view job"}:
        return None
    city, state = "", ""
    for line in lines[1:]:
        location = PANDAPE_LOCATION_RE.match(line)
        if location:
            city, state = location.group(1).strip(), location.group(2).upper()
            break
    return job(
        source,
        match.group(1),
        title=title,
        company=company,
        url=urljoin(base_url, url),
        work_model=_pandape_work_model(text),
        city=city or "Brasil",
        state=state,
        country="BR",
        market="BR",
        published_date=_pandape_date(text),
        description="",
        levels=list(dict.fromkeys(
            value.group(1).title()
            for value in re.finditer(
                r"\b(j[uú]nior|jr\.?|pleno|s[eê]nior|sr\.?|lead|especialista|"
                r"coordenador|gerente|trainee)\b",
                title,
                re.I,
            )
        )),
        categories=[company],
        contract_types=_pandape_contracts(text),
        pcd=bool(re.search(r"\bpcd\b|pessoa com deficiência", f"{title} {text}", re.I)),
    )


def _fetch_pandape(source, base_url, company):
    rows = []
    seen = set()
    for raw in _pandape_rendered_cards(base_url, company):
        row = _pandape_row(
            raw,
            source=source,
            company=company,
            base_url=base_url,
        )
        if row and row["native_id"] not in seen:
            seen.add(row["native_id"])
            rows.append(row)
    if not rows:
        raise RuntimeError(f"Pandapé/{company} returned no public vacancies")
    return rows


def fetch_minsait():
    return _fetch_pandape("minsait", PANDAPE_URL, "Minsait Brasil")


def fetch_positivosmais():
    return _fetch_pandape("positivosmais", POSITIVOSMAIS_URL, "Positivo S+")


fetch_emphasys = compleo_source.BOARD_FETCHERS["emphasys"]

COMPANY_LABELS = quickin_source.COMPANY_LABELS
QUICKIN_TENANTS = quickin_source.QUICKIN_TENANTS
_company_label = quickin_source.company_label


def _fetch_quickin_company(tenant, company):
    return quickin_source.fetch_company(
        tenant,
        source=tenant,
        company=company,
    )


QUICKIN_TARGETS = quickin_source.COMPANY_TARGETS


# minsait/positivosmais migraram para o coletor generico pandape.py
# (source/native_id historicos preservados); fetch_* ficam como legado.
TARGETS = (
    ("emphasys", fetch_emphasys),
) + QUICKIN_TARGETS
