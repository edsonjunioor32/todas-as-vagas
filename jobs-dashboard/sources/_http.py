# -*- coding: utf-8 -*-
"""Shared HTTP helper — stdlib only, with a bounded retry/backoff.

Retry transient failures (timeout, 5xx, 429, JSON-decode) with exponential
backoff and jitter, then raise.  A ``Retry-After`` sent with 429/503 is
honoured up to a cap, so a throttled edge gets the pause it asked for without
stalling a whole catalogue run.  Kept dependency-free (urllib) so the daily
pipeline has zero third-party surface.

The short fixed pauses between pages inside individual sources are deliberate
politeness throttling, not retry logic, and are intentionally left in place.

``get_json`` also supports an optional small, private on-disk cache.  When a
cache file contains an ``ETag``, the next request is conditional and a 304
response reuses the previous JSON payload.  This is useful for the large
Sólides catalogue: unchanged pages are still checked, but their bodies do not
need to be downloaded or decoded again.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
import http.client
import io
import json
import math
import os
from pathlib import Path
import random
import ssl
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
import urllib.response
import zlib

from ._errors import exhausted

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; jobs-market-explorer/1.0)",
    "Accept": "application/json",
    "Accept-Encoding": "gzip, deflate",
}

DEFAULT_MAX_RESPONSE_BYTES = 32 * 1024 * 1024

# Upper bound for the exponential part of a retry pause.
MAX_BACKOFF_SECONDS = 30.0
# Upper bound for a server-requested pause.  One source worker waits at most
# this long per retry, so a throttled edge cannot hold a catalogue slot for
# minutes; if the server needs longer, the source fails as it did before.
MAX_RETRY_AFTER_SECONDS = 30.0
_RETRY_AFTER_CODES = frozenset({429, 503})

_CACHE_STATS_LOCK = threading.Lock()
_MISSING = object()
_ORIG_URLOPEN = urllib.request.urlopen
_THREAD_LOCAL = threading.local()


def _build_urllib_response(url, status, reason, resp_headers, data):
    """Build a urllib-compatible response object backed by an in-memory buffer."""
    resp = urllib.response.addinfourl(
        io.BytesIO(data),
        resp_headers,
        url,
        code=status,
    )
    resp.msg = reason
    resp.reason = reason
    resp.hdrs = resp_headers
    return resp


class _KeepAliveConnectionMixin:
    """Reuse one HTTP/HTTPS connection per (scheme, host, port) per worker thread."""

    _scheme_name = "http"

    def _pool(self):
        pool = getattr(_THREAD_LOCAL, "http_pool", None)
        if pool is None:
            pool = {}
            _THREAD_LOCAL.http_pool = pool
        return pool

    def _make_connection(self, host, timeout):
        if self._scheme_name == "https":
            return http.client.HTTPSConnection(
                host,
                timeout=timeout,
                context=ssl.create_default_context(),
            )
        return http.client.HTTPConnection(host, timeout=timeout)

    def _open_keepalive(self, req):
        host = req.host
        if not host:
            raise urllib.error.URLError("no host given")
        timeout = req.timeout
        cap = max(1, int(getattr(req, "_max_bytes", DEFAULT_MAX_RESPONSE_BYTES)))
        key = (self._scheme_name, host.casefold())
        pool = self._pool()
        headers = {k.title(): v for k, v in req.header_items()}
        headers.setdefault("Connection", "keep-alive")
        headers.setdefault("Host", host)
        selector = req.selector
        method = req.get_method()
        body = req.data
        chunked = req.has_header("Transfer-encoding")

        for attempt in range(2):
            conn = pool.get(key)
            reused = conn is not None
            if conn is None:
                conn = self._make_connection(host, timeout)
            else:
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
            try:
                conn.request(
                    method,
                    selector,
                    body=body,
                    headers=headers,
                    encode_chunked=chunked,
                )
                raw = conn.getresponse()
                data = raw.read(cap + 1)
                if len(data) > cap:
                    conn.close()
                    pool.pop(key, None)
                    raise RuntimeError(
                        f"HTTP response exceeded safety cap of {cap} bytes"
                    )
                resp_headers = raw.msg
                status = raw.status
                reason = raw.reason
                should_close = (
                    raw.will_close
                    or str(resp_headers.get("Connection") or "").casefold() == "close"
                )
                if should_close:
                    conn.close()
                    pool.pop(key, None)
                else:
                    if len(pool) >= 16 and key not in pool:
                        oldest_key = next(iter(pool))
                        try:
                            pool.pop(oldest_key).close()
                        except OSError:
                            pass
                    pool[key] = conn
                return _build_urllib_response(
                    req.get_full_url(), status, reason, resp_headers, data
                )
            except (http.client.HTTPException, OSError) as err:
                try:
                    conn.close()
                except OSError:
                    pass
                pool.pop(key, None)
                if reused and attempt == 0:
                    continue
                if isinstance(err, OSError) and not isinstance(
                    err, (urllib.error.URLError, TimeoutError)
                ):
                    raise urllib.error.URLError(err) from err
                raise


class _KeepAliveHTTPHandler(_KeepAliveConnectionMixin, urllib.request.HTTPHandler):
    _scheme_name = "http"

    def http_open(self, req):
        if getattr(req, "_tunnel_host", None):
            return super().http_open(req)
        return self._open_keepalive(req)


class _KeepAliveHTTPSHandler(_KeepAliveConnectionMixin, urllib.request.HTTPSHandler):
    _scheme_name = "https"

    def https_open(self, req):
        if getattr(req, "_tunnel_host", None):
            return super().https_open(req)
        return self._open_keepalive(req)


def _get_opener():
    opener = getattr(_THREAD_LOCAL, "opener", None)
    if opener is None:
        opener = urllib.request.build_opener(
            _KeepAliveHTTPHandler(),
            _KeepAliveHTTPSHandler(),
        )
        _THREAD_LOCAL.opener = opener
    return opener


def _open_request(req, timeout):
    if urllib.request.urlopen is _ORIG_URLOPEN:
        return _get_opener().open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _header_value(headers, name):
    if not headers:
        return ""
    if hasattr(headers, "get"):
        direct = headers.get(name)
        if direct:
            return str(direct)
        target = name.casefold()
        for key, value in getattr(headers, "items", lambda: ())():
            if str(key).casefold() == target:
                return str(value or "")
    return ""


def _read_response_bytes(resp, max_bytes=DEFAULT_MAX_RESPONSE_BYTES):
    """Read bounded bytes from a response and decompress gzip/deflate if present."""
    cap = max(1, int(max_bytes)) if max_bytes else DEFAULT_MAX_RESPONSE_BYTES
    try:
        raw = resp.read(cap + 1)
    except TypeError:
        raw = resp.read()
    if len(raw) > cap:
        raise RuntimeError(f"HTTP response exceeded safety cap of {cap} bytes")
    encoding = _header_value(getattr(resp, "headers", None), "Content-Encoding").strip().casefold()
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    if len(raw) > cap:
        raise RuntimeError(f"decoded HTTP response exceeded safety cap of {cap} bytes")
    return raw


def retry_after_seconds(error, now=None):
    """Return the pause a 429/503 ``Retry-After`` header asks for, or ``None``.

    Accepts both forms allowed by RFC 9110: delay in seconds or an HTTP date.
    Anything unparseable is ignored so a malformed header never breaks a source.
    """
    if not isinstance(error, urllib.error.HTTPError):
        return None
    if error.code not in _RETRY_AFTER_CODES:
        return None
    headers = getattr(error, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    value = str(value or "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - (now or datetime.now(timezone.utc))).total_seconds()
    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


def retry_delay(attempt, backoff=2.0, error=None, rand=None):
    """Seconds to wait after failed ``attempt`` (1-based) before retrying.

    Exponential backoff (``backoff``, ``2*backoff``, ``4*backoff``...) capped
    at ``MAX_BACKOFF_SECONDS``, with equal jitter: the pause falls uniformly
    between half and the whole step, so parallel workers that failed together
    do not retry in lockstep.  A longer 429/503 ``Retry-After`` wins, capped at
    ``MAX_RETRY_AFTER_SECONDS``.
    """
    step = min(MAX_BACKOFF_SECONDS, max(0.0, float(backoff)) * (2 ** (attempt - 1)))
    jitter = (rand or random.random)()
    delay = step / 2 + jitter * step / 2
    requested = retry_after_seconds(error)
    if requested is not None:
        delay = max(delay, min(requested, MAX_RETRY_AFTER_SECONDS))
    return delay


def _cache_stat(stats, key):
    """Increment an optional caller-owned cache metric safely across workers."""
    if stats is None:
        return
    with _CACHE_STATS_LOCK:
        stats[key] = int(stats.get(key, 0)) + 1


def _read_json_cache(cache_file):
    """Return ``(etag, payload)`` for a cache file, or ``(None, _MISSING)``."""
    if not cache_file:
        return None, _MISSING
    try:
        raw = json.loads(Path(cache_file).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None, _MISSING
    if isinstance(raw, dict) and "payload" in raw and "etag" in raw:
        return raw.get("etag"), raw.get("payload")
    # Be tolerant of a cache produced by an earlier implementation that only
    # stored the response body.  It cannot be validated conditionally, but it
    # is still useful if the server answers 304 without an ETag in the file.
    return None, raw


def _write_json_cache(cache_file, etag, payload):
    """Atomically persist an API payload and its validator, when configured."""
    if not cache_file:
        return
    path = Path(cache_file)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(
            f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        temporary.write_text(
            json.dumps({"etag": etag, "payload": payload}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError:
        # A cache is an optimization only.  A read-only runner or a transient
        # filesystem error must not make an otherwise healthy source fail.
        try:
            temporary.unlink(missing_ok=True)
        except (UnboundLocalError, OSError):
            pass


def get_text(url, headers=None, timeout=25, retries=3, backoff=2.0,
             max_bytes=DEFAULT_MAX_RESPONSE_BYTES):
    """GET a URL as UTF-8 text, retrying transient failures."""
    h = dict(DEFAULT_HEADERS)
    h["Accept"] = "text/html,application/xhtml+xml"
    if headers:
        h.update(headers)
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with _open_request(req, timeout=timeout) as resp:
                return _read_response_bytes(resp, max_bytes=max_bytes).decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            last_err = error
            if error.code < 500 and error.code != 429:
                raise
        except RuntimeError:
            raise
        except Exception as error:  # noqa: BLE001 - timeout, URLError: retried, then typed
            last_err = error
        if attempt < retries:
            time.sleep(retry_delay(attempt, backoff, last_err))
    raise exhausted(f"get_text failed after {retries} attempts: {last_err}", last_err) from last_err


def get_json(url, headers=None, timeout=25, retries=3, backoff=2.0,
             retry_http_codes=None, cache_file=None, cache_stats=None,
             max_bytes=DEFAULT_MAX_RESPONSE_BYTES):
    """GET JSON with bounded retries.

    ``406`` is normally a permanent negotiation error, but some public ATS
    edges return it transiently when many boards are requested from one
    runner.  Callers such as Greenhouse can opt into retrying that code without
    changing the behavior of every other source.
    """
    h = dict(DEFAULT_HEADERS)
    if headers:
        h.update(headers)
    cached_etag, cached_payload = _read_json_cache(cache_file)
    if cached_payload is not _MISSING:
        _cache_stat(cache_stats, "conditional_requests")
    if cached_etag:
        h["If-None-Match"] = str(cached_etag)
    retry_http_codes = set(retry_http_codes or ()) | {429}
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with _open_request(req, timeout=timeout) as resp:
                status = getattr(resp, "status", None)
                if status is None:
                    try:
                        status = resp.getcode()
                    except AttributeError:
                        status = None
                if status == 304 and cached_payload is not _MISSING:
                    _cache_stat(cache_stats, "not_modified")
                    return cached_payload
                raw = _read_response_bytes(resp, max_bytes=max_bytes)
                payload = json.loads(raw.decode("utf-8", "replace"))
                if cache_file:
                    response_headers = getattr(resp, "headers", {}) or {}
                    etag = _header_value(response_headers, "ETag") or None
                    _write_json_cache(cache_file, etag, payload)
                    _cache_stat(cache_stats, "downloaded")
                return payload
        except urllib.error.HTTPError as e:
            if e.code == 304 and cached_payload is not _MISSING:
                _cache_stat(cache_stats, "not_modified")
                return cached_payload
            last_err = e
            # Most 4xx responses are permanent; selected codes can be
            # retried by a source that knows the endpoint is intermittently
            # blocked by an edge or content-negotiation layer.
            if e.code < 500 and e.code not in retry_http_codes:
                raise
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001 - timeout, URLError, JSON: retried, then typed
            last_err = e
        if attempt < retries:
            time.sleep(retry_delay(attempt, backoff, last_err))
    raise exhausted(f"get_json failed after {retries} attempts: {last_err}", last_err) from last_err


def post_form_json(url, data, headers=None, timeout=25, retries=3, backoff=2.0,
                   max_bytes=DEFAULT_MAX_RESPONSE_BYTES):
    """POST URL-encoded form data and parse JSON, retrying transient failures."""
    h = dict(DEFAULT_HEADERS)
    h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    if headers:
        h.update(headers)
    body = urllib.parse.urlencode(data).encode("utf-8")
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=h, method="POST")
            with _open_request(req, timeout=timeout) as resp:
                return json.loads(_read_response_bytes(resp, max_bytes=max_bytes).decode("utf-8", "replace"))
        except urllib.error.HTTPError as error:
            last_err = error
            if error.code < 500 and error.code != 429:
                raise
        except RuntimeError:
            raise
        except Exception as error:  # noqa: BLE001 - retried, then typed
            last_err = error
        if attempt < retries:
            time.sleep(retry_delay(attempt, backoff, last_err))
    raise exhausted(f"post_form_json failed after {retries} attempts: {last_err}", last_err) from last_err


def post_json(url, data, headers=None, timeout=25, retries=3, backoff=2.0,
              retry_http_codes=None, max_bytes=DEFAULT_MAX_RESPONSE_BYTES):
    """POST a JSON document and parse the JSON response.

    A few career platforms expose their public vacancy catalogue only through
    a JSON POST endpoint.  Keep the same bounded retry behavior as the other
    HTTP helpers so a temporary edge timeout does not turn into a silent empty
    source.
    """
    h = dict(DEFAULT_HEADERS)
    h["Accept"] = "application/json"
    h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    retry_http_codes = set(retry_http_codes or ()) | {429}
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=h, method="POST")
            with _open_request(req, timeout=timeout) as resp:
                return json.loads(_read_response_bytes(resp, max_bytes=max_bytes).decode("utf-8", "replace"))
        except urllib.error.HTTPError as error:
            last_err = error
            if error.code < 500 and error.code not in retry_http_codes:
                raise
        except RuntimeError:
            raise
        except Exception as error:  # noqa: BLE001 - retried, then typed
            last_err = error
        if attempt < retries:
            time.sleep(retry_delay(attempt, backoff, last_err))
    raise exhausted(f"post_json failed after {retries} attempts: {last_err}", last_err) from last_err
