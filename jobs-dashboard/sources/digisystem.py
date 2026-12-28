# -*- coding: utf-8 -*-
"""Digisystem vacancies published through Recrutei.

Enumeration used to read the ``empregos.recrutei.com.br`` sitemap and then
each vacancy page; that host went down on 2026-12-28 (HTTP 502 on dynamic
routes) and took this source with it.  The vacancies now come from the same
public Recrutei JSON API the career page uses
(``POST /api/v2/vacancies/per-departments/digisystem``, one response with
every vacancy; see ``recrutei.py``).  The numeric vacancy id is identical
to the historical one, so ``native_id`` and ``source`` are unchanged.

The listing API has no description, skills or publication/expiry dates, so
those fields stay empty; levels are still read from the title and the PCD
flag, regime, work model, location and disclosed salary come from the API.
"""
import re

from .recrutei import _empty_stats, fetch_tenant_items, normalize_item

TENANT = "digisystem"
LEVEL_RE = re.compile(r"\b(j[uú]nior|pleno|s[eê]nior|especialista|trainee)\b", re.I)

LAST_LOCATION_STATS = {}


def _levels(title):
    return list(dict.fromkeys(
        match.group(1).title() for match in LEVEL_RE.finditer(title or "")
    ))


def fetch():
    global LAST_LOCATION_STATS
    stats = _empty_stats()
    rows = {}
    for item in fetch_tenant_items(TENANT):
        row = normalize_item(
            "digisystem",
            TENANT,
            "Digisystem",
            item,
            stats,
            native_id=str(item.get("id")),
            categories=["Tecnologia", "Digisystem"],
            levels=_levels(str(item.get("title") or "")),
        )
        if row:
            rows[row["native_id"]] = row
    LAST_LOCATION_STATS = dict(stats)
    if stats["discarded_foreign_location"] or stats["unrecognized_location"]:
        print(
            "[digisystem] localização: "
            f"{stats['discarded_foreign_location']} estrangeira explícita "
            f"descartada, {stats['unrecognized_location']} desconhecida mantida"
        )
    if not rows:
        raise RuntimeError("Recrutei API returned no Digisystem vacancies")
    return sorted(rows.values(), key=lambda row: row["native_id"], reverse=True)
