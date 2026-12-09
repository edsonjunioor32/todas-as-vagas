# -*- coding: utf-8 -*-
"""Extrai um índice compacto de requisitos sem publicar descrições completas."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import unicodedata


# Keep the raw fit index cap in one place.  The public catalogue has grown
# beyond the original 8 MB assumption, while the index remains metadata-only
# and contains no vacancy descriptions.  Other writers (the full pipeline
# and partial portal merge) reuse this same cap so they cannot disagree about
# whether a valid index is publishable.
DEFAULT_MAX_RAW_MB = 16.0

DEFAULT_TAXONOMY_PATH = Path(__file__).resolve().parents[1] / "docs" / "data" / "fit-taxonomy.json"
MIN_DESCRIPTION_CHARS = 120

MANDATORY_MARKERS = (
    "requisitos e qualificacoes", "requisitos", "qualificacoes", "requirements", "must have", "must-have",
    "voce precisa ter", "para se juntar", "esperamos que voce tenha", "o que buscamos", "perfil desejado",
    "requisitos obrigatorios", "obrigatorio",
)
PREFERRED_MARKERS = (
    "diferenciais", "diferencial", "sera um diferencial", "seria muito legal se tivesse", "desejavel",
    "desejaveis", "nice to have", "nice-to-have", "preferred", "seria um plus", "e um plus", "bonus",
)
INLINE_PREFERRED_MARKERS = frozenset({
    "sera um diferencial",
    "seria muito legal se tivesse",
    "seria um plus",
    "e um plus",
})
STOP_MARKERS = (
    "beneficios", "informacoes adicionais", "o que oferecemos", "what we offer", "benefits", "sobre a empresa", "about us",
)
MANDATORY_CUES = (
    "experiencia com", "experiencia em", "conhecimento em", "conhecimentos em", "dominio de", "vivencia com",
    "vivencia em", "familiaridade com", "proficiencia em", "experience with", "experience in", "knowledge of",
    "proficiency in", "required",
)
PREFERRED_CUES = ("diferencial", "desejavel", "nice to have", "preferred", "plus", "seria legal", "seria muito legal")
GENERIC_STOP = {
    "experiencia", "conhecimento", "conhecimentos", "dominio", "vivencia", "familiaridade", "boa", "bom", "forte",
    "capacidade", "habilidade", "perfil", "atuacao", "area", "sistemas", "sistema", "ferramentas", "ferramenta",
    "tecnologia", "tecnologias", "processos", "processo", "ambiente", "ambientes", "clientes", "cliente", "time",
    "equipe", "dados", "aplicacoes", "solucoes", "gestao", "suporte", "desenvolvimento", "trabalho", "uso", "nivel",
    "leitura", "interpretacao", "analise",
}

_WS_RE = re.compile(r"\s+")
_SENTENCE_END_RE = re.compile(r"[.!?;]")
_WORD_RE = re.compile(r"[a-z0-9+#./-]+")
_SPECIAL_RE = re.compile(r"[+#./0-9]")
_UNKNOWN_RE = re.compile(
    r"(?:experi[eê]ncia|conhecimento(?:s)?|dom[ií]nio|viv[eê]ncia|familiaridade|profici[eê]ncia)"
    r"\s+(?:com|em|de)\s+([^.;:\n]{2,170})",
    re.I,
)
_SPLIT_PARTS_RE = re.compile(r"\s*(?:,|;|\be\b|\band\b|\bou\b|\bor\b)\s*", re.I)
_PREFIX_NOISE_RE = re.compile(
    r"^(?:bons?|boas?|forte|s[oó]lidos?|avançad[oa]s?|b[aá]sic[oa]s?)\s+",
    re.I,
)

_COMPILED_TAXONOMY_CACHE: dict[tuple[int, int], dict] = {}


def normalize(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).replace("–", "-").replace("—", "-")
    return _WS_RE.sub(" ", text).strip()


@lru_cache(maxsize=4096)
def _compiled_pattern(norm_token: str) -> re.Pattern:
    left = r"(?<![a-z0-9/])" if norm_token == "sql" else r"(?<![a-z0-9])"
    return re.compile(rf"{left}{re.escape(norm_token)}(?![a-z0-9])")


def _pattern(token: str) -> re.Pattern:
    return _compiled_pattern(normalize(token))


def _contains_normalized(norm_text: str, norm_alias: str) -> bool:
    if not norm_alias or norm_alias not in norm_text:
        return False
    return bool(_compiled_pattern(norm_alias).search(norm_text))


def _contains(text: str, alias: str) -> bool:
    return _contains_normalized(normalize(text), normalize(alias))


_NORM_MANDATORY_MARKERS = tuple(normalize(x) for x in MANDATORY_MARKERS)
_NORM_PREFERRED_MARKERS = tuple(normalize(x) for x in PREFERRED_MARKERS)
_NORM_STOP_MARKERS = tuple(normalize(x) for x in STOP_MARKERS)
_NORM_MANDATORY_CUES = tuple(normalize(x) for x in MANDATORY_CUES)
_NORM_PREFERRED_CUES = tuple(normalize(x) for x in PREFERRED_CUES)

_MANDATORY_MARKER_PAIRS = tuple((m, _compiled_pattern(m)) for m in _NORM_MANDATORY_MARKERS)
_PREFERRED_MARKER_PAIRS = tuple((m, _compiled_pattern(m)) for m in _NORM_PREFERRED_MARKERS)
_STOP_MARKER_PAIRS = tuple((m, _compiled_pattern(m)) for m in _NORM_STOP_MARKERS)


def _compile_taxonomy(taxonomy: dict) -> dict:
    entries = taxonomy.get("entries") or []
    cache_key = (id(taxonomy), len(entries))
    cached = _COMPILED_TAXONOMY_CACHE.get(cache_key)
    if cached is not None and cached["source"] is entries:
        return cached
    compiled_entries = []
    all_alias_patterns: list[str] = []
    for entry in entries:
        label = entry.get("label") or entry.get("id")
        kind = entry.get("kind") or ""
        alias_pairs = []
        for raw_alias in entry.get("aliases") or []:
            norm_alias = normalize(raw_alias)
            if not norm_alias:
                continue
            pat = _compiled_pattern(norm_alias)
            alias_pairs.append((norm_alias, pat))
            all_alias_patterns.append(pat.pattern)
        compiled_entries.append((label, kind, tuple(alias_pairs)))
    combined_alias_re = (
        re.compile("|".join(all_alias_patterns))
        if all_alias_patterns
        else None
    )
    compiled = {
        "source": entries,
        "entries": tuple(compiled_entries),
        "all_aliases_re": combined_alias_re,
    }
    if len(_COMPILED_TAXONOMY_CACHE) >= 16:
        _COMPILED_TAXONOMY_CACHE.clear()
    _COMPILED_TAXONOMY_CACHE[cache_key] = compiled
    return compiled


def load_taxonomy(path=None) -> dict:
    target = Path(path) if path else DEFAULT_TAXONOMY_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if int(data.get("schema_version") or 0) != 1 or not isinstance(data.get("entries"), list):
        raise ValueError("fit taxonomy schema inválido")
    return data


def _first_marker_compiled(text: str, pairs, start=0):
    best = None
    for norm_marker, pat in pairs:
        if norm_marker not in text:
            continue
        match = pat.search(text, start)
        if match:
            item = (match.start(), match.end(), norm_marker)
            if best is None or item[0] < best[0]:
                best = item
    return best


def _first_marker(text: str, markers, start=0):
    pairs = tuple((m, _compiled_pattern(m)) for m in (normalize(x) for x in markers))
    found = _first_marker_compiled(text, pairs, start=start)
    return (found[0], found[1]) if found else None


def split_sections(description: str, *, normalized_text: str | None = None) -> dict:
    text = normalized_text if normalized_text is not None else normalize(description)
    mandatory_pos = _first_marker_compiled(text, _MANDATORY_MARKER_PAIRS)
    preferred_pos = _first_marker_compiled(text, _PREFERRED_MARKER_PAIRS)
    stop_positions = []
    for norm_marker, pat in _STOP_MARKER_PAIRS:
        if norm_marker not in text:
            continue
        match = pat.search(text)
        if match:
            stop_positions.append(match.start())
    mandatory_range = preferred_range = None
    if mandatory_pos:
        ends = [x for x in stop_positions if x > mandatory_pos[1]]
        if preferred_pos and preferred_pos[0] > mandatory_pos[1]:
            ends.append(preferred_pos[0])
        mandatory_range = (mandatory_pos[1], min(ends) if ends else len(text))
    if preferred_pos:
        ends = [x for x in stop_positions if x > preferred_pos[1]]
        preferred_range = (preferred_pos[1], min(ends) if ends else len(text))
    return {
        "all": text,
        "mandatory_range": mandatory_range,
        "preferred_range": preferred_range,
        "preferred_marker_start": preferred_pos[0] if preferred_pos else None,
        "preferred_marker_inline": bool(
            preferred_pos and preferred_pos[2] in INLINE_PREFERRED_MARKERS
        ),
        "has_mandatory_section": bool(mandatory_pos),
    }


def _context_kind_normalized(norm_before: str) -> str:
    preferred_section = max((norm_before.rfind(x) for x in _NORM_PREFERRED_MARKERS), default=-1)
    mandatory_section = max((norm_before.rfind(x) for x in _NORM_MANDATORY_MARKERS), default=-1)
    if preferred_section > mandatory_section and preferred_section >= 0:
        return "preferred"
    if mandatory_section >= 0:
        return "mandatory"
    preferred_cue = max((norm_before.rfind(x) for x in _NORM_PREFERRED_CUES), default=-1)
    mandatory_cue = max((norm_before.rfind(x) for x in _NORM_MANDATORY_CUES), default=-1)
    if preferred_cue > mandatory_cue and preferred_cue >= 0:
        return "preferred"
    return "mandatory" if mandatory_cue >= 0 else "context"


def _context_kind(text: str, position: int, *, already_normalized: bool = False) -> str:
    window = text[max(0, position - 520):position]
    before = window if already_normalized else normalize(window)
    return _context_kind_normalized(before)


def _classify_compiled_entry(
    entry_kind: str,
    alias_pairs: tuple,
    sections: dict,
    skills_norm: str,
) -> str:
    all_text = sections["all"]
    if entry_kind == "manual":
        for norm_alias, pat in alias_pairs:
            if norm_alias in all_text and pat.search(all_text):
                return "manual"
        return ""
    mr = sections.get("mandatory_range")
    pr = sections.get("preferred_range")
    marker = sections.get("preferred_marker_start")
    inline_preferred = sections.get("preferred_marker_inline", False)
    has_preferred = False
    has_context = False
    for norm_alias, pat in alias_pairs:
        if norm_alias not in all_text:
            continue
        for match in pat.finditer(all_text):
            pos = match.start()
            if pr and pr[0] <= pos < pr[1]:
                has_preferred = True
            elif mr and mr[0] <= pos < mr[1]:
                if inline_preferred and marker and pos < marker:
                    tail = all_text[match.end():marker]
                    if tail and len(tail) <= 120 and not _SENTENCE_END_RE.search(tail):
                        has_preferred = True
                        continue
                return "mandatory"
            else:
                kind = _context_kind(all_text, pos, already_normalized=True)
                if kind == "mandatory":
                    return "mandatory"
                if kind == "preferred":
                    has_preferred = True
                else:
                    has_context = True
    if has_preferred:
        return "preferred"
    if skills_norm:
        for norm_alias, pat in alias_pairs:
            if norm_alias in skills_norm and pat.search(skills_norm):
                return "mandatory"
    return "context" if has_context else ""


def _classify_entry(entry: dict, sections: dict, skills_text: str) -> str:
    alias_pairs = tuple(
        (norm_alias, _compiled_pattern(norm_alias))
        for raw in (entry.get("aliases") or [])
        if (norm_alias := normalize(raw))
    )
    return _classify_compiled_entry(
        entry.get("kind") or "",
        alias_pairs,
        sections,
        normalize(skills_text),
    )


def _meaningful(fragment: str) -> bool:
    clean = normalize(fragment).strip(" -:/()")
    if not 2 <= len(clean) <= 72:
        return False
    words = _WORD_RE.findall(clean)
    informative = [word for word in words if word not in GENERIC_STOP and len(word) > 1]
    if not informative or len(words) > 7:
        return False
    return len(words) < 5 or any(_SPECIAL_RE.search(word) for word in words)


def _unknown_fragments(description: str, taxonomy: dict, compiled: dict | None = None):
    compiled = compiled or _compile_taxonomy(taxonomy)
    all_aliases_re = compiled["all_aliases_re"]
    found = []
    seen_norm = set()
    for match in _UNKNOWN_RE.finditer(description or ""):
        kind = _context_kind(description, match.start())
        kind = "mandatory" if kind == "context" else kind
        for part in _SPLIT_PARTS_RE.split(match.group(1)):
            part = _PREFIX_NOISE_RE.sub("", part.strip()).strip(" -:/()")
            if not _meaningful(part):
                continue
            part_norm = normalize(part)
            if part_norm in seen_norm:
                continue
            if all_aliases_re is not None and all_aliases_re.search(part_norm):
                continue
            seen_norm.add(part_norm)
            found.append((part[:72], kind))
        if len(found) >= 10:
            break
    return found


def extract_requirements(
    job: dict,
    taxonomy: dict | None = None,
    *,
    normalized_description: str | None = None,
) -> dict:
    taxonomy = taxonomy or load_taxonomy()
    compiled = _compile_taxonomy(taxonomy)
    description = str(job.get("description") or "")
    skills = job.get("skills") or []
    skills_text = " ".join(str(x) for x in skills) if isinstance(skills, (list, tuple, set)) else str(skills)
    skills_norm = normalize(skills_text) if skills_text else ""
    sections = split_sections(description, normalized_text=normalized_description)
    groups = {"mandatory": [], "preferred": [], "context": [], "manual": []}
    seen_groups = {k: set() for k in groups}
    for label, entry_kind, alias_pairs in compiled["entries"]:
        if not label or not alias_pairs:
            continue
        kind = _classify_compiled_entry(entry_kind, alias_pairs, sections, skills_norm)
        if kind and label not in seen_groups[kind]:
            seen_groups[kind].add(label)
            groups[kind].append(label)
    for label, kind in _unknown_fragments(description, taxonomy, compiled=compiled):
        if label not in seen_groups[kind]:
            seen_groups[kind].add(label)
            groups[kind].append(label)
    mandatory = {normalize(x) for x in groups["mandatory"]}
    groups["preferred"] = [x for x in groups["preferred"] if normalize(x) not in mandatory]
    known = mandatory | {normalize(x) for x in groups["preferred"]}
    groups["context"] = [x for x in groups["context"] if normalize(x) not in known]
    if "PL/SQL" in groups["mandatory"] and "SQL" in groups["mandatory"]:
        without_plsql = sections["all"].replace("pl/sql", "").replace("plsql", "")
        if not _contains_normalized(without_plsql, "sql"):
            groups["mandatory"].remove("SQL")
    groups["mandatory"] = groups["mandatory"][:18]
    groups["preferred"] = groups["preferred"][:12]
    groups["context"] = groups["context"][:10]
    groups["manual"] = groups["manual"][:6]
    extracted = sum(len(groups[k]) for k in ("mandatory", "preferred", "context"))
    if sections["has_mandatory_section"] and len(groups["mandatory"]) >= 3:
        confidence = 95
    elif sections["has_mandatory_section"] and extracted >= 2:
        confidence = 85
    elif skills_norm and extracted >= 2:
        confidence = 75
    elif extracted >= 3:
        confidence = 65
    elif extracted:
        confidence = 45
    else:
        confidence = 20
    return {**groups, "confidence": confidence}


def export_fit_index(rows, out_path, taxonomy_path=None, max_raw_mb=DEFAULT_MAX_RAW_MB):
    taxonomy = load_taxonomy(taxonomy_path)
    _compile_taxonomy(taxonomy)
    terms, term_index, jobs = [], {}, {}

    def code(label):
        key = normalize(label)
        if key not in term_index:
            term_index[key] = len(terms)
            terms.append(label)
        return term_index[key]

    for job in rows:
        url = str(job.get("url") or "").strip().replace("http://", "https://", 1)
        if not url:
            continue
        norm_desc = normalize(job.get("description") or "")
        if len(norm_desc) < MIN_DESCRIPTION_CHARS:
            continue
        result = extract_requirements(job, taxonomy, normalized_description=norm_desc)
        if not any(result[name] for name in ("mandatory", "preferred", "context", "manual")):
            continue
        jobs[url] = {
            "m": [code(x) for x in result["mandatory"]],
            "p": [code(x) for x in result["preferred"]],
            "c": [code(x) for x in result["context"]],
            "x": [code(x) for x in result["manual"]],
            "q": result["confidence"],
        }
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(jobs),
        "terms": terms,
        "jobs": jobs,
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    size_mb = len(text.encode("utf-8")) / 1_048_576
    if size_mb > max_raw_mb:
        raise RuntimeError(f"fit index is {size_mb:.1f} MB, above the {max_raw_mb:.1f} MB safety cap")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(out.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, out)
    return len(jobs), size_mb