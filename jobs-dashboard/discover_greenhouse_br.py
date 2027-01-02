# -*- coding: utf-8 -*-
"""Discover Greenhouse boards that currently advertise jobs in Brazil.

Greenhouse has no public endpoint that enumerates every board token. This
script therefore validates an external discovery catalog against the official
public Job Board API and writes only the much smaller Brazil-relevant catalog
used by the normal collection workflow.

The external catalog has ~8.3k candidates and validation runs from a single
runner IP, so transient failures (rate limit, 406, timeout, 5xx) are expected
in the middle of the list.  They must never shrink the seed silently:

* every candidate outcome is classified (found / no Brazil job / 404 /
  failed) and failures are counted by class;
* a board already in the previous seed that only failed on the network is
  kept (union with the previous seed) -- it only leaves the seed on a
  confirmed 404 or a 200 without Brazil jobs;
* if non-404 failures exceed a small share of the candidates the run is
  incomplete: the validated ``found`` boards are still merged monotonically
  (``previous | found``; confirmed removals are deferred to the next
  complete run, so the seed never shrinks on an incomplete run), the payload
  is marked ``discovery_complete: false`` and the script still exits
  non-zero after writing, so the truncation stays visible;
* the hard guard only refuses to overwrite on an empty result, or on a
  complete run whose merged seed would shrink by more than 10% versus the
  previous one;
* boards that failed in the first pass get one slower second pass after a
  pause (paced, few workers, 403 retried with a long backoff), because the
  observed blocking is a per-IP volume/pace effect of the runner, not a
  per-board or user-agent effect;
* a versioned allowlist of live-validated Brazil boards that the frozen
  external catalog misses is unioned into the candidates, like the
  previous seed;
* candidates are validated in shuffled order so a truncation never biases
  the same alphabetical slice run after run.
"""
import argparse
import json
import random
import sys
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from sources._common import is_brazil_location
from sources._errors import classify_error
from sources._http import get_json as http_get_json


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "data" / "greenhouse_br_companies.json"
ALLOWLIST = HERE / "data" / "greenhouse_br_allowlist.json"
DEFAULT_CATALOG = (
    "https://raw.githubusercontent.com/Feashliaa/job-board-aggregator/"
    "main/data/greenhouse_companies.json"
)
CATALOG_COMMITS_API = (
    "https://api.github.com/repos/Feashliaa/job-board-aggregator/commits"
    "?path=data/greenhouse_companies.json&per_page=1"
)
API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=false"
EXCLUDED = {"stone", "ifoodcarreiras"}  # already collected as named sources

# Same headers the normal Greenhouse collector sends (ats_boards.py).
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
    "Cache-Control": "no-cache",
    "Referer": "https://boards.greenhouse.io/",
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

# Anti-truncation thresholds.  A failure share above MAX_FAILURE_SHARE marks
# the run incomplete (partial monotonic merge, exit 1 after writing); only an
# empty result or a >MAX_SEED_SHRINK shrink on a *complete* run refuses the
# write outright.
MAX_FAILURE_SHARE = 0.02  # non-404 failures above 2% of candidates: incomplete
MAX_SEED_SHRINK = 0.10  # complete-run seed shrinking >10% vs. previous aborts
CATALOG_STALE_DAYS = 30
# Second pass over first-pass failures: one pause, then a paced retry with
# few workers.  Bounded so a fully blocked run adds minutes, not an hour:
# ~900 failures at 3 req/s is ~5 minutes plus the pause.
RETRY_PAUSE_SECONDS = 120
RETRY_MAX_RPS = 3.0
RETRY_WORKERS = 2
BLOCKED_RETRY_BACKOFF = 15.0  # long jittered pause before the single 403 retry


def get_json(url, timeout=20):
    request = Request(url, headers={"User-Agent": "Todas-as-Vagas/1.0"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def is_brazilian(job):
    location = str((job.get("location") or {}).get("name") or "")
    # Bare two-letter codes collide with US states (MA, PR, RI, etc.).
    # Discovery must use the same strict location rule as normal collection.
    return is_brazil_location(location)


def _http_code(error):
    """HTTP status behind an error chain, or None for network failures."""
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, urllib.error.HTTPError):
            return current.code
        current = current.__cause__ or current.__context__
    return None


class RateLimiter:
    """Global pacing: at most ``max_rps`` request starts per second.

    ``max_rps <= 0`` disables pacing.  Clock/sleep are injectable for tests.
    """

    def __init__(self, max_rps, clock=time.monotonic, sleep=time.sleep):
        self.interval = 1.0 / max_rps if max_rps and max_rps > 0 else 0.0
        self.clock = clock
        self.sleep = sleep
        self._lock = threading.Lock()
        self._next_start = 0.0

    def wait(self):
        if not self.interval:
            return
        with self._lock:
            now = self.clock()
            start = max(now, self._next_start)
            self._next_start = start + self.interval
            delay = start - now
        if delay > 0:
            self.sleep(delay)


def validate_board(board, timeout, limiter=None, retry_blocked=False):
    """Classify one candidate board.

    Returns a dict with ``status`` in {found, no_brazil, not_found, failed}.
    Only ``not_found`` (confirmed 404/410) and ``no_brazil`` (200 without
    Brazil jobs) are evidence a board may leave the seed; ``failed`` is
    network/rate-limit uncertainty and is counted by error class and HTTP
    code.  ``retry_blocked`` (second pass only) also retries 403 once with a
    long backoff; the first pass keeps the fast no-403-retry behavior so a
    blocked runner IP does not turn into a retry burst.
    """
    if limiter is not None:
        limiter.wait()
    try:
        payload = http_get_json(
            API.format(board=board),
            headers=HEADERS,
            timeout=timeout,
            retries=2 if retry_blocked else 3,
            backoff=BLOCKED_RETRY_BACKOFF if retry_blocked else 2.0,
            retry_http_codes={406, 403} if retry_blocked else {406},
        )
    except Exception as error:  # noqa: BLE001 - classified, counted, never silent
        code = _http_code(error)
        if code in (404, 410):
            return {"board": board, "status": "not_found", "http_code": code}
        return {
            "board": board,
            "status": "failed",
            "error_class": classify_error(error),
            "http_code": code,
            "error": str(error)[:200],
        }
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("location"), dict)
        or not isinstance(item["location"].get("name"), str)
        for item in jobs
    ):
        return {"board": board, "status": "failed", "error_class": "invalid_payload",
                "error": "invalid jobs or location in Greenhouse response"}
    brazil_jobs = [item for item in jobs if is_brazilian(item)]
    if not brazil_jobs:
        return {"board": board, "status": "no_brazil"}
    names = [str(item.get("company_name") or "").strip() for item in brazil_jobs]
    company = next((name for name in names if name), board)
    return {
        "board": board,
        "status": "found",
        "company": company,
        "brazil_jobs": len(brazil_jobs),
    }


def load_catalog(value):
    if value.startswith(("http://", "https://")):
        payload = get_json(value, timeout=60)
    else:
        with open(value, encoding="utf-8") as handle:
            payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError("the discovery catalog must be a JSON list of board tokens")
    return sorted({str(item).strip().lower() for item in payload if str(item).strip()} - EXCLUDED)


def load_previous_seed(path):
    """Previous seed companies by board; empty when missing or unreadable."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    companies = payload.get("companies") if isinstance(payload, dict) else None
    previous = {}
    for entry in companies or []:
        if isinstance(entry, dict) and str(entry.get("board") or "").strip():
            previous[str(entry["board"]).strip().lower()] = entry
    return previous


def load_allowlist(path=ALLOWLIST):
    """Boards from the versioned Brazil allowlist; empty when missing.

    The allowlist holds live-validated boards the frozen external catalog
    misses.  Entries under ``excluded`` (already collected by a required or
    named source, or held for an overlap check) are evidence only and are
    never unioned into the candidates.
    """
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    entries = payload.get("boards") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError("the Greenhouse allowlist must carry a 'boards' list")
    boards = set()
    for entry in entries:
        board = entry.get("board") if isinstance(entry, dict) else entry
        board = str(board or "").strip().lower()
        if board:
            boards.add(board)
    return boards - EXCLUDED


def candidate_union(catalog_boards, previous, allowlist):
    """Deduplicated candidates: catalog + previous seed + allowlist."""
    return sorted(
        (set(catalog_boards) | set(previous) | set(allowlist)) - EXCLUDED
    )


def merge_seed(previous, results, complete=True):
    """Merge freshly found boards into the previous seed.

    On a complete run a previous board leaves the seed only on confirmed
    evidence (``not_found`` / ``no_brazil``); a network failure keeps its
    previous entry untouched.  On an incomplete run (``complete=False``) the
    merge is monotonic -- ``previous | found`` -- so confirmed removals are
    deferred to the next complete run and the seed never shrinks.
    Returns (companies, stats).
    """
    by_board = {}
    stats = {"found": 0, "no_brazil": 0, "not_found": 0, "failed": 0,
             "kept_after_failure": 0, "failure_classes": {},
             "failure_codes": {}, "new_found": 0, "removed_confirmed": 0,
             "removed_deferred": 0}
    if not complete:
        by_board.update(previous)
    for result in results:
        status = result["status"]
        stats[status] = stats.get(status, 0) + 1
        if status == "found":
            if result["board"] not in previous:
                stats["new_found"] += 1
            by_board[result["board"]] = {
                "board": result["board"],
                "company": result["company"],
                "brazil_jobs": result["brazil_jobs"],
            }
        elif status in ("not_found", "no_brazil"):
            if result["board"] in previous:
                stats["removed_confirmed"] += 1
                if not complete:
                    stats["removed_deferred"] += 1
        elif status == "failed":
            error_class = result.get("error_class") or "outro"
            stats["failure_classes"][error_class] = (
                stats["failure_classes"].get(error_class, 0) + 1
            )
            code = result.get("http_code")
            code_key = str(code) if code else error_class
            stats["failure_codes"][code_key] = (
                stats["failure_codes"].get(code_key, 0) + 1
            )
            kept = previous.get(result["board"])
            if kept is not None:
                by_board[result["board"]] = kept
                stats["kept_after_failure"] += 1
    companies = sorted(
        by_board.values(),
        key=lambda item: (str(item.get("company") or "").casefold(), item["board"]),
    )
    return companies, stats


def incomplete_reasons(candidate_count, failed):
    """Why the run is incomplete; empty list means a complete run.

    Incompleteness no longer discards validated boards: it switches the
    merge to monotonic partial mode and keeps the exit code non-zero.
    """
    if candidate_count and failed / candidate_count > MAX_FAILURE_SHARE:
        return [
            f"{failed} falhas não-404 em {candidate_count} candidatos "
            f"({failed / candidate_count:.1%} > {MAX_FAILURE_SHARE:.0%}): "
            "descoberta truncada"
        ]
    return []


def guard_reasons(candidate_count, previous_count, merged_count, stats):
    """Hard reasons to refuse overwriting the seed; empty means write.

    Truncation alone is not a hard reason anymore (see
    ``incomplete_reasons``).  The shrink guard only applies to a complete
    run; an incomplete merge is monotonic and cannot shrink by design.
    """
    reasons = []
    complete = not incomplete_reasons(candidate_count, stats.get("failed", 0))
    if complete and previous_count and merged_count < previous_count * (1 - MAX_SEED_SHRINK):
        reasons.append(
            f"seed cairia de {previous_count} para {merged_count} empresas "
            f"(> {MAX_SEED_SHRINK:.0%}): seed anterior preservada"
        )
    if not merged_count:
        reasons.append("seed resultante vazia: seed anterior preservada")
    return reasons


def retry_failed(results, timeout, pause_seconds=RETRY_PAUSE_SECONDS,
                 max_rps=RETRY_MAX_RPS, workers=RETRY_WORKERS):
    """One slower second pass over first-pass failures.

    Pauses once, then revalidates only the failed boards paced at
    ``max_rps`` with few workers and a long-backoff 403 retry.  Returns
    (results, {"attempted": n, "recovered": n}); boards that fail again
    keep their second-pass failure result.
    """
    failed_boards = [r["board"] for r in results if r["status"] == "failed"]
    retry_stats = {"attempted": len(failed_boards), "recovered": 0}
    if not failed_boards:
        return results, retry_stats
    print(
        f"[greenhouse-discovery] segunda passagem lenta: {len(failed_boards)} "
        f"falhas após pausa de {pause_seconds:.0f}s, ritmo máximo "
        f"{max_rps:g} req/s, {workers} workers"
    )
    if pause_seconds > 0:
        time.sleep(pause_seconds)
    limiter = RateLimiter(max_rps)
    retried = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {
            executor.submit(validate_board, board, timeout, limiter, True): board
            for board in failed_boards
        }
        for future in as_completed(futures):
            result = future.result()
            retried[result["board"]] = result
            if result["status"] != "failed":
                retry_stats["recovered"] += 1
    merged = [retried.get(r["board"], r) if r["status"] == "failed" else r
              for r in results]
    return merged, retry_stats


def catalog_last_commit():
    """Last commit date of the external catalog file, or None if unknown."""
    try:
        payload = http_get_json(CATALOG_COMMITS_API, timeout=20, retries=2)
        date = payload[0]["commit"]["committer"]["date"]
        return datetime.fromisoformat(date.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001 - staleness alert is best-effort only
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", default=DEFAULT_CATALOG)
    parser.add_argument("--workers", type=int, default=32)
    parser.add_argument("--timeout", type=int, default=12)
    parser.add_argument("--output", default=str(OUTPUT))
    parser.add_argument("--allowlist", default=str(ALLOWLIST))
    parser.add_argument("--max-rps", type=float, default=0.0,
                        help="global first-pass pacing in req/s (0 = off)")
    parser.add_argument("--retry-pause-seconds", type=float,
                        default=RETRY_PAUSE_SECONDS)
    parser.add_argument("--retry-max-rps", type=float, default=RETRY_MAX_RPS)
    parser.add_argument("--retry-workers", type=int, default=RETRY_WORKERS)
    args = parser.parse_args()

    boards = load_catalog(args.catalog)
    previous = load_previous_seed(args.output)
    allowlist = load_allowlist(args.allowlist)
    # Boards already known to be Brazilian (previous seed, allowlist) are
    # validated even if the external catalog dropped or never had them, so
    # union/removal stays evidence-based.
    candidates = candidate_union(boards, previous, allowlist)
    # Shuffled order: a truncation must not bias the same alphabetical slice.
    random.shuffle(candidates)
    print(f"Validando {len(candidates)} páginas Greenhouse; mantendo somente vagas brasileiras...")
    timeout = max(3, args.timeout)
    limiter = RateLimiter(args.max_rps) if args.max_rps > 0 else None
    results = []
    workers = min(200, max(1, args.workers))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(validate_board, board, timeout, limiter): board
            for board in candidates
        }
        for position, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)
            if result["status"] == "found":
                print(f"  + {result['company']} ({result['board']}): {result['brazil_jobs']}")
            if position % 500 == 0:
                found = sum(1 for item in results if item["status"] == "found")
                failed = sum(1 for item in results if item["status"] == "failed")
                print(f"  {position}/{len(candidates)} verificadas · {found} brasileiras · {failed} falhas")

    results, retry_stats = retry_failed(
        results, timeout,
        pause_seconds=max(0.0, args.retry_pause_seconds),
        max_rps=args.retry_max_rps,
        workers=min(workers, max(1, args.retry_workers)),
    )
    failed = sum(1 for item in results if item["status"] == "failed")
    incomplete = incomplete_reasons(len(candidates), failed)
    complete = not incomplete
    companies, stats = merge_seed(previous, results, complete=complete)
    stats["retry_pass"] = retry_stats
    print(
        "[greenhouse-discovery] "
        f"found={stats['found']} no_brazil={stats['no_brazil']} "
        f"not_found={stats['not_found']} failed={stats['failed']} "
        f"failure_classes={stats['failure_classes']} "
        f"failure_codes={stats['failure_codes']} "
        f"kept_after_failure={stats['kept_after_failure']} "
        f"new_found={stats['new_found']} "
        f"removed_confirmed={stats['removed_confirmed']} "
        f"removed_deferred={stats['removed_deferred']} "
        f"retry_attempted={retry_stats['attempted']} "
        f"retry_recovered={retry_stats['recovered']} "
        f"previous={len(previous)} merged={len(companies)} "
        f"discovery_complete={complete}"
    )
    reasons = guard_reasons(len(candidates), len(previous), len(companies), stats)
    if reasons:
        for reason in reasons:
            print(f"::error::[greenhouse-discovery] {reason}")
        return 1

    last_commit = catalog_last_commit() if args.catalog == DEFAULT_CATALOG else None
    catalog_age_days = None
    if last_commit is not None:
        catalog_age_days = (datetime.now(timezone.utc) - last_commit).days
        if catalog_age_days > CATALOG_STALE_DAYS:
            print(
                "::warning::[greenhouse-discovery] catálogo externo sem "
                f"atualização há {catalog_age_days} dias "
                f"(último commit {last_commit.date().isoformat()}); "
                "boards novos fora dele são invisíveis à descoberta"
            )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(boards),
        "candidate_count_total": len(candidates),
        "allowlist_count": len(allowlist),
        "company_count": len(companies),
        "discovery_complete": complete,
        "incomplete_reasons": incomplete,
        "discovery_stats": stats,
        "catalog_last_commit": last_commit.isoformat() if last_commit else None,
        "catalog_age_days": catalog_age_days,
        "companies": companies,
    }
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(f"Catálogo brasileiro: {len(companies)} empresas · {output}")
    if not complete:
        # Partial seed is written (monotonic merge), but the run must stay
        # visibly failed: the workflow step is continue-on-error and the
        # index commit carries the seed back either way.
        for reason in incomplete:
            print(
                f"::error::[greenhouse-discovery] {reason}: seed parcial "
                "monotônica gravada (previous ∪ found, remoções confirmadas "
                "adiadas ao próximo run completo)"
            )
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
