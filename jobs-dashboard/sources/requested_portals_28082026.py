# -*- coding: utf-8 -*-
"""Adaptadores para os portais solicitados em 28/08/2026.

Os dois portais desta leva são mantidos em funções isoladas para que cada
fonte possa ser validada antes de integrar o resultado ao catálogo geral.
"""
import html
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from ._common import is_brazil_location, job, strip_html, work_model_label
from ._http import get_text
from ._rendered import BrowserlessRows, BrowserlessUnavailable, browserless_content, browserless_sources_enabled


LUZA_URL = "https://www.careers-page.com/luza-group"
LUZA_COMPANY = "LUZA Group"
BTG_URL = "https://carreiras.btgpactual.com/vagas"
BTG_SITEMAP_URL = "https://carreiras.btgpactual.com/sitemap.xml"
BTG_COMPANY = "BTG Pactual"


def _configured_int(name, default, minimum=1, maximum=100):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


def _positive_count(page):
    text = strip_html(page)
    match = re.search(r"([\d.]+)\s+Posi(?:ções|coes)\s+abertas", text, re.I)
    if not match:
        return 0
    try:
        return int(match.group(1).replace(".", ""))
    except ValueError:
        return 0


class _LuzaListingParser(HTMLParser):
    """Extract one title/location pair from each LUZA vacancy card."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._li_depth = 0
        self._href = ""
        self._heading = False
        self._heading_parts = []
        self._location_depth = 0
        self._location_parts = []

    def _reset_card(self):
        self._href = ""
        self._heading = False
        self._heading_parts = []
        self._location_depth = 0
        self._location_parts = []

    def _finish_card(self):
        title = strip_html(" ".join(self._heading_parts))
        location = strip_html(" ".join(self._location_parts))
        if self._href and title:
            self.rows.append((self._href, title, location))
        self._reset_card()

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = dict(attrs)
        if tag == "li":
            if self._li_depth == 0:
                self._reset_card()
            self._li_depth += 1
            return
        if not self._li_depth:
            return
        if tag == "a" and not self._href:
            href = str(attributes.get("href") or "").strip()
            if re.search(r"/luza-group/job/[^/?#]+", href, re.I):
                self._href = href
        elif tag == "h5":
            self._heading = True
        elif tag == "span":
            classes = str(attributes.get("class") or "").split()
            if "text-secondary" in classes:
                self._location_depth += 1

    def handle_data(self, data):
        if self._heading:
            self._heading_parts.append(data)
        if self._location_depth:
            self._location_parts.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "h5":
            self._heading = False
        elif tag == "span" and self._location_depth:
            self._location_depth -= 1
        elif tag == "li" and self._li_depth:
            self._li_depth -= 1
            if self._li_depth == 0:
                self._finish_card()


def _luza_page(page_number):
    url = LUZA_URL if page_number == 1 else f"{LUZA_URL}?page={page_number}"
    markup = get_text(url, timeout=45, retries=3)
    parser = _LuzaListingParser()
    parser.feed(markup)
    return parser.rows, _positive_count(markup)


def _luza_row(item):
    href, title, location = item
    absolute = urljoin(LUZA_URL, html.unescape(href)).split("#", 1)[0]
    parsed = urlsplit(absolute)
    if parsed.netloc.casefold() != "www.careers-page.com":
        return None
    if not is_brazil_location(location):
        return None
    parts = [part.strip() for part in location.split(",") if part.strip()]
    city = parts[0] if parts else ""
    state = parts[1] if len(parts) > 2 else ""
    native_id = parsed.path.rstrip("/").rsplit("/", 1)[-1]
    if not native_id or len(title) < 4:
        return None
    return job(
        "luza",
        native_id,
        title=title,
        company=LUZA_COMPANY,
        url=absolute,
        work_model=work_model_label(raw=f"{title} {location}"),
        city=city,
        state=state,
        country="BR",
        market="BR",
    )


def fetch_luza():
    first_items, total_count = _luza_page(1)
    if not first_items:
        raise RuntimeError("luza returned no public vacancy cards")
    page_size = len(first_items)
    estimated_pages = math.ceil(total_count / page_size) if total_count else 60
    total_pages = min(
        estimated_pages,
        _configured_int("LUZA_MAX_PAGES", estimated_pages, maximum=100),
    )
    workers = _configured_int("LUZA_WORKERS", 6, maximum=8)
    pages = {1: first_items}
    failed_pages = []

    if total_pages > 1:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(_luza_page, page): page
                for page in range(2, total_pages + 1)
            }
            for future in as_completed(futures):
                page = futures[future]
                try:
                    pages[page] = future.result()[0]
                except Exception:
                    failed_pages.append(page)

    unique = {}
    for page in range(1, total_pages + 1):
        for item in pages.get(page, []):
            row = _luza_row(item)
            if row:
                unique[row["native_id"] or row["url"]] = row

    if failed_pages:
        error = RuntimeError(
            f"luza pagination failed on {len(failed_pages)}/{total_pages - 1} pages"
        )
        error.rows = list(unique.values())
        raise error
    if not unique:
        raise RuntimeError("luza returned no Brazil vacancy cards")
    return list(unique.values())


def _btg_job_href(value):
    parsed = urlsplit(str(value or ""))
    path = parsed.path.rstrip("/").casefold()
    path_job = bool(re.search(r"/\d{6,}$", path))
    query_job = bool(re.search(r"(?:^|&)gh_jid=\d{6,}(?:&|$)", parsed.query))
    return path.startswith("/vagas") and (path_job or query_job)


class _BtgListingParser(HTMLParser):
    """Extract cards from the rendered BTG all-vacancies page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._card_depth = 0
        self._href = ""
        self._title_parts = []
        self._anchor_active = False
        self._location_active = False
        self._location_parts = []

    def _reset_card(self):
        self._href = ""
        self._title_parts = []
        self._anchor_active = False
        self._location_active = False
        self._location_parts = []

    def _finish_card(self):
        title = strip_html(" ".join(self._title_parts))
        location = strip_html(" ".join(self._location_parts))
        if self._href and title and title.casefold() != "ver vaga":
            self.rows.append((self._href, title, location))
        self._reset_card()

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = dict(attrs)
        classes = str(attributes.get("class") or "").split()
        if tag == "div":
            if self._card_depth == 0 and "card-job" in classes:
                self._card_depth = 1
                self._reset_card()
                return
            if self._card_depth:
                self._card_depth += 1
        if not self._card_depth:
            return
        if tag == "a" and not self._href:
            href = str(attributes.get("href") or "").strip()
            if _btg_job_href(href):
                self._href = href
                self._anchor_active = True
        elif tag == "p" and "subtitle" in classes:
            self._location_active = True

    def handle_data(self, data):
        if self._anchor_active:
            self._title_parts.append(data)
        if self._location_active:
            self._location_parts.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "a" and self._anchor_active:
            self._anchor_active = False
        elif tag == "p" and self._location_active:
            self._location_active = False
        elif tag == "div" and self._card_depth:
            self._card_depth -= 1
            if self._card_depth == 0:
                self._finish_card()


def _btg_listing_items(markup):
    parser = _BtgListingParser()
    parser.feed(markup)
    if parser.rows:
        return parser.rows
    # Keep a fallback for a minor markup change that removes the card wrapper.
    rows, seen = [], set()
    for href, label in re.findall(
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        markup,
        re.I | re.S,
    ):
        if not _btg_job_href(href):
            continue
        absolute = urljoin(BTG_URL, html.unescape(href))
        title = strip_html(html.unescape(label))
        if len(title) < 4 or title.casefold() == "ver vaga" or absolute in seen:
            continue
        seen.add(absolute)
        rows.append((absolute, title, ""))
    return rows


def _btg_slug_title(url):
    parts = [unquote(part) for part in urlsplit(url).path.rstrip("/").split("/") if part]
    if len(parts) >= 2 and re.fullmatch(r"\d{6,}", parts[-1]):
        slug = parts[-2]
    elif parts:
        slug = parts[-1]
    else:
        slug = ""
    if slug.casefold() == "vagas":
        job_id = _btg_native_id(url)
        return f"Vaga BTG Pactual {job_id}" if job_id else ""
    return re.sub(r"[-_]+", " ", slug).strip()


def _btg_native_id(url):
    match = re.search(r"/(\d{6,})/?(?:\?|$)", urlsplit(url).path + ("?" + urlsplit(url).query if urlsplit(url).query else ""))
    if match:
        return match.group(1)
    query_id = re.search(r"(?:^|&)gh_jid=(\d+)(?:&|$)", urlsplit(url).query)
    return query_id.group(1) if query_id else url.rstrip("/").rsplit("/", 1)[-1]


def _btg_row(url, title, location="", category="", description="", raw=""):
    title = strip_html(html.unescape(title))
    location = strip_html(html.unescape(location))
    if not title or not _btg_job_href(url):
        return None
    if location and not is_brazil_location(location):
        return None
    parts = [part.strip() for part in location.split(",") if part.strip()]
    city = parts[0] if parts else "Brasil"
    state = parts[1] if len(parts) > 2 else ""
    raw_text = " ".join((title, category, location, description, raw))
    return job(
        "btg",
        _btg_native_id(url),
        title=title,
        company=BTG_COMPANY,
        url=urljoin(BTG_URL, url),
        work_model=work_model_label(raw=raw_text),
        city=city,
        state=state,
        country="BR",
        market="BR",
        description=strip_html(description),
        categories=[category] if category else [],
    )


def _btg_listing_rows(markup):
    return [
        row
        for href, title, location in _btg_listing_items(markup)
        if (row := _btg_row(href, title, location=location, raw=markup)) is not None
    ]


def _html_heading(markup, tag):
    match = re.search(
        rf"<{tag}\b[^>]*>(.*?)</{tag}>",
        markup,
        re.I | re.S,
    )
    return strip_html(match.group(1)) if match else ""


def _html_meta(markup, name):
    match = re.search(
        rf'<meta[^>]+(?:name|property)=["\']{re.escape(name)}["\'][^>]+content=["\'](.*?)["\']',
        markup,
        re.I | re.S,
    )
    return html.unescape(match.group(1)).strip() if match else ""


def _btg_detail_row(url, markup):
    title = _html_heading(markup, "h1")
    if not title:
        title = _html_meta(markup, "og:title")
    if not title:
        title = _html_meta(markup, "twitter:title")
    if " | " in title:
        title = title.split(" | ", 1)[0].strip()
    if not title:
        title = _btg_slug_title(url)
    category = _html_heading(markup, "h2")
    location = _html_heading(markup, "h3")
    description = _html_meta(markup, "description")
    return _btg_row(
        url,
        title,
        location=location,
        category=category,
        description=description,
        raw=strip_html(markup),
    )


def _sitemap_locs(markup):
    decoded = html.unescape(markup or "")
    values = re.findall(r"<loc>\s*(.*?)\s*</loc>", decoded, re.I | re.S)
    if not values:
        values = re.findall(
            r"https?://carreiras\.btgpactual\.com[^<\"'\s]+",
            decoded,
            re.I,
        )
    return list(dict.fromkeys(html.unescape(value).strip() for value in values))


def _sitemap_urls(markup, depth=0):
    direct = [
        value for value in _sitemap_locs(markup)
        if _btg_job_href(value)
    ]
    if direct or depth >= 3:
        return list(dict.fromkeys(direct))

    nested = []
    for value in _sitemap_locs(markup):
        location = urlsplit(value)
        sitemap_path = location.path.casefold()
        if (
            "sitemap" not in sitemap_path
            and ".xml" not in sitemap_path
            and "sitemap" not in location.query.casefold()
        ):
            continue
        try:
            child = get_text(value, timeout=45, retries=3)
        except Exception:
            continue
        nested.extend(_sitemap_urls(child, depth=depth + 1))
    return list(dict.fromkeys(nested))


def _btg_detail_fetch(url):
    markup = get_text(url, timeout=45, retries=3)
    return _btg_detail_row(url, markup)


def _new_btg_driver():
    """Use the shared bounded Chromium launcher for this rendered source."""
    from ._rendered import _webdriver

    return _webdriver()

def _btg_rendered_items(driver):
    return driver.execute_script(
        r"""
        const seen = new Set();
        const rows = [];
        const countText = (document.querySelector(".vacancies-found") || {}).innerText || "";
        const countMatch = countText.match(/([\d.]+)\s+vagas encontradas/i);
        const total = countMatch ? Number(countMatch[1].replace(/\./g, "")) : 0;

        for (const anchor of document.querySelectorAll("a[href]")) {
          const href = anchor.href || "";
          let parsed;
          try {
            parsed = new URL(href);
          } catch (_error) {
            continue;
          }
          if (parsed.hostname !== "carreiras.btgpactual.com"
              || !parsed.pathname.toLowerCase().startsWith("/vagas")) {
            continue;
          }
          const pathId = (parsed.pathname.match(/\/(\d{6,})\/?$/) || [])[1];
          const queryId = (parsed.search.match(/[?&]gh_jid=(\d{6,})(?:&|$)/i) || [])[1];
          const id = pathId || queryId;
          if (!id || seen.has(id)) continue;

          const card = anchor.closest(".card-job")
            || anchor.closest("app-card-job")
            || anchor.closest("article")
            || anchor.parentElement;
          const titleNode = (card && card.querySelector("h3 a[href]")) || anchor;
          const locationNode = card && card.querySelector("p.subtitle");
          const title = (titleNode.innerText || titleNode.textContent || "")
            .replace(/\s+/g, " ").trim();
          if (!title || title.toLowerCase() === "ver vaga") continue;
          seen.add(id);
          rows.push({
            href: href,
            title: title,
            location: ((locationNode && (locationNode.innerText || locationNode.textContent)) || "")
              .replace(/\s+/g, " ").trim(),
            raw: ((card && card.innerText) || title).replace(/\s+/g, " ").trim(),
          });
        }
        return {total: total, rows: rows};
        """,
    )


def _btg_rendered_rows():
    timeout = _configured_int("BTG_RENDER_TIMEOUT", 90, maximum=120)
    driver = _new_btg_driver()
    try:
        driver.set_page_load_timeout(timeout)
        driver.get(BTG_URL)
        deadline = time.monotonic() + timeout
        current = {"total": 0, "rows": []}
        collected = {}
        previous_count = 0
        last_action = ""
        last_controls = []
        while time.monotonic() < deadline:
            current = _btg_rendered_items(driver)
            for item in current["rows"]:
                key = _btg_native_id(item.get("href")) or item.get("href")
                collected[key] = item
            if collected and current["total"] and len(collected) >= current["total"]:
                break
            # BTG initially exposes only the first 100 cards. Scroll and
            # activate the public continuation control, when present, until
            # the number shown by the page is reached.
            if len(collected) == previous_count:
                action = driver.execute_script(
                    r"""
                    const selectors = "button, a, [role='button'], [aria-label], input[type='button'], input[type='submit']";
                    const nodes = Array.from(document.querySelectorAll(selectors));
                    const visible = node => {
                      const rect = node.getBoundingClientRect();
                      const style = window.getComputedStyle(node);
                      return rect.width > 0 && rect.height > 0
                        && style.visibility !== "hidden"
                        && style.display !== "none";
                    };
                    const labelOf = node => [
                      node.innerText || node.textContent || "",
                      node.getAttribute("aria-label") || "",
                      node.getAttribute("title") || "",
                      typeof node.className === "string" ? node.className : ""
                    ].join(" ").replace(/\s+/g, " ").trim();
                    const textOf = node => (node.innerText || node.textContent || "")
                      .replace(/\s+/g, " ").trim();
                    const usable = node => {
                      const text = textOf(node);
                      const meta = labelOf(node);
                      return visible(node)
                        && !node.disabled
                        && node.getAttribute("aria-disabled") !== "true"
                        && !node.closest(".active, [aria-current='page']")
                        && !/p[aá]gina\s*(atual|current)|current\s*page/i.test(meta)
                        && !/^ver\s+vaga$/i.test(text);
                    };
                    const continuation = node => {
                      const meta = labelOf(node);
                      return usable(node) && /(?:carregar|mostrar|exibir|load|show).{0,24}(?:mais|more|vaga|vagas|resultado|result)/i.test(meta)
                        || usable(node) && /(?:mais\s+vagas|pr[oó]xim[oa]|proxim[oa]|next|seguinte|next\s+page|p[aá]gina\s+seguinte)/i.test(meta);
                    };
                    let candidate = nodes.find(continuation);
                    if (!candidate) {
                      const pageNodes = Array.from(document.querySelectorAll(
                        ".pagination a, .pagination button, [class*='pagination'] a, [class*='pagination'] button, [aria-label*='p[aá]gina' i], [aria-label*='page' i]"
                      ));
                      const pages = pageNodes
                        .filter(usable)
                        .map(node => {
                          const match = (textOf(node) + " " + labelOf(node)).match(/\b(\d+)\b/);
                          return {node: node, number: match ? Number(match[1]) : 0};
                        })
                        .filter(item => item.number > 0);
                      const active = Array.from(document.querySelectorAll(
                        ".pagination .active, .pagination [aria-current='page'], [class*='pagination'] .active"
                      ))
                        .map(node => {
                          const match = (textOf(node) + " " + labelOf(node)).match(/\b(\d+)\b/);
                          return match ? Number(match[1]) : 0;
                        })
                        .find(number => number > 0) || 0;
                      candidate = pages
                        .filter(item => item.number > active)
                        .sort((left, right) => left.number - right.number)[0]?.node
                        || pages.sort((left, right) => right.number - left.number)[0]?.node;
                    }
                    const controls = nodes
                      .filter(node => visible(node))
                      .map(node => labelOf(node))
                      .filter(label => label)
                      .filter((label, index, values) => values.indexOf(label) === index)
                      .slice(-40);
                    const scrollables = [
                      document.scrollingElement,
                      ...Array.from(document.querySelectorAll("body *"))
                        .filter(node => node.scrollHeight > node.clientHeight + 200)
                    ];
                    for (const node of scrollables.slice(0, 40)) {
                      node.scrollTop = node.scrollHeight;
                    }
                    window.scrollTo(0, document.body.scrollHeight);
                    if (candidate) {
                      const label = labelOf(candidate);
                      candidate.click();
                      return {clicked: label, controls: controls};
                    }
                    return {clicked: "", controls: controls};
                    """,
                )
                last_action = str((action or {}).get("clicked") or "")
                last_controls = (action or {}).get("controls") or []
            else:
                last_action = ""
                driver.execute_script(
                    "window.scrollTo(0, document.body.scrollHeight);"
                )
            previous_count = len(collected)
            time.sleep(2 if last_action else 1)
        if not collected:
            raise RuntimeError("BTG did not expose public vacancy cards after rendering")
        rows = []
        for item in collected.values():
            row = _btg_row(
                item["href"],
                item["title"],
                location=item.get("location", ""),
                raw=item.get("raw", ""),
            )
            if row:
                rows.append(row)
        if not current["total"] or len(collected) < current["total"]:
            error = RuntimeError(
                f"BTG rendered only {len(collected)}/{current['total'] or '?'} vacancy cards "
                f"(continuation={last_action or 'none'}; controls={'; '.join(last_controls[-20:])})"
            )
            error.rows = rows
            raise error
        if not rows:
            raise RuntimeError("BTG rendered no Brazil vacancy cards")
        unique = {row["native_id"] or row["url"]: row for row in rows}
        return list(unique.values())
    finally:
        from ._rendered import _close_driver
        _close_driver(driver)


# Espera renderizada do BTG via Browserless: rola a página pública e aciona
# o mesmo controle público de continuação ("carregar mais vagas") que o
# Chromium local já aciona, até expor o total anunciado ou esgotar as
# tentativas. Sem login, cookies ou resolução de desafio: se o Akamai
# entregar bloqueio mesmo renderizado, browserless_content registra a
# falha isolada e a última coleta é preservada pelo pipeline.
_BTG_BROWSERLESS_WAIT_FUNCTION = r"""
async () => {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const uniqueCards = () => {
    const ids = new Set();
    for (const anchor of document.querySelectorAll("a[href]")) {
      const match = (anchor.href || "").match(/\/vagas\/[^?#]*\/(\d{6,})(?:[?#]|$)/)
        || (anchor.href || "").match(/[?&]gh_jid=(\d{6,})/);
      if (match) ids.add(match[1]);
    }
    return ids.size;
  };
  const announcedTotal = () => {
    const text = (document.querySelector(".vacancies-found") || {}).innerText || "";
    const match = text.match(/([\d.]+)\s+vagas encontradas/i);
    return match ? Number(match[1].replace(/\./g, "")) : 0;
  };
  for (let attempt = 0; attempt < 12; attempt += 1) {
    const total = announcedTotal();
    if (total && uniqueCards() >= total) return true;
    window.scrollTo(0, document.body.scrollHeight);
    const candidate = Array.from(
      document.querySelectorAll("button, a, [role='button']")
    ).find(node => {
      const label = ((node.innerText || node.textContent || "") + " "
        + (node.getAttribute("aria-label") || "")).replace(/\s+/g, " ").trim();
      return !node.disabled
        && /(?:carregar|mostrar|exibir|load|show).{0,24}(?:mais|more|vaga|vagas|resultado|result)/i.test(label);
    });
    if (!candidate) {
      await sleep(1000);
      if (!total) return uniqueCards() > 0;
      continue;
    }
    candidate.click();
    await sleep(1500);
  }
  return true;
}
"""


def _btg_announced_total(markup):
    match = re.search(r"([\d.]+)\s+vagas encontradas", strip_html(markup), re.I)
    if not match:
        return 0
    try:
        return int(match.group(1).replace(".", ""))
    except ValueError:
        return 0


def _btg_browserless_rows():
    """Último recurso do BTG: página pública renderizada via Browserless."""
    markup, health = browserless_content(
        BTG_URL,
        source="btg",
        wait_selector=".card-job",
        wait_function=_BTG_BROWSERLESS_WAIT_FUNCTION,
        wait_function_timeout_ms=(
            _configured_int("BTG_RENDER_TIMEOUT", 90, maximum=120) * 1000
        ),
    )
    unique = {}
    items = _btg_listing_items(markup)
    for row in _btg_listing_rows(markup):
        unique[row["native_id"] or row["url"]] = row
    rows = list(unique.values())
    if not rows:
        raise BrowserlessUnavailable(
            "BTG renderizado via Browserless sem cards públicos de vagas",
            reason="invalid_content",
            health=dict(health, status="error", reason="invalid_content"),
        )
    total = _btg_announced_total(markup)
    raw_ids = {_btg_native_id(href) or href for href, _title, _location in items}
    if not total or len(raw_ids) < total:
        # Parcial não vira sucesso: o pipeline preserva a última coleta e
        # ainda aproveita as linhas lidas, como no renderizado local.
        error = RuntimeError(
            f"BTG via Browserless renderizou {len(raw_ids)}/{total or '?'} cards de vagas"
        )
        error.rows = rows
        error.browserless_health = {"browserless": health}
        raise error
    return BrowserlessRows(rows, health)


def fetch_btg():
    """BTG: vias diretas primeiro; Browserless orçamentado só no fim.

    Cada via direta (Chromium local, listagem e sitemap+detalhes) falha de
    forma isolada e registrada — antes, um 403 Akamai na listagem impedia
    até a tentativa do sitemap. Se todas falharem, a página pública é
    renderizada via Browserless; sem Browserless configurado, o erro
    combinado preserva a última coleta pelo pipeline, como hoje.
    """
    enabled = browserless_sources_enabled()
    errors = []
    partial_rows = []
    try:
        rows = _btg_rendered_rows()
        if rows:
            return rows
        errors.append("renderizado local sem cards")
    except Exception as error:  # noqa: BLE001 - via isolada, registrada abaixo
        partial_rows = list(getattr(error, "rows", None) or [])
        errors.append(f"renderizado local: {error}")

    try:
        listing = get_text(BTG_URL, timeout=45, retries=3)
        rows = _btg_listing_rows(listing)
        if rows:
            unique = {row["native_id"] or row["url"]: row for row in rows}
            total = _btg_announced_total(listing)
            ids = {_btg_native_id(href) or href for href, _title, _location in _btg_listing_items(listing)}
            if total and len(ids) >= total:
                return list(unique.values())
            partial_rows = list({row["native_id"] or row["url"]: row
                                 for row in partial_rows + list(unique.values())}.values())
            errors.append(f"listagem incompleta ({len(ids)}/{total or '?'})")
        else:
            errors.append(f"listagem sem cards ({len(listing)} bytes)")
    except Exception as error:  # noqa: BLE001 - via isolada, registrada abaixo
        if not enabled:
            if partial_rows:
                failure = RuntimeError(f"btg: renderização incompleta; listagem: {error}")
                failure.rows = partial_rows
                raise failure from error
            raise
        errors.append(f"listagem: {error}")

    try:
        sitemap = get_text(BTG_SITEMAP_URL, timeout=45, retries=3)
        urls = _sitemap_urls(sitemap)
        if not urls:
            errors.append(f"sitemap sem URLs de vagas ({len(sitemap)} bytes)")
        else:
            workers = _configured_int("BTG_WORKERS", 8, maximum=12)
            details, failed = {}, []
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = {
                    executor.submit(_btg_detail_fetch, url): url for url in urls
                }
                for future in as_completed(futures):
                    url = futures[future]
                    try:
                        row = future.result()
                        if row:
                            details[row["native_id"] or row["url"]] = row
                    except Exception:
                        failed.append(url)
            if failed:
                partial_rows = list({row["native_id"] or row["url"]: row
                                     for row in partial_rows + list(details.values())}.values())
                if not enabled:
                    error = RuntimeError(f"btg detail requests failed on {len(failed)}/{len(urls)} pages")
                    error.rows = partial_rows
                    raise error
                errors.append(
                    f"sitemap: detalhes falharam em {len(failed)}/{len(urls)} páginas"
                )
            elif not details:
                errors.append("sitemap sem vagas brasileiras utilizáveis")
            else:
                return list(details.values())
    except Exception as error:  # noqa: BLE001 - via isolada, registrada abaixo
        if not enabled:
            if partial_rows:
                failure = RuntimeError(f"btg: listagem incompleta; sitemap: {error}")
                failure.rows = partial_rows
                raise failure from error
            raise
        errors.append(f"sitemap: {error}")

    if not enabled:
        failure = RuntimeError("btg: " + "; ".join(errors))
        failure.rows = partial_rows
        raise failure
    try:
        return _btg_browserless_rows()
    except BrowserlessUnavailable as error:
        combined = RuntimeError(
            "btg: vias diretas falharam ("
            + "; ".join(errors)
            + f"); Browserless indisponível ({error.reason}): {error}"
        )
        combined.rows = partial_rows
        combined.browserless_health = error.browserless_health
        raise combined from error
    except RuntimeError as error:
        # Renderização parcial via Browserless: preserva o snapshot e
        # aproveita as linhas lidas (ou as do sitemap, se houver mais).
        if partial_rows:
            error.rows = list({row["native_id"] or row["url"]: row
                               for row in partial_rows + list(getattr(error, "rows", None) or [])}.values())
        raise

TARGETS = (
    ("btg", fetch_btg),
    ("luza", fetch_luza),
)
