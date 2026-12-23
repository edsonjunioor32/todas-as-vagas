# -*- coding: utf-8 -*-
"""Send newly published public vacancies to a Telegram chat.

The script compares the generated public snapshot with the version stored at
HEAD before the pipeline writes its new files. It deliberately uses only the
public fields already exported for the website.
"""
import argparse
from datetime import datetime, timezone
import html
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "docs" / "data" / "vagas.json"
SNAPSHOT_RELATIVE = SNAPSHOT.relative_to(ROOT)
PORTAL_URL = "https://edsonjunioor32.github.io/todas-as-vagas/"
SNAPSHOT_REF_PATH = os.environ.get("SNAPSHOT_REF_PATH", str(SNAPSHOT_RELATIVE))
SOURCE_LABELS = {
    "inhire": "InHire",
    "empregare": "Empregare",
    "gupy": "Gupy",
    "solides": "Sólides",
    "petlove": "Petlove",
    "economart": "Economart",
    "savegnago": "Grupo Savegnago",
    "grupoluck": "Grupo Luck",
    "grupokoch": "Grupo Koch",
    "atakarejo": "Atakarejo",
    "bravante": "Grupo Bravante",
    "supermercadosvianense": "Supermercados Vianense",
    "recibom": "Recibom",
    "vagasdiaadia": "Atacadão Dia a Dia",
    "grupovanguarda": "Grupo Vanguarda",
    "tirol": "Laticínios Tirol",
    "novomateus": "Novo Mateus",
    "insi": "Insi",
    "tagguirh": "Taggui RH",
    "geekhunter": "GeekHunter",
    "stone": "Stone",
    "ifood": "iFood",
    "picpay": "PicPay",
    "bancooriginal": "Banco Original",
    "braskem": "Braskem",
    "gmfinancial": "GM Financial",
    "dell": "Dell Technologies",
    "arcelormittal": "ArcelorMittal",
    "grupomateus": "Grupo Mateus",
    "autozone": "AutoZone",
    "nov": "NOV",
    "arcorbrasil": "Arcor Brasil",
    "magalu": "Magalu",
    "pacaembu": "Pacaembu",
    "grupoedsonqueiroz": "Grupo Edson Queiroz",
    "sherwinwilliams": "Sherwin-Williams",
    "cyncly": "Cyncly",
    "ulsolutions": "UL Solutions",
    "americantowerbrazil": "American Tower Brazil",
    "ihg": "IHG",
    "hoya": "Hoya",
    "convergint": "Convergint",
    "bancobmg": "Banco Bmg / help! (CB Fácil)",
    "elerarenovaveis": "Elera Renováveis",
    "coca-colafemsa": "Coca-Cola FEMSA",
    "arcadis": "Arcadis",
    "softtek": "Softtek",
    "johndeere": "John Deere",
    "fortive": "Fortive",
    "astrazeneca": "AstraZeneca",
    "eaton": "Eaton",
    "corteva": "Corteva Agriscience",
    "lgcns": "LG CNS",
    "dsm": "DSM",
    "microsoft": "Microsoft",
    "autodesk": "Autodesk",
    "bcg": "BCG",
    "faurecia": "Faurecia",
    "bostonscientific": "Boston Scientific",
    "ericsson": "Ericsson",
    "morganstanley": "Morgan Stanley",
    "paypal": "PayPal",
    "amdocs": "Amdocs",
    "britishcouncil": "British Council",
    "infineon": "Infineon",
    "nvidia": "NVIDIA",
    "g-mining-services": "G Mining Services",
    "onerpm": "ONErpm",
    "perle": "Perle",
    "quartile": "Quartile",
    "accommodations-plus-international": "Accommodations Plus International",
    "latitudesh": "Latitude.sh",
    "eurasia-group": "Eurasia Group",
    "oneclick-code": "OneClick Code",
    "selfpublishingcom": "selfpublishing.com",
    "terradot": "Terradot",
    "hilbert": "Hilbert",
    "must-university": "MUST University",
    "commandlink": "CommandLink",
    "onfleet": "Onfleet",
    "sunco-lighting": "SUNCO",
    "caliza": "Caliza Financial Technologies",
    "wingz": "Wingz",
    "argyle": "Argyle",
    "rallyware": "Rallyware",
    "well-done-chemical": "Well Done Chemical",
    "ip-house": "IP House",
    "brcondos": "BRCondos",
    "inevent": "InEvent",
    "cheesecakelabs": "Cheesecake Labs",
    "allianceit": "AllianceIT",
    "zeitview": "Zeitview",
    "vida-shoes": "Vida Shoes International",
    "edclub": "EDCLUB",
    "pandape": "Pandapé",
    "themuse": "The Muse",
    "remotive": "Remotive",
    "jobicy": "Jobicy",
    "remoteok": "Remote OK",
    "himalayas": "Himalayas",
    "workingnomads": "Working Nomads",
    "arbeitnow": "Arbeitnow",
    "weworkremotely": "We Work Remotely",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "github": "GitHub",
    "Nerdin": "Nerdin",
    "abler": "Abler",
    "precisionrh": "Precision RH",
    "infojobs": "InfoJobs",
    "positivosmais": "Positivo S+",
    "recrutei": "Recrutei",
    "accenture": "Accenture",
    "ey": "EY",
    "sonda": "SONDA",
    "bradesco": "Bradesco",
    "cloudwalk": "CloudWalk",
    "mercadolivre": "Mercado Livre",
    "nestle": "Nestlé",
    "digisystem": "Digisystem",
    "totvs": "TOTVS",
    "wise": "Wise",
    "fiserv": "Fiserv",
    "metalfrio": "Metalfrio",
    "experian": "Experian",
    "vale": "Vale",
    "providerit": "Provider IT",
    "inlog": "Inlog",
    "revolut": "Revolut",
    "jobii": "Jobii",
}
TI_RE = re.compile(
    r"\b(?:ti|tecnologia|software|sistemas?|suporte|desenvolv|devops|"
    r"dados?|analista de dados|engenheir|programa[cç]|infraestrutura|"
    r"cloud|seguran[cç]a|produto digital|qa|testes?|api|sre)\b",
    re.I,
)


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _snapshot_from_ref(ref):
    paths = [SNAPSHOT_REF_PATH, str(SNAPSHOT_RELATIVE), "data/vagas.json"]
    for path in dict.fromkeys(paths):
        try:
            raw = subprocess.check_output(
                ["git", "show", f"{ref}:{path}"],
                cwd=ROOT,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            return json.loads(raw)
        except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
            continue
    return {"count": 0, "jobs": {}, "dict": {}}


def _head_snapshot():
    try:
        return _load(SNAPSHOT)
    except (OSError, json.JSONDecodeError):
        return {"count": 0, "jobs": {}, "dict": {}}


def _resolve_state_path(value):
    if not value:
        return None
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _load_state(path):
    if not path or not path.exists():
        return None
    try:
        data = _load(path)
    except (OSError, json.JSONDecodeError):
        return None
    keys = data.get("notified_keys")
    if not isinstance(keys, list):
        return None
    return {str(key) for key in keys}


def _current_keys(rows):
    return {str(row["key"]) for row in rows if row.get("key")}


def _retained_state_keys(current_rows, keys):
    return set(keys) & _current_keys(current_rows)


def _write_state(path, keys, snapshot):
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "snapshot_generated_at": snapshot.get("generated_at", ""),
        "notified_keys": sorted(keys),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _value(snapshot, name, index, dictionary=None):
    values = snapshot.get("jobs", {}).get(name, [])
    value = values[index] if index < len(values) else ""
    if dictionary:
        entries = snapshot.get("dict", {}).get(dictionary, [])
        return entries[value] if isinstance(value, int) and value < len(entries) else ""
    return value or ""


def _source_label(value):
    return SOURCE_LABELS.get(value, str(value or "Portal não informado"))


def _workplace_label(value):
    key = str(value or "").casefold().strip()
    if key in {"remote", "remoto", "remota"}:
        return "Remoto"
    if key in {"hybrid", "hibrido", "híbrido"}:
        return "Híbrido"
    if key in {"on-site", "onsite", "presencial"}:
        return "Presencial"
    return "Não informada"


def _market_label(value):
    return {
        "BR": "Brasil",
        "Global remote": "Global remoto",
        "Global": "Global",
    }.get(str(value or ""), str(value or "Não informado"))


def _contract_label(value):
    return "CNPJ" if str(value or "").casefold().strip() == "pj" else str(value or "")


def _contract_types(value):
    contracts = [_contract_label(part.strip()) for part in str(value or "").split(" · ") if part.strip()]
    return " · ".join(contracts) or "Não informado"


def _date_label(value):
    text = str(value or "")
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if not match:
        return "Não informada"
    year, month, day = match.groups()
    return f"{day}/{month}/{year}"


def _rows(snapshot):
    count = int(snapshot.get("count") or 0)
    rows = []
    for index in range(count):
        url = _value(snapshot, "url", index)
        if not url:
            continue
        title = _value(snapshot, "title", index)
        area = _value(snapshot, "area", index, "area")
        skills = _value(snapshot, "sk", index)
        work_model = _value(snapshot, "wm", index, "work_model")
        source = _value(snapshot, "src", index, "source")
        category = area or "Outros"
        seniority = _value(snapshot, "sen", index, "seniority") or "Não informado"
        market = _value(snapshot, "mk", index, "market")
        country = _value(snapshot, "co", index, "country")
        location = _value(snapshot, "city", index) or country or "Local não informado"
        contract_types = _contract_types(_value(snapshot, "ct", index))
        try:
            portals = max(1, int(_value(snapshot, "np", index) or 1))
        except (TypeError, ValueError):
            portals = 1
        remote = _workplace_label(work_model) == "Remoto"
        is_ti = bool(TI_RE.search(" ".join(map(str, (title, area, skills)))))
        rows.append({
            "key": f"{source}:{url}",
            "title": title,
            "company": _value(snapshot, "cmp", index, "company"),
            "source": source,
            "source_label": _source_label(source),
            "url": url,
            "work_model": work_model,
            "workplace_label": _workplace_label(work_model),
            "city": location,
            "category": category,
            "seniority": seniority,
            "market_label": _market_label(market),
            "contract_types": contract_types,
            "published_label": _date_label(_value(snapshot, "pub", index)),
            "pcd": bool(_value(snapshot, "pcd", index)),
            "portals": portals,
            "published": _value(snapshot, "pub", index),
            "remote": remote,
            "ti": is_ti,
        })
    return rows


def _new_rows(current, previous):
    known = {row["key"] for row in _rows(previous)}
    return _unnotified_rows(current, known)


def _unnotified_rows(current, known):
    rows = [row for row in _rows(current) if row["key"] not in known]
    # First remote TI, then the remaining TI, then remote, then all other jobs.
    return sorted(rows, key=lambda row: (
        0 if row["remote"] and row["ti"] else 1 if row["ti"] else 2 if row["remote"] else 3,
        row["published"],
        row["title"].casefold(),
    ))


def _text(rows, page, pages):
    quantity = "vaga" if len(rows) == 1 else "vagas"
    new_word = "nova" if len(rows) == 1 else "novas"
    lines = [
        f"🔔 <b>{len(rows)} {new_word} {quantity}</b> — lote {page}/{pages}",
        "",
    ]
    for index, row in enumerate(rows):
        if index:
            lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", ""])
        title = html.escape(str(row["title"] or "Vaga"))
        portal = html.escape(str(row.get("source_label") or _source_label(row.get("source"))))
        company = html.escape(str(row.get("company") or "Empresa não informada"))
        category = html.escape(str(row.get("category") or "Outros"))
        pcd = "Sim" if row.get("pcd") else "Não"
        url = html.escape(str(row["url"]), quote=True)
        lines.append(
            f"• <b>Cargo:</b> <a href=\"{url}\"><b>{title}</b></a>\n"
            f"  <b>Portal:</b> {portal}\n"
            f"  <b>Empresa:</b> {company}\n"
            f"  <b>PCD:</b> {pcd}\n"
            f"  <b>Área de atuação:</b> {category}"
        )
    lines.extend([
        "",
        f'Não encontrou o que queria? <a href="{PORTAL_URL}">Acesse o portal Todas as Vagas</a>',
    ])
    return "\n".join(lines)


def _groups(rows, max_rows=10, max_chars=3700):
    """Keep Telegram messages under its 4096-character limit."""
    groups, current = [], []
    for row in rows:
        candidate = current + [row]
        if current and (len(candidate) > max_rows or len(_text(candidate, 1, 1)) > max_chars):
            groups.append(current)
            current = [row]
        else:
            current = candidate
    if current:
        groups.append(current)
    return groups


MAX_RETRY_AFTER_SECONDS = 60
_BOT_TOKEN_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


def _sanitize_error(text, token=""):
    cleaned = str(text or "")
    if token:
        cleaned = cleaned.replace(f"bot{token}", "bot[redacted]").replace(token, "[redacted]")
    return _BOT_TOKEN_RE.sub("bot[redacted]", cleaned)


def _retry_sleep_seconds(retry_after):
    try:
        delay = int(retry_after)
    except (TypeError, ValueError):
        return 1
    return min(MAX_RETRY_AFTER_SECONDS, max(1, delay))


def _send(token, chat_id, message):
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
    )

    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                data = {}
            retry_after = data.get("parameters", {}).get("retry_after")
            if error.code == 429 and retry_after and attempt < 3:
                time.sleep(_retry_sleep_seconds(retry_after))
                continue
            safe_body = _sanitize_error(body, token)
            raise RuntimeError(f"Telegram request failed ({error.code}): {safe_body}") from error
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            safe_error = _sanitize_error(error, token)
            raise RuntimeError(f"Telegram request failed: {safe_error}") from error

        if data.get("ok"):
            return
        retry_after = data.get("parameters", {}).get("retry_after")
        if data.get("error_code") == 429 and retry_after and attempt < 3:
            time.sleep(_retry_sleep_seconds(retry_after))
            continue
        safe_desc = _sanitize_error(data.get("description", "unknown error"), token)
        raise RuntimeError(f"Telegram rejected the message: {safe_desc}")

    raise RuntimeError("Telegram rate limit persisted after retries.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--previous-ref",
        default="",
        help="Git ref containing the previous public snapshot when state is not initialized",
    )
    parser.add_argument(
        "--state-file",
        default="",
        help="Repository-relative JSON file used to avoid sending the same vacancy twice",
    )
    parser.add_argument(
        "--resend-from-ref",
        default="",
        help="Explicitly resend the vacancies added after this ref, ignoring the notification state",
    )
    parser.add_argument(
        "--test-url",
        default="",
        help="Send one test message for the vacancy with this URL without changing notification state",
    )
    args = parser.parse_args()

    current = _load(SNAPSHOT)
    state_path = _resolve_state_path(args.state_file) if args.state_file else None

    if args.test_url:
        test_rows = [row for row in _rows(current) if row["url"] == args.test_url]
        if not test_rows:
            raise SystemExit(f"Vaga de teste não encontrada: {args.test_url}")
        message = _text(test_rows[:1], 1, 1)
        print("Telegram: 1 vaga de teste preparada.")
        if args.dry_run:
            print(message)
            return
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("Telegram não configurado: faltam TELEGRAM_BOT_TOKEN e/ou TELEGRAM_CHAT_ID.")
            return
        _send(token, chat_id, message)
        print("Telegram: 1 vaga de teste enviada.")
        return

    state_keys = _load_state(state_path)
    if args.resend_from_ref:
        previous = _snapshot_from_ref(args.resend_from_ref)
        known_keys = {row["key"] for row in _rows(previous)}
    elif state_keys is None:
        previous = _snapshot_from_ref(args.previous_ref) if args.previous_ref else _head_snapshot()
        known_keys = {row["key"] for row in _rows(previous)}
    else:
        known_keys = state_keys

    current_rows = _rows(current)
    current_keys = _current_keys(current_rows)
    rows = _unnotified_rows(current, known_keys)
    print(f"Telegram: {len(rows)} vagas novas detectadas.")
    if not rows:
        if state_path and not args.dry_run:
            _write_state(state_path, current_keys, current)
        return

    groups = _groups(rows)
    if args.dry_run:
        print(f"Dry-run: seriam enviados {len(groups)} grupos.")
        return

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram não configurado: faltam TELEGRAM_BOT_TOKEN e/ou TELEGRAM_CHAT_ID.")
        return

    notified_keys = _retained_state_keys(current_rows, known_keys)
    for index, group in enumerate(groups, start=1):
        _send(token, chat_id, _text(group, index, len(groups)))
        notified_keys.update(row["key"] for row in group)
        # Persist after each successful group so a later retry can resume
        # without repeating groups already accepted by Telegram.
        _write_state(state_path, notified_keys, current)
    if state_path:
        _write_state(state_path, current_keys, current)
    print(f"Telegram: {len(groups)} grupo(s) enviado(s).")


if __name__ == "__main__":
    main()
