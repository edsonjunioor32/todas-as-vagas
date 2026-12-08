#!/usr/bin/env python3
"""
Publica a edição especial semanal 'As Melhores Vagas da Semana' no LinkedIn via Make.com.
Curadoria de elite com as melhores vagas executivas, de liderança e alta senioridade da semana (100% Remotas e Híbridas).
Alinhado ao banner: Oportunidades executivas e de liderança selecionadas para acelerar sua carreira.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
import linkedin_api
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo("America/Sao_Paulo")
DEFAULT_SNAPSHOT_URL = "https://edsonjunioor32.github.io/todas-as-vagas/data/vagas.json"
# O webhook do Make é um segredo: o repositório é público e quem tiver a URL
# consegue publicar no LinkedIn. Não há valor padrão embutido no código.
WEBHOOK_ENV_VAR = "MAKE_LINKEDIN_WEBHOOK_URL"
MISSING_WEBHOOK_EXIT_CODE = 2
DEFAULT_BANNER_URL = "https://raw.githubusercontent.com/edsonjunioor32/todas-as-vagas/main/docs/assets/img/banner_linkedin_semanal.jpg"
WHATSAPP_CHANNEL = "https://whatsapp.com/channel/0029Vb8RtiHEquiKyIFpqw1s"
MAX_POST_CHARS = 3000
TARGET_CHARS = 2800

STATE_PATH = Path("docs/data/linkedin_digest_state.json")


def resolve_webhook_url(cli_value: str | None = None, env: Mapping[str, str] | None = None) -> str | None:
    """Retorna a URL do webhook vinda de --webhook-url ou de MAKE_LINKEDIN_WEBHOOK_URL.

    O argumento da linha de comando tem precedência; valores vazios ou só com
    espaços contam como ausentes. Retorna None quando nenhum dos dois existe.
    """
    env = os.environ if env is None else env
    for candidate in (cli_value, env.get(WEBHOOK_ENV_VAR)):
        if candidate and candidate.strip():
            return candidate.strip()
    return None


def report_missing_webhook() -> int:
    """Explica a configuração ausente no stderr e devolve o código de saída."""
    print(
        f"Erro: webhook do Make não configurado. Defina o secret {WEBHOOK_ENV_VAR} no repositório "
        "(ou a variável de ambiente de mesmo nome) ou informe --webhook-url. "
        "Para apenas simular o post sem webhook, use --dry-run.",
        file=sys.stderr,
    )
    return MISSING_WEBHOOK_EXIT_CODE

# Portais confiáveis do ecossistema brasileiro
VALID_BRAZIL_DOMAINS = [
    "gupy.io", "inhire.app", "geekhunter.com.br", "geekhunter.com",
    "infojobs.com.br", "vagas.com.br", "solides.com.br", "abler.com.br",
    "quickin.io", "trampos.co", "compleo.com.br", "rhgestor.com.br"
]

# Setores e funções corporativas de alta demanda diária
HIGH_DEMAND_KEYWORDS = [
    "desenvolvedor", "developer", "software", "frontend", "backend", "full stack",
    "dados", "data", "produto", "product", "ux", "ui", "segurança", "security",
    "sdr", "inside sales", "devops", "cloud", "qa", "teste de software", "arquiteto",
    "engenheiro", "analista"
]

# Palavras-chave de Liderança, Executivas e Alta Senioridade ("As melhores da semana mesmo")
LEADERSHIP_KEYWORDS = [
    "head of", "head de", "diretor", "diretora", "director", "gerente", "manager",
    "tech lead", "team lead", "staff engineer", "principal engineer", "staff", "principal",
    "arquiteto", "architect", "coordenador", "coordenadora", "cto", "cpo", "cio", "cfo", "cro"
]

SPECIALIST_KEYWORDS = [
    "especialista", "specialist", "senior", "sênior", "sr", "líder técnico", "lider tecnico",
    "consultor", "consultora"
]

# Exclusões para garantir padrão executivo/sênior e eliminar ruídos operacionais
EXCLUDE_NON_EXECUTIVE = [
    "estagio", "estágio", "intern", "trainee", "junior", "júnior", "jr", "assistente",
    "auxiliar", "atendente", "operador", "telemarketing", "sac", "balconista", "caixa",
    "loja", "vendedor interno", "telefonia", "retenção"
]

FOREIGN_EXCLUSIONS = [
    "germany", "berlin", "munich", "united states", "san francisco", "new york",
    "toronto", "canada", "poland", "uk", "london", "arbeitnow", "jobicy", "himalayas"
]


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError) as e:
            print(f"Aviso ao ler {STATE_PATH}: {e}")
    return {
        "last_daily_posted_date": None,
        "last_weekly_posted_date": None,
        "last_morning_posted_date": None,
        "posted_job_urls": [],
        "posted_job_signatures": [],
        "history": []
    }


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def normalize_job_url(url: str) -> str:
    if not url:
        return ""
    clean = url.split("?")[0].split("#")[0].strip().rstrip("/")
    return clean.lower()


def make_job_signature(company: str, title: str) -> str:
    c = re.sub(r"[^\w\s]", "", (company or "").lower()).strip()
    t = re.sub(r"[^\w\s]", "", (title or "").lower()).strip()
    return f"{c[:25]}:{t[:30]}"


def get_posted_signatures(state: dict) -> set[str]:
    return set(state.get("posted_job_signatures") or [])


def get_posted_urls(state: dict) -> set[str]:
    return set(state.get("posted_job_urls") or [])


def record_posted_jobs(state: dict, vacancies: list[dict]) -> None:
    posted_urls = state.setdefault("posted_job_urls", [])
    posted_sigs = state.setdefault("posted_job_signatures", [])

    for v in vacancies:
        norm_url = normalize_job_url(v.get("url") or "")
        sig = make_job_signature(v.get("company") or "", v.get("cleaned_title") or v.get("title") or "")
        if norm_url and norm_url not in posted_urls:
            posted_urls.append(norm_url)
        if sig and sig not in posted_sigs:
            posted_sigs.append(sig)

    # Mantém os últimos 1500 registros para evitar crescimento ilimitado
    state["posted_job_urls"] = posted_urls[-1500:]
    state["posted_job_signatures"] = posted_sigs[-1500:]


def is_already_posted_this_week(today: date) -> bool:
    state = load_state()
    last = state.get("last_weekly_posted_date")
    if not last:
        return False
    try:
        last_dt = date.fromisoformat(last)
        # Mesma semana ISO (ano, semana), independente do dia da semana
        return last_dt.isocalendar()[:2] == today.isocalendar()[:2]
    except (TypeError, ValueError):
        return last == today.isoformat()


def mark_posted_this_week(
    today: date,
    jobs_count_or_vacancies: int | list[dict],
    post_urn: str | None = None,
) -> None:
    state = load_state()
    state["last_weekly_posted_date"] = today.isoformat()
    vacancies = jobs_count_or_vacancies if isinstance(jobs_count_or_vacancies, list) else None
    jobs_count = len(vacancies) if vacancies is not None else int(jobs_count_or_vacancies)
    history = state.setdefault("history", [])
    entry: dict[str, Any] = {
        "date": today.isoformat(),
        "type": "weekly_executive",
        "jobs_count": jobs_count,
        "timestamp": datetime.now(BRASILIA).isoformat()
    }
    if post_urn:
        entry["urn"] = post_urn
    history.append(entry)
    state["history"] = history[-60:]
    if vacancies:
        record_posted_jobs(state, vacancies)
    save_state(state)


def _parse_date(value: str | None) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    val = value.strip()
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00")).date()
        except ValueError:
            return None


def decode_snapshot(snapshot: dict) -> list[dict]:
    columns = snapshot.get("jobs")
    if not isinstance(columns, dict):
        raise RuntimeError("O snapshot público não contém a lista compacta de vagas esperada.")
    titles = columns.get("title") or []
    urls = columns.get("url") or []
    cities = columns.get("city") or []
    pubs = columns.get("pub") or []
    seens = columns.get("seen") or []

    index_fields = {
        "source": ("src", "source"),
        "company": ("cmp", "company"),
        "area": ("area", "area"),
        "seniority": ("sen", "seniority"),
        "work_model": ("wm", "work_model"),
        "market": ("mk", "market"),
        "country": ("co", "country"),
    }
    rows = []
    for index, title in enumerate(titles):
        url = urls[index] if index < len(urls) else ""
        if not isinstance(title, str) or not title.strip() or not isinstance(url, str):
            continue
        row = {
            "title": title.strip(),
            "url": url.strip(),
            "city": cities[index] if index < len(cities) else "",
            "published_date": pubs[index] if index < len(pubs) else "",
            "seen_date": seens[index] if index < len(seens) else "",
        }
        for field, (short_col, dict_key) in index_fields.items():
            indexes = columns.get(short_col) or []
            if index < len(indexes):
                val_idx = indexes[index]
                if isinstance(val_idx, int) and not isinstance(val_idx, bool):
                    options = (snapshot.get("dict") or {}).get(dict_key) or []
                    row[field] = options[val_idx] if 0 <= val_idx < len(options) else ""
                else:
                    row[field] = ""
            else:
                row[field] = ""
        rows.append(row)
    return rows


def clean_job_title(raw_title: str) -> str:
    cleaned = re.sub(r'^[💻🟦🔹\d\s:_-]+', '', raw_title).strip()
    cleaned = re.sub(r'\|\s*REMOTO.*$', '', cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r'-\s*REMOTO.*$', '', cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r'\(Remoto\).*$', '', cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r'-\s*Home Office.*$', '', cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r'-\s*RHA\d+.*$', '', cleaned).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned[:90]


def clean_company_name(company: str) -> str:
    company = (company or "").strip()
    if "sanguelaranja" in company.lower() or "fcamara" in company.lower():
        return "FCamara"
    if "avantiatecnologia" in company.lower():
        return "Avantia Tecnologia"
    if "linkedin.com/company/" in company:
        match = re.search(r"company/([^/?]+)", company)
        if match:
            slug = match.group(1).replace("-", " ").replace("_", " ").title()
            return slug
    company = re.sub(r"https?://\S+", "", company).strip()
    company = re.sub(r"-\s*Página de talentos.*$", "", company, flags=re.IGNORECASE).strip()
    company = re.sub(r"\|\s*Vagas.*$", "", company, flags=re.IGNORECASE).strip()
    company = re.sub(r"\s+", " ", company).strip()
    return company or "Empresa Confidencial"


def select_weekly_vacancies(
    snapshot: dict,
    target_count: int = 12,
    days_window: int = 7,
    today: date | None = None,
) -> list[dict]:
    all_jobs = decode_snapshot(snapshot)
    reference_day = today or datetime.now(BRASILIA).date()
    cutoff = reference_day - timedelta(days=days_window) if days_window and days_window > 0 else None

    state = load_state()
    posted_urls = get_posted_urls(state)
    posted_sigs = get_posted_signatures(state)

    scored_candidates = []
    seen_companies = set()
    seen_title_prefixes = set()

    for job in all_jobs:
        job_url = (job.get("url") or "").strip()
        if not any(domain in job_url for domain in VALID_BRAZIL_DOMAINS):
            continue

        norm_url = normalize_job_url(job_url)
        if norm_url in posted_urls:
            continue

        if cutoff is not None:
            job_day = _parse_date(job.get("published_date")) or _parse_date(job.get("seen_date"))
            if job_day is not None and job_day < cutoff:
                continue

        city = (job.get("city") or "").lower()
        company = (job.get("company") or "").strip()
        model = (job.get("work_model") or "").lower()
        raw_title = (job.get("title") or "").strip()
        t_lower = raw_title.lower()

        # Excluir vagas internacionais
        if any(f in city or f in company.lower() or f in t_lower for f in FOREIGN_EXCLUSIONS):
            continue

        # Excluir cargos de entrada ou operacionais para manter calibre executivo/liderança
        if any(ex in t_lower for ex in EXCLUDE_NON_EXECUTIVE):
            continue

        cleaned_title = clean_job_title(raw_title)
        if (
            make_job_signature(company, raw_title) in posted_sigs
            or make_job_signature(company, cleaned_title) in posted_sigs
        ):
            continue

        # Apenas Remotas ou Híbridas
        is_remote = (
            "remot" in model or "fully" in model or
            "remot" in city or "home office" in city or "todo o brasil" in city or
            "remot" in t_lower or "home office" in t_lower
        )
        is_hybrid = "hybr" in model or "híbr" in model or "hibr" in model

        if not (is_remote or is_hybrid):
            continue

        score = 0
        is_leadership = any(k in t_lower for k in LEADERSHIP_KEYWORDS)
        is_specialist = any(k in t_lower for k in SPECIALIST_KEYWORDS)

        if is_leadership:
            score += 20
        elif is_specialist:
            score += 10
        else:
            continue  # Exige explicitamente liderança, arquitetura, especialidade ou senioridade

        if is_remote:
            score += 5
        elif is_hybrid:
            score += 2

        job["cleaned_title"] = cleaned_title
        job["score"] = score
        job["is_remote"] = is_remote
        scored_candidates.append(job)

    # Ordena pelos maiores scores (liderança/executivas primeiro)
    scored_candidates.sort(key=lambda x: x["score"], reverse=True)

    final_candidates = []
    for job in scored_candidates:
        company_clean = (job.get("company") or "").strip().lower()
        t_prefix = job["cleaned_title"].lower()[:25]

        if company_clean in seen_companies or t_prefix in seen_title_prefixes:
            continue

        seen_companies.add(company_clean)
        seen_title_prefixes.add(t_prefix)
        final_candidates.append(job)

        if len(final_candidates) >= target_count:
            break

    return final_candidates


def compose_weekly_digest(vacancies: list[dict], today: date | None = None) -> str:
    today = today or datetime.now(BRASILIA).date()
    header = (
        f"🏆 AS MELHORES VAGAS DA SEMANA — Edição Especial Executiva e Liderança ({today:%d/%m/%Y})\n\n"
        "Fim de semana chegando! Selecionamos as oportunidades executivas, de liderança estratégica e alta senioridade de maior destaque da semana (100% Remotas e Híbridas de alto impacto):\n\n"
    )

    marker_url = f"https://edsonjunioor32.github.io/todas-as-vagas/?utm_source=linkedin&utm_medium=social&utm_campaign=melhores-da-semana-{today:%Y%m%d}"
    footer = (
        f"\n\n🔎 Explore e filtre mais de 78 mil vagas gratuitas em nosso portal:\n{marker_url}\n\n"
        f"📲 Entre no Canal Oficial no WhatsApp para acompanhar as melhores posições do mercado:\n{WHATSAPP_CHANNEL}\n\n"
        "#TodasAsVagas #MelhoresVagas #VagasDaSemana #Lideranca #Executivos #VagasTech #TrabalhoRemoto #Carreira"
    )

    # Monta os blocos ajustando dinamicamente a quantidade de vagas para nunca estourar o limite de 3000 caracteres
    blocks: list[str] = []
    current_vacancies = list(vacancies)
    while current_vacancies:
        blocks = []
        for idx, job in enumerate(current_vacancies, 1):
            title = job.get("cleaned_title") or (job.get("title") or "").strip()
            company = clean_company_name(job.get("company") or "")
            url = (job.get("url") or "").strip()
            model_tag = "100% Remoto" if job.get("is_remote", True) else "Híbrido"
            block = f"{idx}. 🔹 {title}\n🏢 {company} · {model_tag}\n🔗 {url}"
            blocks.append(block)

        text = header + "\n\n".join(blocks) + footer
        if len(text) <= TARGET_CHARS:
            return text
        # Remove a última se ultrapassou o orçamento
        current_vacancies.pop()

    return header + "\n\n".join(blocks) + footer


def publish_weekly(dry_run: bool = False, force: bool = False, webhook_url: str | None = None) -> int:
    now_brt = datetime.now(BRASILIA)
    today = now_brt.date()

    if not force:
        # Janela semanal: sexta-feira a partir das 19h15 BRT ou fallback sábado < 12h00 BRT
        # (absorve atrasos de fila do cron do GitHub Actions sem perder a edição semanal).
        in_friday_window = now_brt.weekday() == 4 and (
            now_brt.hour > 19 or (now_brt.hour == 19 and now_brt.minute >= 15)
        )
        in_saturday_fallback = now_brt.weekday() == 5 and now_brt.hour < 12
        if not (in_friday_window or in_saturday_fallback):
            print(f"Aviso: Horário atual ({now_brt:%A %H:%M} BRT) está fora da janela semanal permitida (Sexta >= 19h15 BRT ou fallback sábado < 12h00 BRT).")
            print("Encerrando execução de forma segura.")
            return 0

        if is_already_posted_this_week(today):
            print(f"Aviso: O resumo semanal da semana ({today:%d/%m/%Y}) já foi realizado anteriormente.")
            print("Encerrando execução de forma segura para impedir publicações duplicadas.")
            return 0

    linkedin_token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
    webhook_url = resolve_webhook_url(webhook_url)
    if not linkedin_token and webhook_url is None and not dry_run:
        return report_missing_webhook()

    print(f"Buscando catálogo de vagas de {DEFAULT_SNAPSHOT_URL}...")
    req = urllib.request.Request(DEFAULT_SNAPSHOT_URL, headers={"User-Agent": "TodasAsVagasBot/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        snapshot = json.loads(resp.read().decode("utf-8"))

    vacancies = select_weekly_vacancies(snapshot, target_count=12, days_window=7)
    print(f"Vagas executivas/liderança selecionadas: {len(vacancies)}")

    if not vacancies:
        print("Aviso: Nenhuma vaga qualificada encontrada para o digest semanal; encerrando sem publicar.")
        return 0

    if len(vacancies) < 5:
        print("Aviso: Menos de 5 vagas qualificadas encontradas para o digest semanal.")

    post_text = compose_weekly_digest(vacancies, today)
    print(f"Texto gerado: {len(post_text)} caracteres (Limite: {MAX_POST_CHARS})")

    if len(post_text) > MAX_POST_CHARS:
        print(f"Alerta: Post excedeu o limite do LinkedIn ({len(post_text)} > {MAX_POST_CHARS})")
        return 1

    payload = {
        "text": post_text,
        "content": post_text,
        "image_url": DEFAULT_BANNER_URL,
        "url": DEFAULT_BANNER_URL,
        "image": DEFAULT_BANNER_URL,
        "date": today.isoformat(),
        "jobs_count": len(vacancies),
        "type": "weekly_executive_digest"
    }

    if dry_run:
        print("\n--- [DRY-RUN] PRÉVIA DO POST SEMANAL EXECUTIVO ---\n")
        print(post_text)
        print(f"\nBanner anexado: {DEFAULT_BANNER_URL}")
        return 0

    # 1. Tentativa nativa direta via LinkedIn Community Management API
    if linkedin_token:
        print("LINKEDIN_ACCESS_TOKEN detectado. Publicando diretamente via LinkedIn Community Management API...")
        try:
            banner_path = Path("docs/assets/img/banner_linkedin_semanal.jpg")
            img_source = str(banner_path) if banner_path.exists() else DEFAULT_BANNER_URL
            post_urn = linkedin_api.publish_to_linkedin(
                commentary=post_text,
                image_path_or_url=img_source,
                token=linkedin_token,
                media_title="Melhores Vagas da Semana - Todas as Vagas"
            )
            print(f"Publicação semanal realizada com SUCESSO nativo no LinkedIn! Post URN: {post_urn}")
            mark_posted_this_week(today, vacancies, post_urn=post_urn)
            return 0
        except (linkedin_api.LinkedInAPIError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            print(f"Aviso: Erro na publicação nativa do LinkedIn ({exc}).", file=sys.stderr)
            if not webhook_url:
                print("Nenhum webhook Make.com configurado para fallback.", file=sys.stderr)
                return 1
            print("Tentando fallback para Make.com...", file=sys.stderr)

    if webhook_url:
        # Logs do Actions são públicos e só mascaram o secret inteiro: nenhum trecho da URL é impresso.
        print("Enviando para o Webhook do Make (URL omitida do log)...")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        webhook_req = urllib.request.Request(webhook_url, data=data, headers={"Content-Type": "application/json; charset=utf-8"})

        try:
            with urllib.request.urlopen(webhook_req, timeout=25) as resp:
                print(f"Resposta do Webhook: HTTP {resp.status} - {resp.read().decode('utf-8')}")
                print("Publicação semanal executiva agendada/disparada com sucesso no LinkedIn!")
                mark_posted_this_week(today, vacancies)
                return 0
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            print(f"Erro ao disparar webhook: {type(exc).__name__}", file=sys.stderr)
            return 1

    print("Erro: Nenhum método de envio (API nativa ou webhook) foi bem-sucedido.", file=sys.stderr)
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Publicador semanal das melhores vagas executivas para o LinkedIn")
    parser.add_argument("--dry-run", action="store_true", help="Apenas simula e exibe o post sem disparar o webhook")
    parser.add_argument("--force", action="store_true", help="Ignora a checagem de semana já postada e força o envio")
    parser.add_argument(
        "--webhook-url",
        type=str,
        default=None,
        help="URL do webhook Make.com; se omitida, usa MAKE_LINKEDIN_WEBHOOK_URL (obrigatória fora do --dry-run)",
    )
    args = parser.parse_args()

    sys.exit(publish_weekly(dry_run=args.dry_run, force=args.force, webhook_url=args.webhook_url))


if __name__ == "__main__":
    main()
