# -*- coding: utf-8 -*-
"""Renderização de páginas públicas: Chromium local e fallback Browserless.

O Browserless é usado apenas como renderizador de página pública quando a
via direta de uma fonte aprovada (BTG, The Muse, os 21 tenants Rippling e
ESIG Group) falha por bloqueio anti-robô. Não há login,
cookies de sessão, resolução de CAPTCHA nem rotação de identidade: se a
página renderizada entregar desafio/bloqueio, a falha é registrada e a
fonte preserva a última coleta, sem nova tentativa.
"""
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from ._errors import BLOCKED, FORMAT, classify_error


def _existing_executable(candidates):
    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _positive_int_env(name, default, minimum=1, maximum=8):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


# A single catalog runner can exhaust the Chromium process/file-descriptor budget when
# several rendered portals start browsers at the same time. Keep source-level
# HTTP concurrency unchanged, but serialize browser sessions to a small pool.
_BROWSER_SLOTS = _positive_int_env("COLLECTOR_BROWSER_WORKERS", 2, maximum=4)
_BROWSER_START_RETRIES = _positive_int_env(
    "COLLECTOR_BROWSER_START_RETRIES", 3, maximum=5
)
_BROWSER_SLOT_TIMEOUT = max(
    15.0,
    float(os.environ.get("COLLECTOR_BROWSER_SLOT_TIMEOUT") or 90.0),
)
_BROWSER_SEMAPHORE = threading.BoundedSemaphore(_BROWSER_SLOTS)


def _webdriver():
    """Create a bounded, retrying headless driver for rendered career pages.

    Selenium Manager may download or select a driver for the wrong architecture
    on mixed hosted/self-hosted runners. Prefer explicitly configured/system
    binaries, while retaining Selenium Manager as a fallback for hosted CI
    environments.
    Browser sessions are limited independently from source HTTP workers so one
    unstable portal cannot exhaust the runner and make other rendered portals
    fail with the same Chrome startup error.
    """
    try:
        from selenium import webdriver
    except ImportError as error:
        raise RuntimeError("Selenium is required for this rendered careers page") from error

    last_error = None
    for attempt in range(1, _BROWSER_START_RETRIES + 1):
        acquired = _BROWSER_SEMAPHORE.acquire(timeout=_BROWSER_SLOT_TIMEOUT)
        if not acquired:
            raise RuntimeError(
                "timed out waiting for an available rendered-browser slot"
            )
        try:
            options = webdriver.ChromeOptions()
            for argument in (
                "--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                "--disable-gpu", "--disable-extensions",
                "--disable-background-networking", "--disable-notifications",
                "--window-size=1440,3000", "--lang=pt-BR",
            ):
                options.add_argument(argument)
            options.page_load_strategy = "eager"

            browser_binary = _existing_executable((
                os.environ.get("CHROME_BINARY"),
                os.environ.get("CHROMIUM_BINARY"),
                "chromium",
                "chromium-browser",
                "google-chrome",
                "google-chrome-stable",
            ))
            if browser_binary:
                options.binary_location = browser_binary

            driver_binary = _existing_executable((
                os.environ.get("CHROMEDRIVER_PATH"),
                "chromedriver",
            ))
            if driver_binary:
                from selenium.webdriver.chrome.service import Service
                driver = webdriver.Chrome(
                    service=Service(executable_path=driver_binary),
                    options=options,
                )
            else:
                driver = webdriver.Chrome(options=options)
            setattr(driver, "_collector_browser_slot", True)
            return driver
        except Exception as error:
            _BROWSER_SEMAPHORE.release()
            last_error = error
            if attempt < _BROWSER_START_RETRIES:
                time.sleep(min(8.0, 2.0 * attempt))
    raise RuntimeError(
        "Chrome session could not start after "
        f"{_BROWSER_START_RETRIES} attempts: {last_error}"
    ) from last_error


def _close_driver(driver):
    """Quit a driver and always return its bounded browser slot."""
    if driver is None:
        return
    try:
        driver.quit()
    finally:
        if getattr(driver, "_collector_browser_slot", False) is True:
            setattr(driver, "_collector_browser_slot", False)
            _BROWSER_SEMAPHORE.release()

def _visible_links(driver, href_pattern):
    rows = driver.execute_script(
        """
        const pattern = arguments[0];
        const regex = new RegExp(pattern, "i");
        const seen = new Set(), rows = [];
        for (const anchor of document.querySelectorAll("a[href]")) {
          const href = anchor.href || "";
          if (!regex.test(href) || seen.has(href)) continue;
          const text = (anchor.innerText || anchor.textContent || "")
            .replace(/\\s+/g, " ").trim();
          if (!text) continue;
          seen.add(href);
          rows.push([href, text]);
        }
        return rows;
        """,
        href_pattern,
    ) or []
    return [(str(href), str(text)) for href, text in rows]


def rendered_links(url, href_pattern, timeout=45):
    """Return unique (href, text) pairs from visible public vacancy links."""
    driver = _webdriver()
    try:
        driver.set_page_load_timeout(timeout)
        driver.get(url)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rows = _visible_links(driver, href_pattern)
            if rows:
                return rows
            time.sleep(1)
        raise RuntimeError("no public vacancy links after JavaScript rendering")
    finally:
        _close_driver(driver)


def _next_pagination_control(driver):
    """Return the next enabled pagination control from common public boards."""
    return driver.execute_script(
        r"""
        const visible = element => {
          if (!element) return false;
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          return style.display !== "none" && style.visibility !== "hidden" &&
            rect.width > 0 && rect.height > 0;
        };
        const disabled = element => {
          if (!element) return true;
          const parent = element.closest("li");
          return element.disabled || element.getAttribute("aria-disabled") === "true" ||
            element.classList.contains("disabled") ||
            (parent && parent.classList.contains("disabled"));
        };
        const label = element => [
          element.getAttribute("aria-label") || "",
          element.getAttribute("title") || "",
          element.innerText || element.textContent || ""
        ].join(" ").replace(/\s+/g, " ").trim().toLowerCase();

        const explicit = [...document.querySelectorAll('a[rel="next"],button[rel="next"]')]
          .find(element => visible(element) && !disabled(element));
        if (explicit) return explicit;

        const containers = [
          ...document.querySelectorAll(
            'nav, ul.pagination, .pagination, [class*="pagination"], [aria-label*="pag"]'
          )
        ];
        const candidates = [];
        for (const container of containers) {
          for (const element of container.querySelectorAll("a,button")) {
            if (!visible(element) || disabled(element)) continue;
            const text = label(element);
            if (/pr[oó]xim|next/.test(text) || /^(>|›|»)$/.test(text)) {
              candidates.push(element);
            }
          }
        }
        if (candidates.length) return candidates[0];

        const active = document.querySelector(
          'li.active, li.page-item.active, [aria-current="page"]'
        );
        if (active) {
          let sibling = active.nextElementSibling;
          while (sibling) {
            const element = sibling.matches("a,button")
              ? sibling : sibling.querySelector("a,button");
            if (element && visible(element) && !disabled(element)) return element;
            sibling = sibling.nextElementSibling;
          }
        }
        return null;
        """
    )


def rendered_paginated_links(
    url,
    href_pattern,
    timeout=120,
    max_pages=100,
    initial_timeout=25,
    page_change_timeout=15,
):
    """Collect vacancy links across a JavaScript-rendered paginated board.

    The helper follows the board's visible "next" control instead of guessing
    query-string parameters. It stops when there is no enabled next control,
    when a page repeats, when a pagination wait expires, or when ``max_pages``
    is reached.
    """
    driver = _webdriver()
    try:
        driver.set_page_load_timeout(timeout)
        driver.get(url)
        deadline = time.monotonic() + timeout
        first_wait = max(1.0, min(float(timeout), float(initial_timeout)))
        change_wait = max(1.0, min(float(timeout), float(page_change_timeout)))
        collected = {}
        seen_pages = set()

        for page_index in range(max_pages):
            rows = []
            page_limit = first_wait if page_index == 0 else change_wait
            page_deadline = min(deadline, time.monotonic() + page_limit)
            while time.monotonic() < page_deadline:
                rows = _visible_links(driver, href_pattern)
                if rows:
                    break
                time.sleep(0.5)
            if not rows:
                if collected:
                    break
                raise RuntimeError("no public vacancy links after JavaScript rendering")

            fingerprint = tuple(sorted(href for href, _text in rows))
            if fingerprint in seen_pages:
                break
            seen_pages.add(fingerprint)
            for href, text in rows:
                collected.setdefault(href, text)

            if time.monotonic() >= deadline:
                break

            control = _next_pagination_control(driver)
            if control is None:
                break

            previous_url = driver.current_url
            driver.execute_script(
                "arguments[0].scrollIntoView({block: 'center'});", control
            )
            driver.execute_script("arguments[0].click();", control)

            changed = False
            change_deadline = min(deadline, time.monotonic() + change_wait)
            while time.monotonic() < change_deadline:
                time.sleep(0.25)
                current = _visible_links(driver, href_pattern)
                current_fingerprint = tuple(sorted(href for href, _text in current))
                if current_fingerprint and (
                    current_fingerprint != fingerprint or driver.current_url != previous_url
                ):
                    changed = True
                    break
            if not changed:
                break
        else:
            raise RuntimeError(
                f"pagination exceeded the safety limit of {max_pages} pages"
            )

        if not collected:
            raise RuntimeError("rendered pagination returned no public vacancy links")
        return list(collected.items())
    finally:
        _close_driver(driver)


# ---------------------------------------------------------------------------
# Fallback Browserless (renderização remota orçamentada)
#
# Reusa a configuração já existente para o Glassdoor (BROWSERLESS_ENDPOINT,
# BROWSERLESS_TOKEN e BROWSERLESS_WAIT_MS, com a mesma validação de host e
# caminho), mas com interruptor próprio desligado por padrão:
# BROWSERLESS_SOURCES_ENABLED. O orçamento é compartilhado entre as fontes
# aprovadas na mesma execução (chamadas e tempo), para o custo ficar
# limitado mesmo se todas falharem na via direta ao mesmo tempo.
#
# Dimensionamento (2026-12-28): The Muse pode pedir até 45 páginas
# (MAX_PAGES), BTG 1, ESIG 1 e cada tenant Rippling 1 página com
# pageSize=100 e country=BR (máximo de 16 vagas BR por tenant na seed de
# 2026-12-12; 77 vagas BR nos 21 tenants) — 68 chamadas no pior caso
# medido, acima do padrão anterior de 50. O padrão sobe para 80 chamadas
# (folga de 12 para páginas extras de tenants que passem de 100 vagas BR)
# mantendo o teto rígido de 100. O tempo é a janela decorrida desde a
# primeira chamada (não a soma das durações): as 45 páginas sequenciais
# do The Muse mais os tenants Rippling concorrentes não cabem com folga
# em 300s, então o padrão sobe para 600s, mantendo o teto de 900s. Quem
# limita o custo é o teto de chamadas; a janela maior só evita que uma
# fonte tardia encontre o orçamento de tempo esgotado sem ter chamado.
_BROWSERLESS_ENABLED_VALUES = {"1", "true", "yes", "on"}
_BROWSERLESS_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_BROWSERLESS_BLOCKED_CODES = frozenset({401, 403, 407, 429, 451})
_BROWSERLESS_CHALLENGE_MARKERS = (
    "just a moment...",
    "cf-chl-",
    "challenges.cloudflare.com",
    "access denied",
    "pardon our interruption",
)
MAX_BROWSERLESS_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_BROWSERLESS_MAX_CALLS = 80
MAX_BROWSERLESS_MAX_CALLS = 100
DEFAULT_BROWSERLESS_TIME_BUDGET_SECONDS = 600
MAX_BROWSERLESS_TIME_BUDGET_SECONDS = 900

_BROWSERLESS_LOCK = threading.Lock()
_BROWSERLESS_STATE = {
    "calls": 0,
    "by_source": {},
    "seconds_by_source": {},
    "started": None,
}


class BrowserlessUnavailable(RuntimeError):
    """Fallback Browserless indisponível, bloqueado ou sem orçamento."""

    def __init__(self, message, *, reason, health):
        super().__init__(message)
        self.reason = reason
        self.health = health
        self.browserless_health = {"browserless": health}


class BrowserlessRows(list):
    """Linhas coletadas via Browserless, com o uso registrado para a saúde."""

    def __init__(self, rows, health):
        super().__init__(rows)
        self.browserless_health = {"browserless": health}


def _browserless_env_int(name, default, minimum, maximum):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


def browserless_sources_enabled():
    """Interruptor próprio das fontes, desligado por padrão (como no Glassdoor)."""
    return (
        str(os.environ.get("BROWSERLESS_SOURCES_ENABLED", "false"))
        .strip()
        .casefold()
        in _BROWSERLESS_ENABLED_VALUES
    )


def browserless_blocked_error(error):
    """True quando a via direta falhou por bloqueio anti-robô.

    Usa a taxonomia de ``_errors`` (401/403/407/429/451, marcadores de
    desafio na mensagem, seguindo a cadeia de causas). Erro de formato
    também conta quando é JSON inválido: desafio Cloudflare/Akamai pode
    voltar como HTML com HTTP 200, e ``get_json`` reporta isso como JSON
    inválido — sem o corpo da resposta não dá para distinguir de uma
    mudança de formato, então o custo do engano é uma chamada
    orçamentada e a falha continua registrada se o renderizado também
    não entregar o payload. Indisponibilidade (5xx/rede) e timeout não
    disparam o fallback: renderizar não conserta portal fora do ar.
    """
    if "expecting value" in str(error).casefold():
        # JSON inválido embrulhado em RuntimeError genérico (sem a
        # categoria de formato do _errors) continua sendo o desafio
        # HTML descrito acima.
        return True
    category = classify_error(error)
    if category == BLOCKED:
        return True
    if category != FORMAT:
        return False
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, json.JSONDecodeError):
            return True
        current = current.__cause__ or current.__context__
    return "expecting value" in str(error).casefold()


def browserless_challenge_markup(markup):
    """True quando o HTML direto é uma página de desafio anti-robô."""
    lowered = (markup or "")[:50000].casefold()
    return len(markup or "") < 50000 and any(
        marker in lowered for marker in _BROWSERLESS_CHALLENGE_MARKERS
    )


def rendered_json_payload(markup):
    """Extrai o JSON de uma API pública renderizada pelo Chromium.

    O navegador mostra a resposta JSON dentro de ``<pre>`` (ou como texto
    puro); o payload é o mesmo da via direta, sem campos novos.
    """
    import html as _html

    match = re.search(r"<pre\b[^>]*>(.*?)</pre>", markup or "", re.I | re.S)
    text = _html.unescape(match.group(1) if match else (markup or "")).strip()
    if not text.startswith(("{", "[")):
        starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
        end = max(text.rfind("}"), text.rfind("]"))
        if not starts or end <= min(starts):
            raise ValueError("página renderizada sem JSON da API pública")
        text = text[min(starts):end + 1]
    return json.loads(text)


def _browserless_max_calls():
    return _browserless_env_int(
        "BROWSERLESS_SOURCES_MAX_CALLS",
        DEFAULT_BROWSERLESS_MAX_CALLS,
        0,
        MAX_BROWSERLESS_MAX_CALLS,
    )


def _browserless_time_budget_seconds():
    return _browserless_env_int(
        "BROWSERLESS_SOURCES_TIME_BUDGET_SECONDS",
        DEFAULT_BROWSERLESS_TIME_BUDGET_SECONDS,
        0,
        MAX_BROWSERLESS_TIME_BUDGET_SECONDS,
    )


def reset_browserless_budget():
    """Zera o orçamento compartilhado (testes e nova execução no processo)."""
    with _BROWSERLESS_LOCK:
        _BROWSERLESS_STATE["calls"] = 0
        _BROWSERLESS_STATE["by_source"] = {}
        _BROWSERLESS_STATE["seconds_by_source"] = {}
        _BROWSERLESS_STATE["started"] = None


def _browserless_health(source, status, reason=""):
    with _BROWSERLESS_LOCK:
        calls = int(_BROWSERLESS_STATE["by_source"].get(source, 0))
        total_calls = int(_BROWSERLESS_STATE["calls"])
        seconds = float(_BROWSERLESS_STATE["seconds_by_source"].get(source, 0.0))
    return {
        "source": source,
        "status": status,
        "reason": reason,
        "calls": calls,
        "total_calls": total_calls,
        "max_calls": _browserless_max_calls(),
        "seconds": round(seconds, 1),
        "time_budget_seconds": _browserless_time_budget_seconds(),
    }


def _browserless_endpoint():
    """Mesma validação anti-SSRF do Glassdoor: host e caminho aprovados."""
    raw = str(os.environ.get("BROWSERLESS_ENDPOINT") or "").strip().rstrip("/")
    if not raw:
        raise ValueError("BROWSERLESS_ENDPOINT ausente")
    parsed = urllib.parse.urlsplit(raw)
    host = (parsed.hostname or "").casefold()
    if parsed.scheme.casefold() not in {"http", "https"} or not host:
        raise ValueError("endpoint Browserless deve usar HTTP(S)")
    if parsed.username or parsed.password:
        raise ValueError("endpoint Browserless não pode conter credenciais")
    if host not in _BROWSERLESS_LOCAL_HOSTS and not (
        host == "browserless.io" or host.endswith(".browserless.io")
    ):
        raise ValueError("host não aprovado para Browserless")
    if host not in _BROWSERLESS_LOCAL_HOSTS and parsed.scheme.casefold() != "https":
        raise ValueError("endpoint Browserless remoto exige HTTPS")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("porta inválida no endpoint Browserless") from error
    if port is not None and host not in _BROWSERLESS_LOCAL_HOSTS:
        raise ValueError("endpoint Browserless remoto não pode informar porta")
    path = parsed.path.rstrip("/")
    if not (path.endswith("/content") or path.endswith("/chromium/content")):
        raise ValueError(
            "endpoint Browserless deve terminar em /content ou /chromium/content"
        )
    return raw


def _browserless_token():
    token = str(os.environ.get("BROWSERLESS_TOKEN") or "").strip()
    if not token:
        raise ValueError("BROWSERLESS_TOKEN ausente")
    return token


class _NoBrowserlessRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _open_browserless(request, timeout):
    return urllib.request.build_opener(_NoBrowserlessRedirect()).open(request, timeout=timeout)


def _reserve_browserless_call(source):
    """Reserva chamada pelo tempo decorrido desde o início do orçamento compartilhado."""
    max_calls = _browserless_max_calls()
    time_budget = _browserless_time_budget_seconds()
    now = time.monotonic()
    with _BROWSERLESS_LOCK:
        started = _BROWSERLESS_STATE["started"]
        elapsed = 0.0 if started is None else now - started
        if _BROWSERLESS_STATE["calls"] >= max_calls:
            raise BrowserlessUnavailable(
                "orçamento de chamadas Browserless esgotado nesta execução",
                reason="budget_exhausted",
                health=_browserless_health_locked(source, "budget_exhausted"),
            )
        if time_budget - elapsed < 5.0:
            raise BrowserlessUnavailable(
                "orçamento de tempo Browserless esgotado nesta execução",
                reason="time_budget_exhausted",
                health=_browserless_health_locked(source, "time_budget_exhausted"),
            )
        if started is None:
            _BROWSERLESS_STATE["started"] = now
            elapsed = 0.0
        _BROWSERLESS_STATE["calls"] += 1
        by_source = _BROWSERLESS_STATE["by_source"]
        by_source[source] = int(by_source.get(source, 0)) + 1
        remaining = max(0.0, time_budget - elapsed)
    return remaining


def _browserless_health_locked(source, status, reason=""):
    """Health snapshot com o lock já tomado (uso interno da reserva)."""
    return {
        "source": source,
        "status": status,
        "reason": reason or status,
        "calls": int(_BROWSERLESS_STATE["by_source"].get(source, 0)),
        "total_calls": int(_BROWSERLESS_STATE["calls"]),
        "max_calls": _browserless_max_calls(),
        "seconds": round(
            float(_BROWSERLESS_STATE["seconds_by_source"].get(source, 0.0)), 1
        ),
        "time_budget_seconds": _browserless_time_budget_seconds(),
    }


def _record_browserless_seconds(source, seconds):
    with _BROWSERLESS_LOCK:
        by_source = _BROWSERLESS_STATE["seconds_by_source"]
        by_source[source] = float(by_source.get(source, 0.0)) + seconds


def browserless_content(
    url,
    *,
    source,
    wait_selector=None,
    wait_function=None,
    wait_function_timeout_ms=None,
    timeout_seconds=None,
):
    """Renderiza uma URL pública via Browserless Content API (uma tentativa).

    Retorna ``(html, health)``. Levanta ``BrowserlessUnavailable`` com
    ``reason`` em {disabled, misconfigured, budget_exhausted,
    time_budget_exhausted, blocked, browserless_http_error,
    browserless_unavailable, invalid_content} quando o fallback não pode
    entregar a página — inclusive quando o portal responde desafio/bloqueio
    mesmo renderizado (``X-Response-Code`` ou marcador de desafio), caso em
    que não há nova tentativa.
    """
    if not browserless_sources_enabled():
        raise BrowserlessUnavailable(
            "fallback Browserless desativado (BROWSERLESS_SOURCES_ENABLED)",
            reason="disabled",
            health=_browserless_health(source, "disabled", "disabled"),
        )
    try:
        endpoint = _browserless_endpoint()
        token = _browserless_token()
    except ValueError as error:
        raise BrowserlessUnavailable(
            f"fallback Browserless mal configurado: {error}",
            reason="misconfigured",
            health=_browserless_health(source, "misconfigured", "misconfigured"),
        ) from error

    remaining = _reserve_browserless_call(source)
    if timeout_seconds is None:
        timeout_seconds = _browserless_env_int(
            "BROWSERLESS_SOURCES_TIMEOUT_SECONDS", 60, 5, 120
        )
    if wait_function_timeout_ms:
        timeout_seconds = max(
            float(timeout_seconds), wait_function_timeout_ms / 1000.0 + 15.0
        )
    timeout_seconds = min(float(timeout_seconds), remaining)

    # Divide o prazo do cliente entre navegação e esperas, com margem para
    # transporte. O timeout do socket não garante cancelamento ou cobrança
    # do serviço remoto após a desconexão.
    remote_ms = max(1, int(timeout_seconds * 1000) - 500)
    stages = 1 + bool(wait_selector) + bool(wait_function) + 1
    stage_ms = max(1, remote_ms // stages)
    payload = {
        "url": url,
        "waitForTimeout": min(_browserless_env_int("BROWSERLESS_WAIT_MS", 3000, 0, 15000), stage_ms),
        "gotoOptions": {"waitUntil": "networkidle2", "timeout": stage_ms},
        "bestAttempt": True,
    }
    if wait_selector:
        payload["waitForSelector"] = {"selector": wait_selector, "timeout": min(30000, stage_ms)}
    if wait_function:
        payload["waitForFunction"] = {
            "fn": wait_function,
            "timeout": min(int(wait_function_timeout_ms or 30000), stage_ms),
        }
    separator = "&" if "?" in endpoint else "?"
    target = f"{endpoint}{separator}{urllib.parse.urlencode({'token': token})}"
    request = urllib.request.Request(
        target,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "User-Agent": "TodasAsVagasBrowserless/1.0 (+public-catalog)",
            "Accept": "text/html,application/xhtml+xml",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    started = time.monotonic()
    try:
        with _open_browserless(request, timeout=timeout_seconds) as response:
            body = response.read(MAX_BROWSERLESS_RESPONSE_BYTES + 1)
            headers = getattr(response, "headers", None)
            site_code = ""
            if headers is not None and hasattr(headers, "get"):
                site_code = str(headers.get("X-Response-Code") or "").strip()
    except urllib.error.HTTPError as error:
        _record_browserless_seconds(source, time.monotonic() - started)
        raise BrowserlessUnavailable(
            f"Browserless respondeu HTTP {error.code} ao renderizar {source}",
            reason="browserless_http_error",
            health=_browserless_health(
                source, "error", "browserless_http_error"
            ),
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        _record_browserless_seconds(source, time.monotonic() - started)
        raise BrowserlessUnavailable(
            f"Browserless indisponível ao renderizar {source}: "
            f"{type(error).__name__}",
            reason="browserless_unavailable",
            health=_browserless_health(
                source, "error", "browserless_unavailable"
            ),
        ) from error
    _record_browserless_seconds(source, time.monotonic() - started)

    if len(body) > MAX_BROWSERLESS_RESPONSE_BYTES:
        raise BrowserlessUnavailable(
            f"página renderizada de {source} excedeu "
            f"{MAX_BROWSERLESS_RESPONSE_BYTES} bytes",
            reason="invalid_content",
            health=_browserless_health(source, "error", "invalid_content"),
        )
    text = body.decode("utf-8", "replace")
    try:
        site_status = int(site_code)
    except (TypeError, ValueError):
        site_status = 0
    lowered = text[:50000].casefold()
    challenge = len(text) < 50000 and any(
        marker in lowered for marker in _BROWSERLESS_CHALLENGE_MARKERS
    )
    # X-Response-Code é o status da primeira resposta do documento
    # (documentação do Browserless): num desafio Cloudflare/Akamai que o
    # navegador atravessa, ele continua 403 mesmo com a página real já
    # renderizada. Rejeitar só pelo código anularia o fallback justamente
    # nas fontes bloqueadas; quem decide é o conteúdo final — marcador de
    # desafio, ou corpo pequeno demais para ser a página pedida. Conteúdo
    # real sem marcadores segue para o parser da fonte, que falha de
    # forma isolada se não for o payload esperado.
    blocked_without_content = (
        site_status in _BROWSERLESS_BLOCKED_CODES and len(text.strip()) < 1000
    )
    if challenge or blocked_without_content:
        detail = f"HTTP {site_status}" if site_status else "desafio anti-robô"
        raise BrowserlessUnavailable(
            f"portal respondeu {detail} mesmo renderizado via Browserless "
            f"({source}); falha isolada registrada sem nova tentativa",
            reason="blocked",
            health=_browserless_health(source, "blocked", "blocked"),
        )
    return text, _browserless_health(source, "ok")
