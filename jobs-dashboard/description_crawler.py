# -*- coding: utf-8 -*-
"""Fetch public vacancy details into the private VPS description store.

The crawler is intentionally conservative:
- it reads only the current public catalogue;
- it uses one request at a time by default;
- it obeys robots.txt when the portal publishes a rule;
- it checkpoints every result in SQLite, so an interruption is resumable;
- it never writes descriptions to the repository or the public snapshot.
"""
from __future__ import annotations

import argparse
from collections import Counter, deque
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.robotparser
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import description_store
import inhire_descriptions
from description_quality import assess_row


DEFAULT_CATALOG_URL = (
    "https://raw.githubusercontent.com/edsonjunioor32/"
    "todas-as-vagas/public-data/data/vagas.json"
)
DEFAULT_USER_AGENT = "TodasAsVagasDescriptionIndexer/1.0 (+public-job-index)"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_ROBOTS_BYTES = 512 * 1024
DEFAULT_MIN_DESCRIPTION_CHARS = 120
ROBOTS_RETRY_BASE_SECONDS = 24 * 60 * 60
DEFAULT_OBSCURA_BIN = "/usr/local/bin/obscura"
OBSCURA_FALLBACK_STATUSES = {"http_403", "network_error", "response_too_large"}
# Consecutive Obscura failures on one host after which the rest of the run
# skips the rendered fallback for that host (0 disables the breaker).
DEFAULT_OBSCURA_HOST_FAILURE_LIMIT = 3
# HTTP statuses that confirm the posting was removed by the portal.
GONE_HTTP_STATUSES = frozenset({404, 410})
GONE_RETRY_SECONDS = 30 * 86400
ORACLE_HCM_URL_MARKER = ".oraclecloud.com/hcmui/candidateexperience/"
SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
JOB_MARKERS = (
    "description", "job-description", "jobdescription", "position-description",
    "vacancy-description", "job-details", "jobdetails", "posting", "opening",
    "responsibilities", "requirements", "content-job",
)

OBSCURA_DESCRIPTION_EXPRESSION = r"""
(() => {
  const candidates = [];
  const normalize = (value) => {
    if (!value) return "";
    const root = document.createElement("div");
    root.innerHTML = String(value);
    root.querySelectorAll("script,style,noscript,svg,nav,footer,header,form").forEach((node) => node.remove());
    root.querySelectorAll("br,p,li,h1,h2,h3,h4,h5,h6,section,article,div").forEach((node) => {
      node.appendChild(document.createTextNode("\n"));
    });
    return (root.innerText || root.textContent || "")
      .replace(/\u00a0/g, " ")
      .replace(/[ \t]+/g, " ")
      .replace(/\n[ \t]+/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  };
  const add = (value, kind) => {
    const text = normalize(value);
    if (text) candidates.push({ description: text, kind });
  };
  const walk = (value) => {
    if (Array.isArray(value)) {
      value.forEach(walk);
      return;
    }
    if (!value || typeof value !== "object") return;
    Object.entries(value).forEach(([key, child]) => {
      const normalizedKey = key.toLowerCase();
      if (["description", "jobdescription", "job_description"].includes(normalizedKey) && typeof child === "string") {
        add(child, "jsonld");
      }
      if (child && typeof child === "object") walk(child);
    });
  };
  document.querySelectorAll('script[type="application/ld+json"]').forEach((script) => {
    try { walk(JSON.parse(script.textContent)); } catch (_) {}
  });
  [
    '[data-automation-id="jobPostingDescription"]',
    '[data-testid="job-description"]',
    '[itemprop="description"]',
    '#job-description',
    '#jobDescription',
    '.job-description',
    '.jobDescription',
    '.job-posting-description',
    '.position-description',
    '.vacancy-description',
    '[class*="job-description"]',
    '[class*="jobDescription"]',
    '[id*="job-description"]',
    '[id*="jobDescription"]'
  ].forEach((selector) => {
    document.querySelectorAll(selector).forEach((node) => add(node.innerHTML, "selector"));
  });
  [
    '.job-details__description-content',
    '.job-details__section'
  ].forEach((selector) => {
    const nodes = Array.from(document.querySelectorAll(selector));
    if (nodes.length) {
      add(
        nodes.map((node) => node.innerText || node.textContent || node.innerHTML).join("\n"),
        "oracle_hcm"
      );
    }
  });
  const unique = new Map();
  candidates.forEach((candidate) => {
    if (!unique.has(candidate.description)) unique.set(candidate.description, candidate);
  });
  const best = Array.from(unique.values()).sort((a, b) => b.description.length - a.description.length)[0];
  return JSON.stringify(best || { description: "", kind: "none" });
})()
""".strip()


def clean_text(value: object, limit: int = 60000) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:limit]


class PageParser(HTMLParser):
    """Capture structured job text while excluding navigation and scripts."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.main_depth = 0
        self.job_depth = 0
        self.body_parts: list[str] = []
        self.main_parts: list[str] = []
        self.job_parts: list[str] = []
        self.meta_description = ""
        self._stack: list[tuple[str, bool, bool, bool]] = []
        self._jsonld_depth = 0
        self._jsonld_parts: list[str] = []
        self.jsonld_payloads: list[object] = []

    @staticmethod
    def _attrs(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {str(key).lower(): str(value or "") for key, value in attrs}

    def _is_job_container(self, attrs: dict[str, str]) -> bool:
        value = " ".join(
            (attrs.get("id", ""), attrs.get("class", ""), attrs.get("itemprop", ""))
        ).casefold()
        return any(marker in value for marker in JOB_MARKERS)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        values = self._attrs(attrs)
        if tag == "meta":
            name = (values.get("name") or values.get("property") or "").casefold()
            if name in {"description", "og:description", "twitter:description"}:
                self.meta_description = values.get("content", "")
            return
        if tag in VOID_TAGS:
            return
        if tag == "script":
            script_type = values.get("type", "").casefold()
            self._jsonld_depth = 1 if "ld+json" in script_type else 0
            self._jsonld_parts = []
            self.skip_depth += 1
            self._stack.append((tag, False, False, True))
            return

        is_skip = tag in SKIP_TAGS
        is_main = tag in {"main", "article"}
        is_job = self._is_job_container(values)
        if is_skip:
            self.skip_depth += 1
        if is_main:
            self.main_depth += 1
        if is_job:
            self.job_depth += 1
        self._stack.append((tag, is_main, is_job, is_skip))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "script":
            if self._jsonld_depth and self._jsonld_parts:
                raw = "".join(self._jsonld_parts).strip()
                try:
                    self.jsonld_payloads.append(json.loads(raw))
                except (ValueError, TypeError):
                    pass
            self._jsonld_depth = 0
            self._jsonld_parts = []
        for index in range(len(self._stack) - 1, -1, -1):
            current, is_main, is_job, is_skip = self._stack[index]
            if current != tag:
                continue
            self._stack.pop(index)
            if is_main:
                self.main_depth = max(0, self.main_depth - 1)
            if is_job:
                self.job_depth = max(0, self.job_depth - 1)
            if is_skip:
                self.skip_depth = max(0, self.skip_depth - 1)
            break

    def handle_data(self, data: str) -> None:
        if self._jsonld_depth:
            self._jsonld_parts.append(data)
            return
        if self.skip_depth:
            return
        value = data.strip()
        if not value:
            return
        self.body_parts.append(value)
        if self.main_depth:
            self.main_parts.append(value)
        if self.job_depth:
            self.job_parts.append(value)


def _description_values(value: object) -> list[str]:
    values: list[str] = []
    if isinstance(value, dict):
        kind = str(value.get("@type") or "").casefold()
        if "jobposting" in kind and value.get("description"):
            values.append(str(value["description"]))
        for key, child in value.items():
            if key.casefold() in {"description", "jobdescription", "job_description"}:
                if isinstance(child, str):
                    values.append(child)
                elif isinstance(child, (dict, list)):
                    values.extend(_description_values(child))
            elif key in {"@graph", "mainEntity", "mainEntityOfPage", "item"}:
                values.extend(_description_values(child))
    elif isinstance(value, list):
        for child in value:
            values.extend(_description_values(child))
    return values


def extract_description(
    payload: bytes,
    content_type: str = "",
    *,
    min_chars: int = DEFAULT_MIN_DESCRIPTION_CHARS,
) -> tuple[str, str]:
    """Return the best description and its extraction source."""
    text = payload.decode("utf-8", "replace")
    if "json" in content_type.casefold() or text.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            data = None
        candidates = [
            clean_text(value)
            for value in _description_values(data)
            if len(clean_text(value)) >= min_chars
        ]
        if candidates:
            return max(candidates, key=len), "json"

    parser = PageParser()
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, TypeError):
        return "", "parse_error"

    structured = [
        clean_text(value)
        for payload_item in parser.jsonld_payloads
        for value in _description_values(payload_item)
    ]
    structured = [value for value in structured if len(value) >= min_chars]
    if structured:
        return max(structured, key=len), "jsonld"

    candidates = [
        ("job_container", clean_text(" ".join(parser.job_parts))),
        ("main", clean_text(" ".join(parser.main_parts))),
        ("body", clean_text(" ".join(parser.body_parts))),
        ("summary", clean_text(parser.meta_description)),
    ]
    for kind, value in candidates:
        if len(value) >= min_chars:
            return value, kind
    return "", "no_description"


class FetchError(RuntimeError):
    def __init__(
        self,
        status: str,
        message: str,
        *,
        http_status: int | None = None,
        retryable: bool = True,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.http_status = http_status
        self.retryable = retryable


_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_ORIG_URLOPEN = urllib.request.urlopen
_ORIG_SUBPROCESS_RUN = subprocess.run


def validate_public_url(
    url: str,
    *,
    resolve_dns: bool = True,
    allow_unresolved_dns: bool = False,
) -> str:
    """Validate that a vacancy/robots URL targets a public HTTPS host."""
    raw = str(url or "").strip()
    if not raw or raw.startswith("-") or any(ord(ch) < 32 for ch in raw):
        raise ValueError("URL vazia, com controle ou iniciando com '-'")
    parsed_raw = urllib.parse.urlsplit(raw)
    scheme = parsed_raw.scheme.casefold()
    if scheme not in {"http", "https"}:
        raise ValueError(f"esquema não permitido: {scheme or 'ausente'}")
    candidate = raw.replace("http://", "https://", 1) if scheme == "http" else raw
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.username or parsed.password:
        raise ValueError("URL com credenciais embutidas não é permitida")
    host = (parsed.hostname or "").strip().rstrip(".").casefold()
    if (
        not host
        or host in {"localhost", "metadata.google.internal"}
        or host.endswith(_BLOCKED_HOST_SUFFIXES)
    ):
        raise ValueError(f"host interno bloqueado: {host or 'vazio'}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            raise ValueError(f"IP não público bloqueado: {host}")
        return candidate
    if resolve_dns:
        port = parsed.port or 443
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as error:
            if allow_unresolved_dns:
                return candidate
            raise ValueError(f"falha DNS para {host}: {error}") from error
        if not infos:
            raise ValueError(f"host sem registros DNS utilizáveis: {host}")
        for info in infos:
            try:
                resolved = ipaddress.ip_address(info[4][0])
            except ValueError as error:
                raise ValueError(f"IP resolvido inválido para {host}") from error
            if not resolved.is_global:
                raise ValueError(f"host {host} resolveu para IP não público")
    return candidate


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        validate_public_url(target, resolve_dns=True)
        return super().redirect_request(req, fp, code, msg, headers, target)


_SAFE_OPENER = urllib.request.build_opener(_SafeRedirectHandler)


def _safe_urlopen(request: urllib.request.Request, timeout: float):
    if urllib.request.urlopen is _ORIG_URLOPEN:
        return _SAFE_OPENER.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def fetch_page(
    url: str,
    *,
    timeout: float,
    user_agent: str,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> tuple[bytes, str, int]:
    try:
        safe_url = validate_public_url(
            url,
            resolve_dns=True,
            allow_unresolved_dns=(urllib.request.urlopen is not _ORIG_URLOPEN),
        )
    except ValueError as error:
        raise FetchError("blocked_url", str(error)[:200], retryable=False) from error
    request = urllib.request.Request(
        safe_url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.1",
        },
    )
    try:
        with _safe_urlopen(request, timeout=timeout) as response:
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError(
                    "response_too_large",
                    f"resposta maior que {max_bytes} bytes",
                    retryable=False,
                )
            return body, response.headers.get("Content-Type", ""), response.status
    except urllib.error.HTTPError as error:
        retryable = error.code in {408, 425, 429} or error.code >= 500
        raise FetchError(
            f"http_{error.code}",
            f"HTTP {error.code}",
            http_status=error.code,
            retryable=retryable,
        ) from error
    except ValueError as error:
        raise FetchError("blocked_url", str(error)[:200], retryable=False) from error
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
        raise FetchError("network_error", str(error)[:200]) from error


def fetch_description_with_obscura(
    url: str,
    *,
    binary: str,
    timeout: float,
    min_chars: int = DEFAULT_MIN_DESCRIPTION_CHARS,
) -> tuple[str, str, str]:
    """Render one page in an isolated Obscura process and return description text."""
    executable = str(binary or "").strip()
    if not executable:
        return "", "", "obscura desabilitado"
    try:
        safe_url = validate_public_url(
            url,
            resolve_dns=True,
            allow_unresolved_dns=(subprocess.run is not _ORIG_SUBPROCESS_RUN),
        )
    except ValueError as error:
        return "", "", f"URL bloqueada por política SSRF: {error}"
    render_wait = 3 if ORACLE_HCM_URL_MARKER in safe_url.casefold() else 1
    command = [
        executable,
        "fetch",
        "--timeout",
        str(max(5, int(timeout))),
        "--wait-until",
        "load",
        "--wait",
        str(render_wait),
        "--eval",
        OBSCURA_DESCRIPTION_EXPRESSION,
        "--quiet",
        "--",
        safe_url,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(10.0, float(timeout) + 15.0),
            check=False,
        )
    except FileNotFoundError:
        return "", "", f"binário Obscura não encontrado: {executable}"
    except subprocess.TimeoutExpired:
        return "", "", "Obscura excedeu o tempo limite"
    except OSError as error:
        return "", "", f"falha ao executar Obscura: {str(error)[:180]}"

    if result.returncode != 0:
        detail = clean_text(result.stderr or result.stdout, limit=240)
        return "", "", f"Obscura encerrou com código {result.returncode}: {detail}"
    try:
        payload = json.loads(result.stdout.strip() or "{}")
    except (TypeError, ValueError):
        return "", "", "Obscura retornou resposta inválida"
    description = clean_text(payload.get("description"), limit=60000)
    if len(description) < max(1, int(min_chars)):
        return "", "", "Obscura não encontrou descrição suficiente"
    kind = clean_text(payload.get("kind"), limit=40) or "rendered"
    return description, f"obscura_{kind}", ""


class RobotsCache:
    def __init__(self, user_agent: str, *, timeout: float = 10.0) -> None:
        self.user_agent = user_agent
        self.timeout = max(0.1, float(timeout))
        self._cache: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        try:
            safe_url = validate_public_url(
                url,
                resolve_dns=True,
                allow_unresolved_dns=(urllib.request.urlopen is not _ORIG_URLOPEN),
            )
        except ValueError:
            return False
        parsed = urllib.parse.urlsplit(safe_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._cache:
            robots_url = f"{origin}/robots.txt"
            parser = urllib.robotparser.RobotFileParser()
            parser.set_url(robots_url)
            request = urllib.request.Request(
                robots_url, headers={"User-Agent": self.user_agent}
            )
            try:
                with _safe_urlopen(request, timeout=self.timeout) as response:
                    body = response.read(MAX_ROBOTS_BYTES)
                parser.parse(body.decode("utf-8", errors="replace").splitlines())
            except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
                # Preserve the previous fail-open behavior for unavailable robots.txt,
                # but bound the wait so one portal cannot stall the whole backfill.
                parser.parse(["User-agent: *", "Disallow:"])
            self._cache[origin] = parser
        try:
            return self._cache[origin].can_fetch(self.user_agent, safe_url)
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
            return True


def _catalog_value(dictionaries: dict, name: str, code: object) -> str:
    values = dictionaries.get(name) or []
    try:
        return str(values[int(code)] or "")
    except (TypeError, ValueError, IndexError):
        return ""


def _column_value(columns: dict, name: str, index: int) -> object:
    values = columns.get(name) or []
    return values[index] if index < len(values) else ""


def decode_catalog(payload: dict) -> list[dict]:
    """Decode the compact public snapshot into crawler manifest rows."""
    dictionaries = payload.get("dict") or {}
    columns = payload.get("jobs") or {}
    count = int(payload.get("count") or 0)
    rows = []
    for index in range(count):
        source = _catalog_value(
            dictionaries, "source", _column_value(columns, "src", index)
        )
        title = str(_column_value(columns, "title", index) or "").strip()
        url = str(_column_value(columns, "url", index) or "").strip()
        if not source or not title or not url:
            continue
        native_id = url
        normalized_url = (
            url.replace("http://", "https://", 1) if url.startswith("http://") else url
        )
        rows.append(
            {
                "source": source,
                "native_id": native_id,
                "title": title,
                "company": _catalog_value(
                    dictionaries, "company", _column_value(columns, "cmp", index)
                ),
                "url": normalized_url,
            }
        )
    return rows


def load_catalog(path: str, url: str, *, timeout: float, user_agent: str) -> list[dict]:
    if path:
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    else:
        body, _, _ = fetch_page(
            url,
            timeout=timeout,
            user_agent=user_agent,
            max_bytes=32 * 1024 * 1024,
        )
        payload = json.loads(body.decode("utf-8"))
    rows = decode_catalog(payload)
    if not rows:
        raise SystemExit("o catálogo público não contém vagas utilizáveis")
    return rows


def _interleave_by_host(pending: list) -> list:
    """Round-robin pending jobs by host while preserving the 3 priority tiers."""
    tiers: tuple[list, list, list] = ([], [], [])
    for job in pending:
        description = str(job["description"] or "")
        source = str(job["source"] or "")
        if not description and source == "inhire":
            tiers[0].append(job)
        elif not description:
            tiers[1].append(job)
        else:
            tiers[2].append(job)

    interleaved: list = []
    for tier in tiers:
        if len(tier) <= 2:
            interleaved.extend(tier)
            continue
        buckets: dict[str, deque] = {}
        for job in tier:
            host = (urllib.parse.urlsplit(str(job["url"] or "")).hostname or "").casefold()
            buckets.setdefault(host, deque()).append(job)
        active = deque(buckets.values())
        while active:
            queue = active.popleft()
            interleaved.append(queue.popleft())
            if queue:
                active.append(queue)
    return interleaved


def quality_metrics_for_jobs(connection, job_uids: list[str]) -> dict[str, dict]:
    """Classify only rows processed by the current crawler execution."""
    unique_uids = list(dict.fromkeys(str(uid) for uid in job_uids if uid))
    if not unique_uids:
        return {"quality": {}, "by_source": {}}
    quality = Counter()
    by_source: dict[str, Counter] = {}
    chunk_size = 500
    for offset in range(0, len(unique_uids), chunk_size):
        chunk = unique_uids[offset : offset + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        cursor = connection.execute(
            f"""
            SELECT job_uid, source, description, status, http_status, error, checked_at
            FROM job_descriptions
            WHERE job_uid IN ({placeholders})
            """,
            chunk,
        )
        for row in cursor:
            assessment = assess_row(row)
            quality[assessment.level] += 1
            source = str(row["source"] or "unknown")
            by_source.setdefault(source, Counter())[assessment.level] += 1
    return {
        "quality": dict(sorted(quality.items())),
        "by_source": {
            source: dict(sorted(counts.items()))
            for source, counts in sorted(by_source.items())
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default=os.environ.get(
            "PRIVATE_DESCRIPTIONS_DB",
            str(Path.home() / "todas-as-vagas-private" / "descriptions.sqlite3"),
        ),
        help="arquivo SQLite privado; fora do checkout por padrão",
    )
    parser.add_argument("--catalog", default="", help="snapshot local opcional")
    parser.add_argument(
        "--catalog-url",
        default=os.environ.get("DESCRIPTION_CATALOG_URL", DEFAULT_CATALOG_URL),
    )
    parser.add_argument("--source", default="", help="limitar a um portal")
    parser.add_argument("--limit", type=int, default=0, help="máximo de páginas nesta execução")
    parser.add_argument(
        "--max-seconds",
        type=int,
        default=int(os.environ.get("DESCRIPTION_MAX_SECONDS", "21600")),
        help="tempo máximo da execução; 0 significa sem limite",
    )
    parser.add_argument(
        "--min-interval",
        type=float,
        default=float(os.environ.get("DESCRIPTION_MIN_INTERVAL", "1.0")),
        help="intervalo mínimo entre páginas, em segundos",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("DESCRIPTION_PAGE_TIMEOUT", "25")),
    )
    parser.add_argument(
        "--refresh-after-days",
        type=int,
        default=int(os.environ.get("DESCRIPTION_REFRESH_DAYS", "30")),
    )
    parser.add_argument(
        "--min-description-chars",
        type=int,
        default=int(os.environ.get("DESCRIPTION_MIN_CHARS", str(DEFAULT_MIN_DESCRIPTION_CHARS))),
    )
    parser.add_argument(
        "--obscura-bin",
        default=os.environ.get("DESCRIPTION_OBSCURA_BIN", DEFAULT_OBSCURA_BIN),
        help="binário do Obscura usado somente como fallback para páginas problemáticas",
    )
    parser.add_argument(
        "--obscura-timeout",
        type=float,
        default=float(os.environ.get("DESCRIPTION_OBSCURA_TIMEOUT", "45")),
    )
    parser.add_argument(
        "--obscura-host-failure-limit",
        type=int,
        default=int(
            os.environ.get(
                "DESCRIPTION_OBSCURA_HOST_FAILURE_LIMIT",
                str(DEFAULT_OBSCURA_HOST_FAILURE_LIMIT),
            )
        ),
        help="falhas seguidas do Obscura por host antes de pular o fallback nesta execução (0 desliga)",
    )
    parser.add_argument(
        "--disable-obscura-fallback",
        action="store_true",
        help="não renderizar páginas problemáticas com o Obscura",
    )
    parser.add_argument("--force", action="store_true", help="reconsultar também descrições já coletadas")
    parser.add_argument("--ignore-robots", action="store_true", help="não recomendado; ignora robots.txt")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.min_interval < 0:
        raise SystemExit("--min-interval não pode ser negativo")
    jobs = load_catalog(
        args.catalog,
        args.catalog_url,
        timeout=args.timeout,
        user_agent=args.user_agent,
    )
    connection = description_store.connect(args.db)
    try:
        seen_at, manifest_count = description_store.sync_manifest(connection, jobs=jobs)
        try:
            min_manifest_ratio = float(
                os.environ.get("DESCRIPTION_MIN_MANIFEST_RATIO", "0.5")
            )
        except ValueError:
            min_manifest_ratio = 0.5
        removed = description_store.prune_missing(
            connection,
            jobs,
            min_manifest_ratio=min_manifest_ratio,
        )
        pending = _interleave_by_host(
            description_store.pending_jobs(
                connection,
                seen_at=seen_at,
                refresh_after_days=max(0, args.refresh_after_days),
                force=args.force,
                source=args.source.strip(),
            )
        )
        robots = RobotsCache(args.user_agent, timeout=args.timeout)
        started = time.monotonic()
        last_request = 0.0
        processed = 0
        fetched = 0
        failed = 0
        denied = 0
        obscura_fetched = 0
        obscura_failed = 0
        inhire_fetched = 0
        inhire_gone = 0
        inhire_failed = 0
        failures_by_status: Counter[str] = Counter()
        processed_job_uids: list[str] = []

        obscura_host_failures: Counter = Counter()
        obscura_skipped_by_breaker = 0
        inhire_tenant_cache: dict[str, str] = {}

        def obscura_fallback(job: dict) -> tuple[str, str]:
            nonlocal obscura_failed, obscura_skipped_by_breaker
            if args.disable_obscura_fallback:
                return "", ""
            host = (urllib.parse.urlsplit(job["url"]).hostname or "").lower()
            limit = max(0, args.obscura_host_failure_limit)
            if limit and obscura_host_failures[host] >= limit:
                obscura_skipped_by_breaker += 1
                return "", ""
            description, kind, error = fetch_description_with_obscura(
                job["url"],
                binary=args.obscura_bin,
                timeout=max(5.0, args.obscura_timeout),
                min_chars=max(1, args.min_description_chars),
            )
            if error:
                obscura_failed += 1
                obscura_host_failures[host] += 1
            elif description:
                obscura_host_failures[host] = 0
            return description, kind

        def inhire_fallback(
            job: dict,
        ) -> inhire_descriptions.InhireDescriptionResult | None:
            if not inhire_descriptions.is_inhire_url(job["url"]):
                return None
            return inhire_descriptions.fetch_description(
                job["url"],
                timeout=args.timeout,
                user_agent=args.user_agent,
                min_chars=max(1, args.min_description_chars),
                tenant_cache=inhire_tenant_cache,
            )

        def store_inhire_result(
            job: dict,
            result: inhire_descriptions.InhireDescriptionResult | None,
        ) -> bool:
            """Persist a decisive InHire API result and report whether it was handled."""
            nonlocal failed, inhire_failed, inhire_fetched, inhire_gone
            if result is None:
                return False
            if result.status == "fetched":
                description_store.record_success(
                    connection,
                    job,
                    result.description,
                    content_kind=result.content_kind,
                    http_status=result.http_status or 200,
                    refresh_after_days=max(1, args.refresh_after_days),
                )
                inhire_fetched += 1
                return True
            if result.status == "gone":
                description_store.record_failure(
                    connection,
                    job,
                    status="gone",
                    error=result.error or "anúncio InHire não encontrado",
                    http_status=result.http_status,
                    retry_after_seconds=30 * 86400,
                    permanent=True,
                )
                inhire_gone += 1
                failed += 1
                failures_by_status["gone"] += 1
                return True
            if result.status == "no_description":
                description_store.record_failure(
                    connection,
                    job,
                    status="no_description",
                    error=result.error,
                    http_status=result.http_status,
                    retry_after_seconds=7 * 86400,
                )
                failed += 1
                failures_by_status["no_description"] += 1
                return True
            inhire_failed += 1
            return False

        for job in pending:
            if args.limit and processed >= args.limit:
                break
            if args.max_seconds and time.monotonic() - started >= args.max_seconds:
                break
            wait = args.min_interval - (time.monotonic() - last_request)
            if last_request and wait > 0:
                time.sleep(wait)
            if not args.ignore_robots and not robots.allowed(job["url"]):
                description_store.record_failure(
                    connection,
                    job,
                    status="robots_denied",
                    error="robots.txt não autoriza a coleta",
                    retry_after_seconds=ROBOTS_RETRY_BASE_SECONDS,
                )
                denied += 1
                failures_by_status["robots_denied"] += 1
                processed_job_uids.append(job["job_uid"])
                processed += 1
                continue
            # InHire pages are client-rendered shells. The public API is the
            # authoritative, cheaper path for supported URLs, so consult it
            # before downloading the HTML page. Non-decisive API failures still
            # fall through to the existing page/Obscura strategy.
            inhire_result = inhire_fallback(job)
            if inhire_result is not None:
                last_request = time.monotonic()
                if store_inhire_result(job, inhire_result):
                    fetched += int(
                        bool(inhire_result.status == "fetched")
                    )
                    processed_job_uids.append(job["job_uid"])
                    processed += 1
                    continue
            try:
                body, content_type, http_status = fetch_page(
                    job["url"], timeout=args.timeout, user_agent=args.user_agent
                )
                last_request = time.monotonic()
                description, kind = extract_description(
                    body, content_type, min_chars=max(1, args.min_description_chars)
                )
                if not description:
                    description, kind = obscura_fallback(job)
                    if description:
                        description_store.record_success(
                            connection,
                            job,
                            description,
                            content_kind=kind,
                            http_status=http_status,
                            refresh_after_days=max(1, args.refresh_after_days),
                        )
                        fetched += 1
                        obscura_fetched += 1
                    else:
                        description_store.record_failure(
                            connection,
                            job,
                            status="no_description",
                            error=(
                                inhire_result.error
                                if inhire_result and inhire_result.error
                                else "página sem descrição extraível após renderização"
                            ),
                            http_status=(
                                inhire_result.http_status
                                if inhire_result
                                else http_status
                            ),
                            retry_after_seconds=7 * 86400,
                        )
                        failed += 1
                        failures_by_status["no_description"] += 1
                else:
                    description_store.record_success(
                        connection,
                        job,
                        description,
                        content_kind=kind,
                        http_status=http_status,
                        refresh_after_days=max(1, args.refresh_after_days),
                    )
                    fetched += 1
            except FetchError as error:
                last_request = time.monotonic()
                description = ""
                kind = ""
                if error.status in OBSCURA_FALLBACK_STATUSES:
                    description, kind = obscura_fallback(job)
                if description:
                    description_store.record_success(
                        connection,
                        job,
                        description,
                        content_kind=kind,
                        http_status=error.http_status or 200,
                        refresh_after_days=max(1, args.refresh_after_days),
                    )
                    fetched += 1
                    obscura_fetched += 1
                elif error.http_status in GONE_HTTP_STATUSES:
                    description_store.record_failure(
                        connection,
                        job,
                        status="gone",
                        error=str(error),
                        http_status=error.http_status,
                        retry_after_seconds=GONE_RETRY_SECONDS,
                        permanent=True,
                    )
                    failed += 1
                    failures_by_status["gone"] += 1
                else:
                    description_store.record_failure(
                        connection,
                        job,
                        status=error.status,
                        error=str(error),
                        http_status=error.http_status,
                        retry_after_seconds=3600 if error.retryable else 7 * 86400,
                        permanent=not error.retryable,
                    )
                    failed += 1
                    failures_by_status[error.status] += 1
            except (ValueError, TypeError, UnicodeError) as error:
                description_store.record_failure(
                    connection,
                    job,
                    status="parse_error",
                    error=str(error)[:300],
                    retry_after_seconds=7 * 86400,
                )
                failed += 1
                failures_by_status["parse_error"] += 1
            processed_job_uids.append(job["job_uid"])
            processed += 1

        summary = description_store.stats(
            connection,
            seen_at=seen_at,
            refresh_after_days=max(0, args.refresh_after_days),
        )
        quality_metrics = quality_metrics_for_jobs(connection, processed_job_uids)
    finally:
        connection.close()
    elapsed = time.monotonic() - started
    http_failures = sum(
        amount
        for status, amount in failures_by_status.items()
        if status.startswith("http_")
    )
    other_failures = sum(
        amount
        for status, amount in failures_by_status.items()
        if not status.startswith("http_")
        and status not in {"no_description", "robots_denied", "gone"}
    )
    metrics = {
        "manifest_jobs": manifest_count,
        "removed_from_index": removed,
        "candidates_due": len(pending),
        "candidates_due_by_status": dict(
            sorted(Counter(job["status"] for job in pending).items())
        ),
        "processed": processed,
        "quality_this_run": quality_metrics["quality"],
        "quality_by_source_this_run": quality_metrics["by_source"],
        "quality_scope": "processed_rows_only",
        "failed_attempts": failed + denied,
        "descriptions_fetched_this_run": fetched,
        "descriptions_fetched_with_obscura": obscura_fetched,
        "obscura_failed_attempts": obscura_failed,
        "obscura_skipped_by_host_breaker": obscura_skipped_by_breaker,
        "descriptions_fetched_with_inhire_api": inhire_fetched,
        "inhire_gone": inhire_gone,
        "inhire_api_failed_attempts": inhire_failed,
        "descriptions_stored_total": summary["with_description"],
        "http_failures": http_failures,
        "no_description_failures": failures_by_status["no_description"],
        "robots_denied": denied,
        "other_failures": other_failures,
        "failures_by_status": dict(sorted(failures_by_status.items())),
        "backlog_due_by_status": summary["backlog_due_by_status"],
        "stored_description_bytes": summary["bytes"],
        "elapsed_seconds": round(elapsed, 1),
    }
    print("DESCRIPTION_CRAWLER_METRICS " + json.dumps(metrics, sort_keys=True))


if __name__ == "__main__":
    main()
