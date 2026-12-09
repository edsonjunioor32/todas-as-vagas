#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Observabilidade operacional para unidades systemd da VPS do Todas as Vagas.

Suporta dois modos sem dependências externas:
- ``--unit <nome>``: acionado via ``OnFailure=todas-as-vagas-unit-failure@%n.service``,
  coleta contexto sanitizado do systemd/journald e emite alerta estruturado.
- ``--disk-check``: monitora uso de disco e tamanho do banco privado SQLite/WAL,
  emitindo aviso/alerta antes que o volume da VPS lote.

Quando nenhum canal externo (``OPS_ALERT_TELEGRAM_BOT_TOKEN`` +
``OPS_ALERT_TELEGRAM_CHAT_ID`` ou ``OPS_ALERT_WEBHOOK_URL``) estiver configurado,
o script registra o evento JSON estruturado no stdout (journald) e sai com 0.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request


_SECRET_PATTERNS = (
    (re.compile(r"bot\d+:[A-Za-z0-9_-]+"), "bot[redacted]"),
    (re.compile(r"(Bearer\s+)\S+", re.I), r"\1[redacted]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]+\b"), "[gh-token-redacted]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]+\b"), "[gh-pat-redacted]"),
    (re.compile(r"([?&](?:token|key|secret|apikey|api_key|sig|signature)=)[^&\s]+", re.I), r"\1[redacted]"),
)


def sanitize_text(value: object, extra_secrets: tuple[str, ...] = ()) -> str:
    """Remove tokens, bearers e segredos conhecidos antes de logar ou enviar alertas."""
    text = str(value or "")
    for secret in extra_secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def validate_webhook_url(url: str) -> str:
    """Valida que a URL de webhook usa HTTPS público (bloqueia SSRF/loopback/privado)."""
    raw = str(url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("webhook de alerta exige esquema https:// com host válido")
    if parsed.username or parsed.password:
        raise ValueError("webhook de alerta não pode conter credenciais na URL")
    host = parsed.hostname.strip().lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError(f"host local não permitido em webhook: {host}")

    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        addresses.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as error:
            raise ValueError(f"falha ao resolver host do webhook: {host}") from error
        for info in infos:
            try:
                addresses.append(ipaddress.ip_address(info[4][0]))
            except ValueError:
                continue

    if not addresses:
        raise ValueError(f"nenhum endereço IP resolvido para webhook: {host}")
    for addr in addresses:
        if not addr.is_global:
            raise ValueError(f"endereço não público bloqueado em webhook: {addr}")
    return raw


def _run_readonly_cmd(args: list[str], timeout: int = 10) -> str:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (proc.stdout or proc.stderr or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def collect_unit_context(unit: str, tail_lines: int = 12) -> dict[str, str]:
    """Coleta metadados seguros e últimas linhas de log de uma unidade systemd."""
    safe_unit = re.sub(r"[^A-Za-z0-9@._:-]+", "", str(unit or "")).strip()
    if not safe_unit:
        return {"result": "unknown", "tail": ""}
    status_raw = _run_readonly_cmd(
        [
            "systemctl",
            "show",
            safe_unit,
            "--property=ActiveState,SubState,Result,ExecMainStatus,NRestarts",
        ]
    )
    tail_raw = _run_readonly_cmd(
        ["journalctl", "-u", safe_unit, "-n", str(max(1, min(30, tail_lines))), "--no-pager", "-o", "short-iso"]
    )
    return {
        "status": sanitize_text(status_raw)[:600],
        "tail": sanitize_text(tail_raw)[-1500:],
    }


def _file_size_bytes(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def check_disk_health(
    path: str = "/",
    private_dir: Path | str = "/home/ubuntu/todas-as-vagas-private",
    warn_pct: float = 80.0,
    alert_pct: float = 85.0,
    max_wal_mb: float = 512.0,
) -> dict[str, object]:
    """Inspeciona uso de disco e tamanho do banco privado SQLite + WAL."""
    usage = shutil.disk_usage(path)
    total = max(1, int(usage.total))
    used = int(usage.used)
    free = int(usage.free)
    used_pct = round((used / total) * 100.0, 2)

    priv_path = Path(private_dir)
    db_bytes = _file_size_bytes(priv_path / "descriptions.sqlite3")
    wal_bytes = _file_size_bytes(priv_path / "descriptions.sqlite3-wal")
    shm_bytes = _file_size_bytes(priv_path / "descriptions.sqlite3-shm")
    wal_mb = round(wal_bytes / (1024 * 1024), 2)

    severity = "ok"
    reasons: list[str] = []
    if used_pct >= alert_pct:
        severity = "alert"
        reasons.append(f"disco em {used_pct:.1f}% (>= {alert_pct:.1f}%)")
    elif used_pct >= warn_pct:
        severity = "warn"
        reasons.append(f"disco em {used_pct:.1f}% (>= {warn_pct:.1f}%)")

    if wal_mb >= max_wal_mb:
        severity = "alert"
        reasons.append(f"WAL privado em {wal_mb:.1f} MiB (>= {max_wal_mb:.1f} MiB)")

    return {
        "event": "vps_disk_check",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "host": socket.gethostname(),
        "path": str(path),
        "used_pct": used_pct,
        "free_gib": round(free / (1024 ** 3), 2),
        "total_gib": round(total / (1024 ** 3), 2),
        "private_db_bytes": db_bytes,
        "private_wal_bytes": wal_bytes,
        "private_shm_bytes": shm_bytes,
        "private_wal_mib": wal_mb,
        "severity": severity,
        "reasons": reasons,
    }


def _send_telegram(token: str, chat_id: str, text: str) -> None:
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": sanitize_text(text, extra_secrets=(token,))[:3800],
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read(512)


def _send_webhook(url: str, event: dict[str, object]) -> None:
    safe_url = validate_webhook_url(url)
    body = json.dumps(event, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        safe_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read(512)


def dispatch_alert(event: dict[str, object], summary: str) -> list[str]:
    """Despacha alerta pelos canais configurados no ambiente (melhor esforço, sem vazar segredos)."""
    dispatched: list[str] = []
    tg_token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    webhook = os.environ.get("OPS_ALERT_WEBHOOK_URL", "").strip()

    if tg_token and tg_chat:
        try:
            _send_telegram(tg_token, tg_chat, summary)
            dispatched.append("telegram")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            print(
                f"AVISO: falha ao enviar alerta Telegram: {sanitize_text(error, (tg_token,))}",
                file=sys.stderr,
            )

    if webhook:
        try:
            _send_webhook(webhook, event)
            dispatched.append("webhook")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            print(
                f"AVISO: falha ao enviar alerta webhook: {sanitize_text(error)}",
                file=sys.stderr,
            )

    return dispatched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Emite alertas estruturados para falhas systemd e uso de disco na VPS."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--unit", help="Nome da unidade systemd que falhou (ex.: %i)")
    mode.add_argument("--disk-check", action="store_true", help="Verifica uso de disco e WAL privado")
    parser.add_argument("--path", default="/", help="Ponto de montagem a monitorar (padrão: /)")
    parser.add_argument(
        "--private-dir",
        default="/home/ubuntu/todas-as-vagas-private",
        help="Diretório do banco privado SQLite",
    )
    parser.add_argument("--warn-pct", type=float, default=80.0)
    parser.add_argument("--alert-pct", type=float, default=85.0)
    parser.add_argument("--max-wal-mb", type=float, default=512.0)
    args = parser.parse_args(argv)

    if args.unit:
        context = collect_unit_context(args.unit)
        event: dict[str, object] = {
            "event": "systemd_unit_failure",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "host": socket.gethostname(),
            "unit": args.unit,
            "severity": "alert",
            **context,
        }
        summary = (
            f"[VPS Todas as Vagas] Falha na unidade {args.unit} em {event['host']}\n"
            f"{context.get('status') or ''}\n"
            f"{(context.get('tail') or '')[-1000:]}"
        ).strip()
        event["dispatched"] = dispatch_alert(event, summary)
        print(json.dumps(event, ensure_ascii=False))
        return 0

    report = check_disk_health(
        path=args.path,
        private_dir=args.private_dir,
        warn_pct=args.warn_pct,
        alert_pct=args.alert_pct,
        max_wal_mb=args.max_wal_mb,
    )
    if report["severity"] == "alert":
        reasons = "; ".join(report["reasons"])
        summary = (
            f"[VPS Todas as Vagas] Alerta de disco em {report['host']}: {reasons} "
            f"(livre: {report['free_gib']} GiB, WAL: {report['private_wal_mib']} MiB)"
        )
        report["dispatched"] = dispatch_alert(report, summary)
    else:
        report["dispatched"] = []
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
