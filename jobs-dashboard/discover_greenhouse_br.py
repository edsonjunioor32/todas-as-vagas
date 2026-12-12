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
* if non-404 failures exceed a small share of the candidates, or the merged
  seed would shrink by more than 10% versus the previous one, the seed is
  NOT overwritten and the script exits non-zero, visibly;
* candidates are validated in shuffled order so a truncation never biases
  the same alphabetical slice run after run.
"""
import argparse
import json
import random
import sys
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

# Anti-truncation guard thresholds.
MAX_FAILURE_SHARE = 0.02  # non-404 failures above 2% of candidates abort
MAX_SEED_SHRINK = 0.10  # merged seed shrinking >10% vs. previous aborts
CATALOG_STALE_DAYS = 30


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


def validate_board(board, timeout):
    """Classify one candidate board.

    Returns a dict with ``status`` in {found, no_brazil, not_found, failed}.
    Only ``not_found`` (confirmed 404/410) and ``no_brazil`` (200 without
    Brazil jobs) are evidence a board may leave the seed; ``failed`` is
    network/rate-limit uncertainty and is counted by error class.
    """
    try:
        payload = http_get_json(
            API.format(board=board),
            headers=HEADERS,
            timeout=timeout,
            retries=3,
            backoff=2.0,
            retry_http_codes={406},
        )
    except Exception as error:  # noqa: BLE001 - classified, counted, never silent
        if _http_code(error) in (404, 410):
            return {"board": board, "status": "not_found"}
        return {
            "board": board,
            "status": "failed",
            "error_class": classify_error(error),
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


def merge_seed(previous, results):
    """Union of freshly found boards with previous boards that only failed.

    A previous board leaves the seed only on confirmed evidence
    (``not_found`` / ``no_brazil``); a network failure keeps its previous
    entry untouched.  Returns (companies, stats).
    """
    by_board = {}
    stats = {"found": 0, "no_brazil": 0, "not_found": 0, "failed": 0,
             "kept_after_failure": 0, "failure_classes": {}}
    for result in results:
        status = result["status"]
        stats[status] = stats.get(status, 0) + 1
        if status == "found":
            by_board[result["board"]] = {
                "board": result["board"],
                "company": result["company"],
                "brazil_jobs": result["brazil_jobs"],
            }
        elif status == "failed":
            error_class = result.get("error_class") or "outro"
            stats["failure_classes"][error_class] = (
                stats["failure_classes"].get(error_class, 0) + 1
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


def guard_reasons(candidate_count, previous_count, merged_count, stats):
    """Reasons to refuse overwriting the seed; empty list means safe."""
    reasons = []
    failed = stats.get("failed", 0)
    if candidate_count and failed / candidate_count > MAX_FAILURE_SHARE:
        reasons.append(
            f"{failed} falhas não-404 em {candidate_count} candidatos "
            f"({failed / candidate_count:.1%} > {MAX_FAILURE_SHARE:.0%}): "
            "descoberta truncada, seed anterior preservada"
        )
    if previous_count and merged_count < previous_count * (1 - MAX_SEED_SHRINK):
        reasons.append(
            f"seed cairia de {previous_count} para {merged_count} empresas "
            f"(> {MAX_SEED_SHRINK:.0%}): seed anterior preservada"
        )
    if not merged_count:
        reasons.append("seed resultante vazia: seed anterior preservada")
    return reasons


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
    args = parser.parse_args()

    boards = load_catalog(args.catalog)
    previous = load_previous_seed(args.output)
    # Boards already known to be Brazilian are validated even if the
    # external catalog dropped them, so union/removal stays evidence-based.
    candidates = sorted(set(boards) | set(previous))
    # Shuffled order: a truncation must not bias the same alphabetical slice.
    random.shuffle(candidates)
    print(f"Validando {len(candidates)} páginas Greenhouse; mantendo somente vagas brasileiras...")
    results = []
    workers = min(200, max(1, args.workers))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(validate_board, board, max(3, args.timeout)): board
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

    companies, stats = merge_seed(previous, results)
    print(
        "[greenhouse-discovery] "
        f"found={stats['found']} no_brazil={stats['no_brazil']} "
        f"not_found={stats['not_found']} failed={stats['failed']} "
        f"failure_classes={stats['failure_classes']} "
        f"kept_after_failure={stats['kept_after_failure']} "
        f"previous={len(previous)} merged={len(companies)}"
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
        "company_count": len(companies),
        "discovery_stats": stats,
        "catalog_last_commit": last_commit.isoformat() if last_commit else None,
        "catalog_age_days": catalog_age_days,
        "companies": companies,
    }
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(f"Catálogo brasileiro: {len(companies)} empresas · {output}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
