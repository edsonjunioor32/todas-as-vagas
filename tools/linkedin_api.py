#!/usr/bin/env python3
"""
Cliente nativo da LinkedIn REST API (Community Management API).
Permite publicação direta de posts com imagem em páginas de empresas (Organizações)
sem dependência de webhooks intermediários (como Make.com).
"""
from __future__ import annotations

import ipaddress
import json
import mimetypes
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

LINKEDIN_REST_BASE = "https://api.linkedin.com/rest"
DEFAULT_ORG_URN = "urn:li:organization:146671035"
API_VERSION = "202611"
PROTOCOL_VERSION = "2.0.0"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_ALLOWED_UPLOAD_HOST_SUFFIXES = (".linkedin.com", ".licdn.com")
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_ORIG_URLOPEN = urllib.request.urlopen


def _is_global_ip(raw_ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(raw_ip)
    except ValueError:
        return False
    return bool(addr.is_global)


def _validate_https_url(
    url: str,
    *,
    allowed_host_suffixes: tuple[str, ...] | None = None,
    resolve_dns: bool = True,
    allow_unresolved_dns: bool = False,
) -> str:
    candidate = str(url or "").strip()
    if not candidate or any(ord(ch) < 32 for ch in candidate):
        raise ValueError("URL vazia ou com caracteres de controle")
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme.casefold() != "https":
        raise ValueError(f"esquema não permitido: {parsed.scheme or 'ausente'}")
    if parsed.username or parsed.password:
        raise ValueError("URL com credenciais embutidas não é permitida")
    host = (parsed.hostname or "").strip().rstrip(".").casefold()
    if not host or host in {"localhost", "metadata.google.internal"} or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"host interno bloqueado: {host or 'vazio'}")
    if allowed_host_suffixes is not None:
        if not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in allowed_host_suffixes):
            raise ValueError(f"host não autorizado para upload: {host}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            raise ValueError(f"endereço IP não público bloqueado: {host}")
        return candidate
    if resolve_dns:
        port = parsed.port or 443
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            if allow_unresolved_dns:
                return candidate
            raise ValueError(f"falha ao resolver host {host}: {exc}") from exc
        if not infos:
            raise ValueError(f"host sem registros DNS utilizáveis: {host}")
        for info in infos:
            resolved_ip = info[4][0]
            if not _is_global_ip(resolved_ip):
                raise ValueError(f"host {host} resolveu para IP não público")
    return candidate


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        _validate_https_url(target, resolve_dns=True)
        return super().redirect_request(req, fp, code, msg, headers, target)


_SAFE_OPENER = urllib.request.build_opener(_SafeRedirectHandler)


def _safe_urlopen(req: urllib.request.Request, timeout: float):
    if urllib.request.urlopen is _ORIG_URLOPEN:
        return _SAFE_OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


class LinkedInAPIError(Exception):
    """Erro retornado pela LinkedIn REST API."""
    def __init__(self, message: str, status_code: int | None = None, response_body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


def _make_headers(token: str, content_type: str | None = "application/json") -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "X-Restli-Protocol-Version": PROTOCOL_VERSION,
        "Linkedin-Version": API_VERSION,
        "User-Agent": "TodasAsVagasBot/1.0 (+https://github.com/edsonjunioor32/todas-as-vagas)",
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def initialize_image_upload(token: str, org_urn: str = DEFAULT_ORG_URN) -> tuple[str, str]:
    """
    Inicializa o registro de upload de uma imagem para a página da organização.
    Retorna uma tupla (image_urn, upload_url).
    """
    url = f"{LINKEDIN_REST_BASE}/images?action=initializeUpload"
    payload = {
        "initializeUploadRequest": {
            "owner": org_urn
        }
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=_make_headers(token))

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            val = res_json.get("value", {})
            image_urn = val.get("image")
            upload_url = val.get("uploadUrl")
            if not image_urn or not upload_url:
                raise LinkedInAPIError(f"Resposta inválida de initializeUpload: {res_json}")
            return image_urn, upload_url
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise LinkedInAPIError(f"HTTP {exc.code} ao inicializar upload: {body}", status_code=exc.code, response_body=body) from exc


def upload_image_binary(upload_url: str, image_bytes: bytes, token: str, content_type: str = "image/jpeg") -> None:
    """
    Faz o upload binário (PUT) da imagem para o endpoint temporário da LinkedIn CDN.
    """
    safe_url = _validate_https_url(
        upload_url,
        allowed_host_suffixes=_ALLOWED_UPLOAD_HOST_SUFFIXES,
        resolve_dns=True,
        allow_unresolved_dns=(urllib.request.urlopen is not _ORIG_URLOPEN),
    )
    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "Content-Type": content_type,
    }
    req = urllib.request.Request(safe_url, data=image_bytes, headers=headers, method="PUT")

    try:
        with _safe_urlopen(req, timeout=40) as resp:
            if resp.status not in (200, 201):
                raise LinkedInAPIError(f"Status inesperado no upload binário: HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise LinkedInAPIError(f"HTTP {exc.code} no upload binário: {body}", status_code=exc.code, response_body=body) from exc


def load_image_bytes(image_path_or_url: str) -> tuple[bytes, str]:
    """
    Carrega os bytes da imagem a partir de um arquivo local ou URL HTTPS pública.
    Retorna (bytes, content_type).
    """
    raw = str(image_path_or_url or "").strip()
    parsed = urllib.parse.urlsplit(raw)
    if not parsed.scheme:
        local_p = Path(raw)
        if local_p.exists() and local_p.is_file():
            data = local_p.read_bytes()
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError(f"imagem local excede {MAX_IMAGE_BYTES} bytes")
            mime, _ = mimetypes.guess_type(local_p.name)
            return data, mime or "image/jpeg"

    safe_url = _validate_https_url(
        raw,
        resolve_dns=True,
        allow_unresolved_dns=(urllib.request.urlopen is not _ORIG_URLOPEN),
    )
    req = urllib.request.Request(safe_url, headers={"User-Agent": "TodasAsVagasBot/1.0"})
    with _safe_urlopen(req, timeout=25) as resp:
        content_type = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip().casefold()
        if not content_type.startswith("image/"):
            raise ValueError(f"Content-Type de imagem inválido: {content_type}")
        body = resp.read(MAX_IMAGE_BYTES + 1)
        if len(body) > MAX_IMAGE_BYTES:
            raise ValueError(f"imagem remota excede {MAX_IMAGE_BYTES} bytes")
        return body, content_type


def upload_image(image_path_or_url: str, token: str, org_urn: str = DEFAULT_ORG_URN) -> str:
    """
    Fluxo completo de upload de imagem para o LinkedIn:
    1. Lê imagem local/remota
    2. Inicializa upload no endpoint /rest/images
    3. Envia o binário
    Retorna o image_urn (ex: 'urn:li:image:C4D...').
    """
    image_bytes, content_type = load_image_bytes(image_path_or_url)
    image_urn, upload_url = initialize_image_upload(token, org_urn)
    upload_image_binary(upload_url, image_bytes, token, content_type)
    return image_urn


def escape_little_text(text: str) -> str:
    """
    Escapa caracteres reservados pelo Little Text Format da LinkedIn Posts API.
    Caracteres como |, {, }, @, [, ], (, ), <, > e \\ são usados pelo LinkedIn
    para marcações estruturais (mentions, templates, links). Se não forem escapados,
    o parser do LinkedIn interrompe o processamento e trunca silenciosamente o post.
    Nota: O '#' não é escapado para manter hashtags clicáveis.
    """
    if not text:
        return ""
    text = text.replace("\\", "\\\\")
    return re.sub(r"([|{}@\[\]()<>])", r"\\\1", text)


def create_post(
    commentary: str,
    image_urn: str | None = None,
    token: str = "",
    org_urn: str = DEFAULT_ORG_URN,
    media_title: str = "Todas as Vagas"
) -> str:
    """
    Cria uma publicação no feed da página da organização via POST /rest/posts.
    Retorna o URN do post criado (extraído do cabeçalho x-restli-id).
    """
    url = f"{LINKEDIN_REST_BASE}/posts"
    safe_commentary = escape_little_text(commentary)

    payload: dict[str, Any] = {
        "author": org_urn,
        "commentary": safe_commentary,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": []
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False
    }

    if image_urn:
        payload["content"] = {
            "media": {
                "id": image_urn,
                "title": media_title
            }
        }

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=_make_headers(token))

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            post_urn = resp.headers.get("x-restli-id", "")
            return post_urn or "urn:li:share:created"
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise LinkedInAPIError(f"HTTP {exc.code} ao criar post: {body}", status_code=exc.code, response_body=body) from exc


def delete_post(post_urn: str, token: str) -> bool:
    """
    Exclui uma publicação no LinkedIn via DELETE /rest/posts/{encoded_urn}.
    Retorna True se excluído com sucesso (HTTP 204) ou se já não existe (HTTP 404).
    """
    encoded_urn = urllib.parse.quote(post_urn.strip(), safe="")
    url = f"{LINKEDIN_REST_BASE}/posts/{encoded_urn}"
    req = urllib.request.Request(url, headers=_make_headers(token), method="DELETE")

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status in (200, 204)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return True  # Já não existe / já foi excluído
        body = exc.read().decode("utf-8", errors="replace")
        raise LinkedInAPIError(f"HTTP {exc.code} ao excluir post {post_urn}: {body}", status_code=exc.code, response_body=body) from exc


def publish_to_linkedin(
    commentary: str,
    image_path_or_url: str | None,
    token: str,
    org_urn: str = DEFAULT_ORG_URN,
    media_title: str = "Todas as Vagas",
) -> str:
    """
    Coordena a publicação completa (upload de imagem opcional + postagem de feed).
    """
    image_urn = None
    if image_path_or_url:
        print("Fazendo upload da imagem diretamente para a LinkedIn Images API...")
        image_urn = upload_image(image_path_or_url, token, org_urn)
        print(f"Imagem enviada com sucesso! URN: {image_urn}")

    print("Publicando post no feed oficial da página...")
    post_urn = create_post(
        commentary=commentary,
        image_urn=image_urn,
        token=token,
        org_urn=org_urn,
        media_title=media_title,
    )
    print(f"Post publicado com sucesso! URN: {post_urn}")
    return post_urn
