# -*- coding: utf-8 -*-
"""SQLite history plus a compact, public-safe JSON snapshot."""
import calendar
import json
import os
import re
import sqlite3
import statistics
import unicodedata
from datetime import date, datetime, timedelta, timezone

import glassdoor
import portal_payload
import snapshot_contract

LOCAL_TIMEZONE = snapshot_contract.LOCAL_TIMEZONE

# Friday through Monday have a lower volume of new postings. The public
# catalogue therefore uses a 63-calendar-day publication window on those
# local Brazilian weekdays; Tuesday through Thursday keep the normal
# month-based window.
EXTENDED_PUBLICATION_WEEKDAYS = frozenset({0, 4, 5, 6})  # Mon, Fri, Sat, Sun
EXTENDED_PUBLICATION_DAYS = 63

# The warning is intentionally independent from the preservation window. A
# portal must be continuously unsuccessful for 24 full hours before the public
# interface calls attention to it; previously valid rows keep the normal
# publication-age rules.
SOURCE_WARNING_AFTER_HOURS = snapshot_contract.SOURCE_WARNING_AFTER_HOURS

# Additional history retention for a source whose catalogue scan was
# partial/incomplete in the current cycle (e.g. SmartRecruiters): its
# previous rows stay in the historical database this many days beyond
# the normal publication-age cutoff, so a later complete scan can still
# reconcile them instead of the vacancies that failed to be read being
# deleted.  This is history retention only: the public display limit in
# export_snapshot (publication-age cutoff and fresh-days window) is
# unchanged, so retained-but-old rows do not reappear in the portal.
PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS = 30

# SmartRecruiters keeps DBC's public postings active while exposing their
# original release date. This source-specific exception is shared by the
# collector and the snapshot validator so the same active-feed rule is used
# end to end.
RIPPLING_SOURCES = frozenset(snapshot_contract.load_rippling_tenants())

ACTIVE_PUBLIC_FEED_SOURCES = {
    "acegaming",
    "addvisor",
    "afonsofranca",
    "ag3solutions",
    "agenciaf2f",
    "airessoares",
    "alifenino",
    "alyconsultoria",
    "am53",
    "anerd",
    "arauz",
    "assefaz",
    "avanttibr",
    "beltis",
    "bemcriar",
    "beyondhr",
    "brsupply",
    "brwgroup",
    "bymomagroup",
    "cadmus",
    "carone",
    "cdludi",
    "cgtech",
    "ci",
    "conexgp",
    "connectforpeople",
    "conscer",
    "cprocco",
    "crhconsultoria",
    "crp",
    "dbccompany",
    "diskpan",
    "divinavaga",
    "domvsit",
    "drhairfranchising",
    "drhservicos",
    "ehdesenvolvimentohumano",
    "elaw",
    "emphasys",
    "escolacamb",
    "evangelizar",
    "evertecinc",
    "evtit",
    "extrafruti",
    "felexrh",
    "fitoag",
    "flynowdigital",
    "fpdhconsultoria",
    "futurach",
    "gbase",
    "genica",
    "gestaoinovada",
    "globalti",
    "graficamalires",
    "grupoepa",
    "grupofenix",
    "grupolivemed",
    "grupowish",
    "h2club",
    "healthbit",
    "huntit",
    "hrin",
    "humtech",
    "hyper",
    "iebtinovacao",
    "igma",
    "imaginebeyond",
    "indiq",
    "infox",
    "inoveben",
    "iob",
    "ipm",
    "ittwoyou",
    "jobi-hub",
    "jobterceirizacao",
    "klubi",
    "koria",
    "lagoazuldistribuicao",
    "lenarge",
    "lifentechpeopleinnovation",
    "liquidz",
    "lmveterinaria",
    "ludwigpoloni",
    "m2consult",
    "matec",
    "matrizrh",
    "megabrasilrh",
    "metododeconversao",
    "metrisdho",
    "meutudo",
    "minsait",
    "positivosmais",
    "modaxo",
    "mollicait",
    "moovgenteegestao",
    "mperfetto",
    "nacaodigital",
    "nansen",
    "nddtech",
    "npwdigital",
    "peoplecapitalhumano",
    "peoplemeet",
    "pipastudios",
    "po2hc",
    "pontotel",
    "prefeituramunicipaldexaxim",
    "prestorh",
    "principiaskin",
    "prologapp",
    "prosperi",
    "r2ventures",
    "rcstecnologia",
    "recrutify",
    "relourh",
    "reply",
    "reponto",
    "resfriar",
    "rhgrandestalentos",
    "rhshopping",
    "rhville",
    "rodriguesassessoria",
    "sacavalcante",
    "salesimpact",
    "salesleadersgroup",
    "sapiens",
    "saulopedrosocoach",
    "seidor",
    "selbetti",
    "sinqia",
    "sioux",
    "snd",
    "sougrupodj",
    "soulemure",
    "stetsom",
    "supergirodistribuidora",
    "petlove",
    "economart",
    "savegnago",
    "grupoluck",
    "grupokoch",
    "atakarejo",
    "bravante",
    "supermercadosvianense",
    "recibom",
    "vagasdiaadia",
    "grupovanguarda",
    "tirol",
    "novomateus",
    "insi",
    "datum",
    "tagguirh",
    "tagna",
    "talentworksrh",
    "tatianalisehumana",
    "tec2cloud",
    "tecadi",
    "tecnocomp",
    "telesilengenharia",
    "thesgp",
    "topmed",
    "topmind",
    "toptalent",
    "trivenhraasconsultoriagestaoestrategica",
    "uniflexgroup",
    # Valorei still lists older postings as open on its current public board.
    "valorei",
    # Jobii's paginated public board contains only currently active vacancies.
    "jobii",
    "vagasautomotivas",
    "vagasconsultoria",
    "verity",
    "verus",
    "viabilizenegocios",
    "vitaedesenvolvimento",
    "voerh",
    "weemais",
    "workrequest",
    "yukaline",
} | RIPPLING_SOURCES

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_uid          TEXT PRIMARY KEY,
    source           TEXT,
    title            TEXT,
    company          TEXT,
    area             TEXT,
    seniority        TEXT,
    work_model       TEXT,
    city             TEXT,
    state            TEXT,
    country          TEXT,
    market           TEXT,
    salary_min       REAL,
    salary_max       REAL,
    salary_currency  TEXT,
    published_date   TEXT,
    expires_date     TEXT,
    first_seen_date  TEXT,
    last_seen_date   TEXT,
    url              TEXT,
    skills           TEXT,
    contract_types   TEXT,
    pcd              INTEGER DEFAULT 0,
    blind_selection  INTEGER DEFAULT 0,
    description      TEXT DEFAULT '',
    dedupe_key       TEXT,
    source_status    TEXT DEFAULT '',
    source_type      TEXT DEFAULT '',
    source_publication_type TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(dedupe_key);
CREATE INDEX IF NOT EXISTS idx_jobs_seen ON jobs(last_seen_date);
CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
CREATE TABLE IF NOT EXISTS rippling_first_seen (
    job_uid TEXT PRIMARY KEY,
    first_seen_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot_suppressed_jobs (
    job_uid TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS source_health (
    source              TEXT PRIMARY KEY,
    last_success_at     TEXT DEFAULT '',
    failure_started_at  TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS source_volume (
    observed_at  TEXT NOT NULL,
    source       TEXT NOT NULL,
    jobs         INTEGER NOT NULL,
    PRIMARY KEY (observed_at, source)
);
CREATE INDEX IF NOT EXISTS idx_source_volume_source_observed ON source_volume(source, observed_at);
CREATE TABLE IF NOT EXISTS detail_cache (
    source       TEXT NOT NULL,
    native_id    TEXT NOT NULL,
    payload      TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    PRIMARY KEY (source, native_id)
);
CREATE INDEX IF NOT EXISTS idx_detail_cache_fetched ON detail_cache(fetched_at);
"""

MIGRATION_COLUMNS = {
    "expires_date": "TEXT",
    "contract_types": "TEXT",
    "pcd": "INTEGER DEFAULT 0",
    "blind_selection": "INTEGER DEFAULT 0",
    "description": "TEXT DEFAULT ''",
    "source_status": "TEXT DEFAULT ''",
    "source_type": "TEXT DEFAULT ''",
    "source_publication_type": "TEXT DEFAULT ''",
}

_STOP = re.compile(
    r"\b(pleno|senior|junior|especialista|analista|estagi\w*|trainee|aprendiz|"
    r"remoto|remote|hibrido|presencial|home\s*office|jr|sr|pl|i{1,3}|\d+)\b",
    re.I,
)


def _norm(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode().lower()
    text = _STOP.sub(" ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def dedupe_key(title, company):
    return f"{_norm(title)}|{_norm(company)}"


def months_ago(value, months):
    """Return the same day ``months`` earlier, clamped to the target month."""
    year = value.year
    month = value.month - months
    while month <= 0:
        year -= 1
        month += 12
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def active_feed_cutoff(today):
    """Oldest publication allowed for eligible active public feeds."""
    value = date.fromisoformat(today) if isinstance(today, str) else today
    return months_ago(value, 6).isoformat()


def local_today():
    return datetime.now(LOCAL_TIMEZONE).date()


def publication_max_age_days(today=None):
    """Return the weekday-sensitive publication window in calendar days."""
    today_value = date.fromisoformat(today) if isinstance(today, str) else (today or local_today())
    if today_value.weekday() in EXTENDED_PUBLICATION_WEEKDAYS:
        return EXTENDED_PUBLICATION_DAYS
    return None


def publication_cutoff(today=None, max_age_months=2, max_age_days=None):
    """Return the effective publication cutoff for the local collection date."""
    today_value = date.fromisoformat(today) if isinstance(today, str) else (today or local_today())
    effective_days = (
        publication_max_age_days(today_value)
        if max_age_days is None else max(0, max_age_days)
    )
    if effective_days is not None:
        return (today_value - timedelta(days=effective_days)).isoformat()
    return months_ago(today_value, max(0, max_age_months)).isoformat()


def connect(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    for name, definition in MIGRATION_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
    placeholders = ', '.join('?' for _ in RIPPLING_SOURCES)
    if placeholders:
        conn.execute(
            f"INSERT OR IGNORE INTO rippling_first_seen (job_uid, first_seen_date) "
            f"SELECT job_uid, first_seen_date FROM jobs WHERE source IN ({placeholders}) "
            "AND first_seen_date IS NOT NULL AND first_seen_date <> ''",
            tuple(sorted(RIPPLING_SOURCES)),
        )
    conn.commit()
    return conn


def utc_now_iso():
    """Return an explicit UTC timestamp for source-health comparisons."""
    return datetime.now(timezone.utc).isoformat()


def backfill_source_health(conn):
    """Seed health timestamps from existing job history after the migration."""
    conn.execute(
        """
        INSERT INTO source_health (source, last_success_at, failure_started_at)
        SELECT TRIM(source),
               SUBSTR(TRIM(MAX(last_seen_date)), 1, 10) || 'T23:59:59+00:00',
               ''
        FROM jobs
        WHERE TRIM(COALESCE(source, '')) <> ''
          AND TRIM(COALESCE(last_seen_date, '')) <> ''
        GROUP BY TRIM(source)
        ON CONFLICT(source) DO UPDATE SET
            last_success_at = CASE
                WHEN TRIM(COALESCE(source_health.last_success_at, '')) = ''
                THEN excluded.last_success_at
                ELSE source_health.last_success_at
            END
        """
    )
    conn.commit()


SOURCE_VOLUME_WINDOW_DAYS = 7
SOURCE_VOLUME_RETENTION_DAYS = 30
SOURCE_VOLUME_MIN_BASELINE = 10
SOURCE_VOLUME_DROP_RATIO = 0.5


def source_volume_alerts(conn, counts, healthy_sources, observed_at=None,
                         window_days=SOURCE_VOLUME_WINDOW_DAYS,
                         min_baseline=SOURCE_VOLUME_MIN_BASELINE,
                         drop_ratio=SOURCE_VOLUME_DROP_RATIO):
    """Compare this run with the median of recent runs, per healthy source.

    Sources that failed are already reported by ``source_health``; this only
    catches silent degradation, when a source "succeeds" but returns far fewer
    jobs than usual. Small baselines are ignored to avoid noise.
    """
    observed_at = str(observed_at or utc_now_iso()).strip()
    sources = sorted({str(s).strip() for s in healthy_sources if str(s).strip()})
    if not sources:
        return []
    since = (
        datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        - timedelta(days=window_days)
    ).isoformat()
    history_by_source = {}
    for source, jobs in conn.execute(
        "SELECT source, jobs FROM source_volume WHERE observed_at >= ? "
        "AND observed_at < ?",
        (since, observed_at),
    ):
        history_by_source.setdefault(str(source or "").strip(), []).append(jobs)
    alerts = []
    for source in sources:
        history = history_by_source.get(source)
        if not history:
            continue
        baseline = statistics.median(history)
        current = int(counts.get(source, 0))
        if baseline >= min_baseline and current < baseline * drop_ratio:
            alerts.append({
                "source": source,
                "jobs": current,
                "baseline": baseline,
                "runs": len(history),
            })
    return alerts


def record_source_volumes(conn, counts, healthy_sources, observed_at=None,
                          retention_days=SOURCE_VOLUME_RETENTION_DAYS):
    """Store per-source job counts for healthy sources and prune old samples."""
    observed_at = str(observed_at or utc_now_iso()).strip()
    rows = [
        (observed_at, source, int(counts.get(source, 0)))
        for source in sorted({str(s).strip() for s in healthy_sources if str(s).strip()})
    ]
    if rows:
        conn.executemany(
            "INSERT OR REPLACE INTO source_volume (observed_at, source, jobs) "
            "VALUES (?, ?, ?)",
            rows,
        )
    cutoff = (
        datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        - timedelta(days=retention_days)
    ).isoformat()
    conn.execute("DELETE FROM source_volume WHERE observed_at < ?", (cutoff,))


def update_source_health(conn, attempted_sources, failed_sources,
                         observed_at=None, paused_sources=None):
    """Persist the last success and the beginning of a continuous outage.

    Paused sources were not attempted on purpose: they are not failures,
    so any stale ``failure_started_at`` left from before the pause (or
    from when paused sources were marked unavailable) is cleared without
    touching ``last_success_at``.
    """
    backfill_source_health(conn)
    paused = {
        str(source).strip() for source in (paused_sources or [])
        if str(source).strip()
    }
    attempted = {
        str(source).strip() for source in (attempted_sources or [])
        if str(source).strip()
    } - paused
    failed = {
        str(source).strip() for source in (failed_sources or [])
        if str(source).strip()
    } - paused
    observed_at = str(observed_at or utc_now_iso()).strip()
    for source in sorted(paused):
        conn.execute(
            """
            INSERT INTO source_health (source, last_success_at, failure_started_at)
            VALUES (?, '', '')
            ON CONFLICT(source) DO UPDATE SET failure_started_at = ''
            """,
            (source,),
        )
    for source in sorted(attempted):
        if source in failed:
            conn.execute(
                """
                INSERT INTO source_health (source, last_success_at, failure_started_at)
                VALUES (?, '', ?)
                ON CONFLICT(source) DO UPDATE SET
                    failure_started_at = CASE
                        WHEN TRIM(COALESCE(source_health.failure_started_at, '')) = ''
                        THEN excluded.failure_started_at
                        ELSE source_health.failure_started_at
                    END
                """,
                (source, observed_at),
            )
        else:
            conn.execute(
                """
                INSERT INTO source_health (source, last_success_at, failure_started_at)
                VALUES (?, ?, '')
                ON CONFLICT(source) DO UPDATE SET
                    last_success_at = excluded.last_success_at,
                    failure_started_at = ''
                """,
                (source, observed_at),
            )
    conn.commit()


def source_health_snapshot(conn):
    """Return source health metadata safe for the public snapshot."""
    backfill_source_health(conn)
    rows = conn.execute(
        """
        SELECT source, last_success_at, failure_started_at
        FROM source_health
        WHERE TRIM(COALESCE(source, '')) <> ''
        ORDER BY source
        """
    ).fetchall()
    return {
        str(source): {
            "last_success_at": str(last_success or "").strip(),
            "failure_started_at": str(failure_started or "").strip(),
        }
        for source, last_success, failure_started in rows
    }


def reconcile_snapshot_suppression(conn, empty_sources, observed_rows, healthy_sources):
    """Hide historical rows after a confirmed empty, until observed again."""
    conn.executemany(
        "INSERT OR IGNORE INTO snapshot_suppressed_jobs (job_uid) SELECT job_uid FROM jobs WHERE source = ?",
        [(source,) for source in empty_sources],
    )
    conn.executemany(
        "DELETE FROM snapshot_suppressed_jobs WHERE job_uid = ?",
        [(f"{row['source']}:{row['native_id'] or row['url']}",)
         for row in observed_rows if row.get("source") in healthy_sources],
    )
    conn.commit()


def upsert(conn, jobs, today=None):
    today = today or local_today().isoformat()
    rippling_observations = []

    def values():
        for item in jobs:
            uid = f"{item['source']}:{item['native_id'] or item['url']}"
            rippling_uid = uid if item['source'] in RIPPLING_SOURCES else None
            if rippling_uid:
                rippling_observations.append((uid, today))
            skills = " · ".join(dict.fromkeys(item.get("skills") or []))[:500]
            contracts = " · ".join(dict.fromkeys(item.get("contract_types") or []))[:240]
            yield (
                uid, item["source"], item["title"], item["company"], item.get("area", ""),
                item.get("seniority", ""), item.get("work_model", ""), item.get("city", ""),
                item.get("state", ""), item.get("country", ""), item.get("market", ""),
                item.get("salary_min"), item.get("salary_max"), item.get("salary_currency"),
                item.get("published_date", ""), item.get("expires_date", ""), rippling_uid, today, today,
                item.get("url", ""), skills, contracts, int(bool(item.get("pcd"))),
                int(bool(item.get("blind_selection"))), "",
                dedupe_key(item["title"], item["company"]),
                item.get("source_status", ""), item.get("source_type", ""),
                item.get("source_publication_type", ""),
            )

    conn.executemany("""
        INSERT INTO jobs (
            job_uid, source, title, company, area, seniority, work_model, city,
            state, country, market, salary_min, salary_max, salary_currency,
            published_date, expires_date, first_seen_date, last_seen_date, url,
            skills, contract_types, pcd, blind_selection, description, dedupe_key,
            source_status, source_type, source_publication_type
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,COALESCE((SELECT first_seen_date FROM rippling_first_seen WHERE job_uid = ?), ?),?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(job_uid) DO UPDATE SET
            last_seen_date=excluded.last_seen_date,
            title=excluded.title, company=excluded.company, area=excluded.area,
            seniority=excluded.seniority,
            work_model=COALESCE(NULLIF(excluded.work_model, ''), jobs.work_model),
            city=excluded.city, state=excluded.state, country=excluded.country,
            market=excluded.market, salary_min=excluded.salary_min,
            salary_max=excluded.salary_max, salary_currency=excluded.salary_currency,
            published_date=COALESCE(NULLIF(excluded.published_date, ''), jobs.published_date),
            expires_date=COALESCE(NULLIF(excluded.expires_date, ''), jobs.expires_date),
            url=excluded.url, skills=excluded.skills,
            contract_types=excluded.contract_types, pcd=excluded.pcd,
            blind_selection=excluded.blind_selection, description='',
            dedupe_key=excluded.dedupe_key,
            source_status=excluded.source_status,
            source_type=excluded.source_type,
            source_publication_type=excluded.source_publication_type
    """, values())
    conn.executemany(
        "INSERT OR IGNORE INTO rippling_first_seen (job_uid, first_seen_date) VALUES (?, ?)",
        rippling_observations,
    )
    conn.commit()



def apply_source_repairs(conn, repairs):
    """Apply source-specific corrections to already stored rows."""
    updates = []
    for job_uid, item in (repairs or {}).items():
        if not job_uid or not isinstance(item, dict):
            continue
        city = str(item.get("city") or "").strip()
        state = str(item.get("state") or "").strip()
        model = str(item.get("work_model") or "").strip()
        published = str(item.get("published_date") or "").strip()
        if not city and not state and not model and not published:
            continue
        updates.append((city, state, model, model, published, published, job_uid))
    if not updates:
        return 0
    conn.executemany(
        """
        UPDATE jobs
        SET city = CASE WHEN ? <> '' THEN ? ELSE city END,
            state = CASE WHEN ? <> '' THEN ? ELSE state END,
            work_model = CASE WHEN ? <> '' THEN ? ELSE work_model END,
            published_date = CASE WHEN ? <> '' THEN ? ELSE published_date END
        WHERE job_uid = ?
        """,
        [
            (city, city, state, state, model, model, published, published, job_uid)
            for city, state, model, _model, published, _published, job_uid in updates
        ],
    )
    conn.commit()
    return len(updates)


def rewrite_source_urls(conn, source, url_builder):
    """Rewrite stored links for a source after its public URL contract changes."""
    candidates = conn.execute(
        "SELECT job_uid, title, url FROM jobs WHERE source = ?",
        (source,),
    ).fetchall()
    updates = []
    for job_uid, title, current_url in candidates:
        prefix, separator, native_id = str(job_uid or "").partition(":")
        if not separator or prefix != source or not native_id:
            continue
        new_url = str(url_builder(native_id, title) or "").strip()
        if new_url and new_url != str(current_url or "").strip():
            updates.append((new_url, job_uid))
    if updates:
        conn.executemany("UPDATE jobs SET url = ? WHERE job_uid = ?", updates)
        conn.commit()
    return len(updates)


def rewrite_source_market(conn, source, current_market, replacement):
    """Repair a source-specific market label already stored in history."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET market = ?
        WHERE source = ?
          AND LOWER(TRIM(COALESCE(market, ""))) = ?
        """,
        (
            replacement,
            source,
            str(current_market or "").strip().casefold(),
        ),
    )
    if cursor.rowcount:
        conn.commit()
    return cursor.rowcount


def rewrite_source_market_all(conn, source, replacement):
    """Set one market label for every historical row from a source."""
    cursor = conn.execute(
        """
        UPDATE jobs
        SET market = ?
        WHERE source = ?
          AND COALESCE(market, "") <> ?
        """,
        (replacement, source, replacement),
    )
    if cursor.rowcount:
        conn.commit()
    return cursor.rowcount


def clear_linkedin_work_models(conn, jobs=None, target_uids=None):
    """Clear stale LinkedIn labels before applying the latest verified snapshot.

    If jobs or target_uids are provided, only rows being updated in the current
    snapshot have their work_model reset, preserving the historical modality
    of prior valid vacancies that did not appear in the latest snapshot.
    """
    if jobs is not None or target_uids is not None:
        uids = set()
        if target_uids:
            for item in target_uids:
                uid_str = str(item or "").strip()
                if not uid_str:
                    continue
                if not uid_str.startswith("linkedin:"):
                    uid_str = f"linkedin:{uid_str}"
                uids.add(uid_str)
        if jobs is not None:
            for item in jobs:
                if isinstance(item, dict):
                    src = item.get("source", "")
                    if src == "linkedin":
                        native_or_url = item.get("native_id") or item.get("url")
                        if native_or_url:
                            uids.add(f"linkedin:{native_or_url}")
                elif isinstance(item, str):
                    s = item.strip()
                    if s:
                        if not s.startswith("linkedin:"):
                            s = f"linkedin:{s}"
                        uids.add(s)
        if not uids:
            return 0
        cleared = 0
        uid_list = list(uids)
        chunk_size = 500
        for i in range(0, len(uid_list), chunk_size):
            chunk = uid_list[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor = conn.execute(
                f"""
                UPDATE jobs
                SET work_model = ''
                WHERE source = 'linkedin'
                  AND job_uid IN ({placeholders})
                  AND TRIM(COALESCE(work_model, '')) <> ''
                """,
                chunk,
            )
            cleared += cursor.rowcount
        return cleared

    cursor = conn.execute("""
        UPDATE jobs
        SET work_model = ''
        WHERE source = 'linkedin'
          AND TRIM(COALESCE(work_model, '')) <> ''
    """)
    return cursor.rowcount


def upsert_linkedin_snapshot(conn, jobs, today=None):
    """Replace stored LinkedIn labels and upsert its snapshot atomically."""
    try:
        cleared = clear_linkedin_work_models(conn, jobs=jobs)
        upsert(conn, jobs, today=today)
    except Exception:
        conn.rollback()
        raise
    return cleared


def infer_missing_work_models(conn):
    """Infer the modality only when the portal did not provide it.

    A vacancy whose only location is Brazil is nationwide remote. A Brazilian
    city/location is treated as on-site unless the source explicitly said
    remote or hybrid.
    """
    remote = conn.execute("""
        UPDATE jobs
        SET work_model = 'remote'
        WHERE TRIM(COALESCE(work_model, '')) = ''
          AND source <> 'linkedin'
          AND (
              LOWER(TRIM(COALESCE(country, ''))) IN ('br', 'brasil', 'brazil')
              OR LOWER(TRIM(COALESCE(market, ''))) = 'br'
          )
          AND (
              LOWER(TRIM(COALESCE(city, ''))) IN (
                  'br', 'brasil', 'brazil', 'remoto', 'remote', 'home office'
              )
              OR (
                  TRIM(COALESCE(city, '')) = ''
                  AND LOWER(TRIM(COALESCE(country, ''))) IN ('brasil', 'brazil')
              )
          )
    """).rowcount
    on_site = conn.execute("""
        UPDATE jobs
        SET work_model = 'on-site'
        WHERE TRIM(COALESCE(work_model, '')) = ''
          AND source <> 'linkedin'
          AND TRIM(COALESCE(city, '')) <> ''
          AND (
              LOWER(TRIM(COALESCE(country, ''))) IN ('br', 'brasil', 'brazil')
              OR LOWER(TRIM(COALESCE(market, ''))) = 'br'
          )
    """).rowcount
    changed = max(0, remote) + max(0, on_site)
    if changed:
        conn.commit()
    return changed


_BRAZIL_LOCATION_RE = re.compile(
    r"\b(?:brasil|brazil|s[aã]o paulo|rio de janeiro|belo horizonte|bras[ií]lia|"
    r"curitiba|porto alegre|recife|fortaleza|salvador|florian[oó]polis|campinas|"
    r"goi[aâ]nia|vit[oó]ria|jo[aã]o pessoa|manaus|bel[eé]m|natal|macei[oó]|"
    r"aracaju|cuiab[aá]|campo grande|joinville|uberl[aâ]ndia)\b",
    re.I,
)

_GREENHOUSE_BOARD_URL_RE = re.compile(
    r"(?:job-boards|boards)\.greenhouse\.io/([^/?#]+)/jobs/",
    re.I,
)


def greenhouse_board_from_url(url):
    """Return the Greenhouse board slug encoded in a public job URL."""
    match = _GREENHOUSE_BOARD_URL_RE.search(str(url or ""))
    return match.group(1).strip().casefold() if match else ""


def purge_greenhouse_non_brazil(conn, current_uids=None):
    """Remove invalid legacy rows without discarding freshly validated jobs.

    The current Greenhouse collector already applies the board-aware Brazil
    filter. Its accepted UIDs are authoritative even when the location is a
    valid value that the generic legacy regex cannot recognize, such as
    ``Barueri/SP`` or ``Remoto``.
    """
    current = {
        str(uid or "").strip()
        for uid in (current_uids or [])
        if str(uid or "").strip()
    }
    candidates = conn.execute(
        "SELECT job_uid, city FROM jobs WHERE source = 'greenhouse'"
    ).fetchall()
    invalid = [
        uid for uid, city in candidates
        if uid not in current and not _BRAZIL_LOCATION_RE.search(str(city or ""))
    ]
    if invalid:
        conn.executemany("DELETE FROM jobs WHERE job_uid = ?", [(uid,) for uid in invalid])
        conn.commit()
    return len(invalid)


def purge_source_rows_not_in_uids(conn, source, current_uids):
    """Remove stale, invalid or legacy-identified rows after a complete catalog succeeds."""
    allowed = {str(uid or "").strip() for uid in current_uids if str(uid or "").strip()}
    if not allowed:
        return 0
    candidates = conn.execute(
        "SELECT job_uid FROM jobs WHERE source = ?", (source,)
    ).fetchall()
    invalid = [uid for (uid,) in candidates if str(uid or "").strip() not in allowed]
    if invalid:
        conn.executemany("DELETE FROM jobs WHERE job_uid = ?", [(uid,) for uid in invalid])
        conn.commit()
    return len(invalid)


def reconcile_greenhouse_boards(conn, health):
    """Reconcile only boards whose current response was complete.

    A Greenhouse collection can be partially unavailable. Healthy boards are
    authoritative and may remove vacancies that disappeared from their live
    API response; failed boards are left untouched so a transient outage cannot
    erase valid historical rows. A retired (HTTP 404) board is safe to clear
    because its public board no longer exists.
    """
    if not isinstance(health, dict):
        return 0
    boards = health.get("boards") or {}
    if not isinstance(boards, dict):
        return 0
    candidates = conn.execute(
        "SELECT job_uid, url FROM jobs WHERE source = 'greenhouse'"
    ).fetchall()
    by_board = {}
    for job_uid, url in candidates:
        board_slug = greenhouse_board_from_url(url)
        if board_slug:
            by_board.setdefault(board_slug, []).append(job_uid)
    to_delete = []
    for board, result in boards.items():
        if not isinstance(result, dict):
            continue
        status = str(result.get("status") or "").strip().casefold()
        if status not in {"ok", "retired"}:
            continue
        board_slug = str(board or "").strip().casefold()
        board_uids = by_board.get(board_slug)
        if not board_uids:
            continue
        allowed = {
            str(uid or "").strip()
            for uid in (result.get("uids") or [])
            if str(uid or "").strip()
        }
        for job_uid in board_uids:
            if status == "retired" or str(job_uid or "").strip() not in allowed:
                to_delete.append((job_uid,))
    if to_delete:
        conn.executemany("DELETE FROM jobs WHERE job_uid = ?", to_delete)
        conn.commit()
    return len(to_delete)

def prune(conn, keep_days=120, today=None, max_age_months=2,
          active_feed_sources=None, max_age_days=None,
          selected_sources=None, partial_catalog_sources=None):
    today = today or local_today().isoformat()
    seen_cutoff = (date.fromisoformat(today) - timedelta(days=keep_days)).isoformat()
    age_cutoff = publication_cutoff(
        today, max_age_months, max_age_days=max_age_days
    )
    gupy_cutoff = months_ago(
        date.fromisoformat(today), max(0, max_age_months)
    ).isoformat()
    selected_set = {
        str(source).strip() for source in (selected_sources or [])
        if str(source).strip()
    } if selected_sources is not None else None
    active_set = {
        str(source).strip() for source in (active_feed_sources or [])
        if str(source).strip() in ACTIVE_PUBLIC_FEED_SOURCES
    }
    if selected_set is not None:
        active_set.update(
            source for source in ACTIVE_PUBLIC_FEED_SOURCES
            if source not in selected_set
        )
    active = sorted(active_set)
    exemptions = []
    active_params = []
    if active:
        placeholders = ", ".join("?" for _ in active)
        exemptions.append(f"source IN ({placeholders})")
        active_params.extend(active)
    partial = sorted({
        str(source).strip()
        for source in (partial_catalog_sources or [])
        if str(source).strip()
    })
    if partial:
        # History-only extra retention (see the constant above): rows of
        # a partial/incomplete catalogue survive prune until
        # PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS past the normal
        # publication-age cutoff.  Display eligibility is untouched.
        partial_cutoff = (
            date.fromisoformat(age_cutoff)
            - timedelta(days=PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS)
        ).isoformat()
        placeholders = ", ".join("?" for _ in partial)
        exemptions.append(
            f"source IN ({placeholders}) "
            "AND COALESCE(NULLIF(published_date, ''), first_seen_date) >= ?"
        )
        active_params.extend([*partial, partial_cutoff])
    publication_exemption = " OR ".join(f"({item})" for item in exemptions) or "0"
    partial_seen_cutoff = (
        date.fromisoformat(seen_cutoff)
        - timedelta(days=PARTIAL_CATALOG_HISTORY_EXTRA_RETENTION_DAYS)
    ).isoformat()
    partial_seen_exemption = "0"
    seen_params = []
    if partial:
        placeholders = ", ".join("?" for _ in partial)
        partial_seen_exemption = f"source IN ({placeholders}) AND last_seen_date >= ?"
        seen_params = [*partial, partial_seen_cutoff]
    cursor = conn.execute(f"""
        DELETE FROM jobs
        WHERE (last_seen_date < ? AND NOT ({partial_seen_exemption}))
           OR (
               COALESCE(NULLIF(published_date, ''), first_seen_date) < ?
               AND NOT ({publication_exemption})
           )
           OR (
               source = 'gupy'
               AND (
                   NULLIF(published_date, '') IS NULL
                   OR published_date < ?
                   OR (NULLIF(expires_date, '') IS NOT NULL AND expires_date < ?)
               )
           )
           OR (source = 'greenhouse' AND COALESCE(market, '') <> 'BR')
    """, (seen_cutoff, *seen_params, age_cutoff, *active_params, gupy_cutoff, today))
    conn.commit()
    return cursor.rowcount


def maybe_vacuum(conn, min_freelist_ratio=0.15):
    """Run SQLite VACUUM only when reclaimed freelist pages meet the threshold."""
    page_count = int(conn.execute("PRAGMA page_count").fetchone()[0] or 0)
    freelist_pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
    ratio = (freelist_pages / page_count) if page_count > 0 else 0.0
    if page_count <= 0 or ratio < float(min_freelist_ratio):
        return {
            "vacuumed": False,
            "page_count": page_count,
            "freelist_pages": freelist_pages,
            "freelist_ratio": ratio,
        }
    conn.commit()
    conn.execute("VACUUM")
    return {
        "vacuumed": True,
        "page_count": page_count,
        "freelist_pages": freelist_pages,
        "freelist_ratio": ratio,
    }


def _canonicalize_snapshot_rows(rows):
    """Collapse the legacy ``Nerdin`` source spelling into its canonical key."""
    result = []
    nerdin_positions = {}
    for row in rows:
        source = str(row[0] or "").strip()
        if source.casefold() == "nerdin":
            source = "nerdin"
            row = (source, *row[1:])
        if source != "nerdin":
            result.append(row)
            continue

        url = str(row[17] or "").strip().split("#", 1)[0].split("?", 1)[0]
        url_key = url.rstrip("/").casefold()
        if not url_key:
            result.append(row)
            continue
        position = nerdin_positions.get(url_key)
        if position is None:
            nerdin_positions[url_key] = len(result)
            result.append(row)
            continue

        existing = result[position]
        if str(row[15] or "") > str(existing[15] or ""):
            preferred, fallback = row, existing
        else:
            preferred, fallback = existing, row
        merged = list(preferred)
        for index, value in enumerate(merged):
            if index == 0:
                merged[index] = "nerdin"
            elif index == 14:
                seen = [
                    str(candidate)
                    for candidate in (preferred[index], fallback[index])
                    if candidate
                ]
                merged[index] = min(seen) if seen else ""
            elif index == 15:
                seen = [
                    str(candidate)
                    for candidate in (preferred[index], fallback[index])
                    if candidate
                ]
                merged[index] = max(seen) if seen else ""
            elif value in (None, "") and fallback[index] not in (None, ""):
                merged[index] = fallback[index]
        result[position] = tuple(merged)
    return result

def export_snapshot(conn, out_path, fresh_days=3, today=None, max_jobs=None,
                    max_age_months=2,
                    max_raw_mb=64, source_counts=None, failed_sources=None,
                    max_age_days=None, selected_sources=None, glassdoor_cache=None,
                    active_feed_sources=None, paused_sources=None):
    """Export jobs seen in a recent successful collection window.

    A three-day tolerance prevents a temporary portal outage from instantly
    removing all of that portal's vacancies from the public page. When a
    source explicitly failed, its last valid rows remain eligible until the
    normal publication-age cutoff instead of disappearing after three days.
    Paused sources (``paused_sources``) keep the same row preservation but
    are reported separately in the payload: they were not attempted, so
    they never appear in ``failed_sources`` or in the outage warning.
    Gupy is the exception: its cached rows are not current unless a successful
    collection on this date confirms a public candidate-MCP result (or the
    legacy published/external evidence) and a permitted non-talent-pool type.
    By default the public snapshot is not truncated by a job-count limit;
    callers may still pass ``max_jobs`` for an explicitly bounded export.
    """
    today = today or local_today().isoformat()
    cutoff = (date.fromisoformat(today) - timedelta(days=max(0, fresh_days - 1))).isoformat()
    effective_max_age_days = (
        publication_max_age_days(today)
        if max_age_days is None else max(0, max_age_days)
    )
    age_cutoff = publication_cutoff(
        today, max_age_months, max_age_days=effective_max_age_days
    )
    gupy_cutoff = months_ago(
        date.fromisoformat(today), max(0, max_age_months)
    ).isoformat()
    selected_set = {
        str(source).strip() for source in (selected_sources or [])
        if str(source).strip()
    } if selected_sources is not None else None
    health_snapshot = source_health_snapshot(conn)
    paused = sorted({
        str(source).strip() for source in (paused_sources or [])
        if str(source).strip()
    })
    paused_set = set(paused)
    persisted_failures = [
        source for source, item in health_snapshot.items()
        if item.get("failure_started_at") and source not in paused_set
    ]
    raw_failed = list(failed_sources or [])
    if selected_set is not None:
        raw_failed.extend(persisted_failures)
    failed = sorted({
        str(source).strip() for source in raw_failed
        if str(source).strip() and str(source).strip() not in paused_set
    })
    preserve_failed = [
        source for source in sorted(set(failed) | paused_set)
        if source != "gupy"
    ]
    failed_clause = ""
    failed_params = []
    if preserve_failed:
        placeholders = ", ".join("?" for _ in preserve_failed)
        failed_clause = f" OR source IN ({placeholders})"
        failed_params = preserve_failed
    gupy_failed_clause = " AND source <> 'gupy'" if "gupy" in failed else ""
    source_counts = source_counts or {}
    # Public company boards can expose active postings with an older opening date. Include that source only
    # when the current collection actually returned rows; a failed/absent
    # source never receives this exception. In partial runs, unattempted feed sources
    # retain their eligibility so their valid rows in jobs.db are not dropped.
    active_feed_sources = [
        source for source in sorted(ACTIVE_PUBLIC_FEED_SOURCES)
        if ((source_counts.get(source, 0) if active_feed_sources is None
             else source in active_feed_sources) and source not in failed)
        or (selected_set is not None and source not in selected_set)
    ]
    active_feed_clause = ""
    active_feed_params = []
    if active_feed_sources:
        placeholders = ", ".join("?" for _ in active_feed_sources)
        active_feed_clause = (
            f" OR (source IN ({placeholders}) "
            "AND COALESCE(NULLIF(published_date, ''), first_seen_date) >= ?)"
        )
        active_feed_params = [*active_feed_sources, active_feed_cutoff(today)]
    feed_sources = sorted(ACTIVE_PUBLIC_FEED_SOURCES)
    feed_placeholders = ", ".join("?" for _ in feed_sources)

    # Gupy cutoff: in a full run or when Gupy was selected, require collection on this date.
    # In a partial run where Gupy was not selected, preserve recent verified Gupy rows (>= cutoff).
    gupy_seen_cutoff = (
        today
        if (selected_set is None or "gupy" in selected_set)
        else cutoff
    )

    # The general refresh leaves max_jobs unset so every eligible row is exported.
    limit_clause = ""
    query_params = (
        cutoff, *failed_params, today, age_cutoff, *active_feed_params,
        *feed_sources, active_feed_cutoff(today),
        gupy_seen_cutoff, gupy_cutoff,
    )
    if max_jobs is not None:
        limit_clause = "LIMIT ?"
        query_params = (*query_params, int(max_jobs))
    rows = conn.execute(f"""
        SELECT source, title, company, area, seniority, work_model, city, state,
               country, market, salary_min, salary_max, salary_currency,
               published_date, first_seen_date, last_seen_date, expires_date,
               url, skills, dedupe_key, pcd, blind_selection, contract_types,
               source_status, source_type, source_publication_type
        FROM jobs
        WHERE (last_seen_date >= ?{failed_clause})
          AND NOT EXISTS (SELECT 1 FROM snapshot_suppressed_jobs AS suppressed
                          WHERE suppressed.job_uid = jobs.job_uid)
          {gupy_failed_clause}
          AND (expires_date IS NULL OR expires_date = '' OR expires_date >= ?)
          AND COALESCE(NULLIF(market, ''), 'Não informado') <> 'Não informado'
          AND (source <> 'greenhouse' OR market = 'BR')
          AND (
              COALESCE(NULLIF(published_date, ''), first_seen_date) >= ?
              {active_feed_clause}
          )
          AND (source NOT IN ({feed_placeholders})
               OR COALESCE(NULLIF(published_date, ''), first_seen_date) >= ?)
          AND (
              source <> 'gupy'
              OR (
                  last_seen_date >= ?
                  AND NULLIF(published_date, '') >= ?
                  AND (
                      (source_status = 'published'
                       AND source_publication_type = 'external')
                      OR
                      (source_status = 'public_search'
                       AND source_publication_type = 'candidate_mcp')
                  )
                  AND COALESCE(NULLIF(source_type, ''), '') <> ''
                  AND lower(source_type) <> 'vacancy_type_talent_pool'
                  AND lower(title) NOT LIKE '%banco de talentos%'
                  AND lower(title) NOT LIKE '%banco de talento%'
                  AND lower(title) NOT LIKE '%talent pool%'
              )
          )
        ORDER BY MAX(COALESCE(published_date,''), first_seen_date) DESC,
                 last_seen_date DESC
        {limit_clause}
    """, query_params).fetchall()
    rows = _canonicalize_snapshot_rows(rows)

    portal_sets = {}
    snapshot_source_counts = {}
    for row in rows:
        portal_sets.setdefault(row[19], set()).add(row[0])
        snapshot_source_counts[row[0]] = snapshot_source_counts.get(row[0], 0) + 1

    dictionaries = {name: [] for name in (
        "source", "company", "area", "seniority", "work_model", "market",
        "country", "currency"
    )}
    indexes = {name: {} for name in dictionaries}

    # Glassdoor is an optional enrichment. A malformed or unavailable cache
    # must never turn the vacancy export into a failed publication.
    glassdoor_index = glassdoor.build_snapshot_index(glassdoor_cache)

    def code(name, value):
        value = value or ""
        if value not in indexes[name]:
            indexes[name][value] = len(dictionaries[name])
            dictionaries[name].append(value)
        return indexes[name][value]

    columns = {name: [] for name in (
        "title", "src", "cmp", "area", "sen", "wm", "mk", "co", "city",
        "pub", "seen", "exp", "url", "np", "sk", "smin", "smax", "cur",
        "pcd", "blind", "ct", "status", "type", "publication_type"
    )}
    if glassdoor_cache is not None:
        columns.update({name: [] for name in ("gdr", "gdc", "gdu", "gdt", "gfr", "gfu", "gft")})
    for row in rows:
        (source, title, company, area, seniority, work_model, city, state, country,
         market, salary_min, salary_max, currency, published, first_seen, last_seen,
         expires, url, skills, duplicate, pcd, blind, contracts,
         source_status, source_type, source_publication_type) = row
        columns["title"].append(title or "")
        columns["src"].append(code("source", source))
        columns["cmp"].append(code("company", company))
        columns["area"].append(code("area", area))
        columns["sen"].append(code("seniority", seniority))
        columns["wm"].append(code("work_model", work_model))
        columns["mk"].append(code("market", market))
        columns["co"].append(code("country", country))
        columns["city"].append(city or state or "")
        columns["pub"].append(published or "")
        columns["seen"].append((last_seen or first_seen or "")[:10])
        columns["exp"].append((expires or "")[:10])
        columns["url"].append((url or "").replace("http://", "https://", 1))
        columns["np"].append(len(portal_sets.get(duplicate, {source})))
        columns["sk"].append(skills or "")
        columns["smin"].append(round(salary_min, 2) if salary_min else None)
        columns["smax"].append(round(salary_max, 2) if salary_max else None)
        columns["cur"].append(code("currency", currency))
        columns["pcd"].append(1 if pcd else 0)
        columns["blind"].append(1 if blind else 0)
        columns["ct"].append(contracts or "")
        columns["status"].append(source_status or "")
        columns["type"].append(source_type or "")
        columns["publication_type"].append(source_publication_type or "")
        if glassdoor_cache is not None:
            profile = glassdoor_index.get(glassdoor.company_key(company))
            columns["gdr"].append(profile.get("glassdoor_rating") if profile else None)
            columns["gdc"].append(
                profile.get("glassdoor_review_count") if profile else None
            )
            columns["gdu"].append(profile.get("glassdoor_url") if profile else None)
            columns["gdt"].append(
                profile.get("glassdoor_checked_at") if profile else None
            )
            columns["gfr"].append(
                profile.get("glassdoor_fallback_rating") if profile else None
            )
            columns["gfu"].append(profile.get("glassdoor_fallback_url") if profile else None)
            columns["gft"].append(
                profile.get("glassdoor_fallback_checked_at") if profile else None
            )

    try:
        collected_count = sum(max(0, int(value or 0)) for value in source_counts.values())
    except (TypeError, ValueError):
        collected_count = 0
    failed_source_job_count = sum(
        count for source, count in snapshot_source_counts.items() if source in failed
    )
    preserved_count = max(0, len(rows) - collected_count)

    payload = {
        "schema_version": 4,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_date": today,
        "fresh_days": fresh_days,
        "max_age_months": max_age_months,
        "max_age_days": effective_max_age_days,
        "publication_cutoff": age_cutoff,
        "count": len(rows),
        "collected_count": collected_count,
        "preserved_count": preserved_count,
        "failed_source_count": len(failed),
        "failed_source_job_count": failed_source_job_count,
        "total_base": conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
        "source_counts": dict(sorted(snapshot_source_counts.items())),
        "collected_source_counts": source_counts,
        "failed_sources": failed,
        "paused_sources": paused,
        "source_warning_after_hours": SOURCE_WARNING_AFTER_HOURS,
        "source_last_success_at": {
            source: item["last_success_at"]
            for source, item in health_snapshot.items()
            if item["last_success_at"]
        },
        "source_failure_started_at": {
            source: item["failure_started_at"]
            for source, item in health_snapshot.items()
            if item["failure_started_at"] and source not in paused_set
        },
        "companies": len({row[2] for row in rows if row[2]}),
        "pcd_count": sum(1 for row in rows if row[20]),
        "dict": dictionaries,
        "jobs": columns,
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    size_mb = len(text.encode("utf-8")) / 1_048_576
    if size_mb > max_raw_mb:
        raise RuntimeError(
            f"public snapshot is {size_mb:.1f} MB, above the {max_raw_mb} MB safety cap"
        )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    temporary = f"{out_path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, out_path)
    portal_payload.build_portal_payload(payload, os.path.dirname(os.path.abspath(out_path)))
    return len(rows), size_mb
