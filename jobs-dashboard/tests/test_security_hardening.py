# -*- coding: utf-8 -*-
"""Testes de regressão para proteção SSRF, systemd hardening e defesa de PII."""
from __future__ import annotations

import gzip
import json
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jobs-dashboard"))
sys.path.insert(0, str(ROOT / "tools"))

import description_crawler  # noqa: E402
import linkedin_api  # noqa: E402
import pipeline  # noqa: E402
import validate_fit  # noqa: E402
from sources import _detail_cache  # noqa: E402


class DescriptionCrawlerSSRFTests(unittest.TestCase):
    def test_validate_public_url_rejects_private_metadata_and_bad_schemes(self):
        bad_urls = (
            "file:///etc/passwd",
            "ftp://example.com/job",
            "javascript:alert(1)",
            "https://127.0.0.1/admin",
            "http://169.254.169.254/latest/meta-data/",
            "https://10.0.0.5/internal",
            "https://192.168.1.10/jobs",
            "https://[::1]/jobs",
            "https://localhost/jobs",
            "https://user:pass@example.com/jobs",
            "--eval=alert(1)",
        )
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    description_crawler.validate_public_url(url, resolve_dns=False)

    def test_validate_public_url_rejects_dns_resolving_to_non_global_ip(self):
        fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]
        with patch.object(description_crawler.socket, "getaddrinfo", return_value=fake_addr):
            with self.assertRaises(ValueError):
                description_crawler.validate_public_url("https://rebind.example.com/job", resolve_dns=True)

    def test_redirect_handler_blocks_redirect_to_metadata_ip(self):
        handler = description_crawler._SafeRedirectHandler()
        req = urllib.request.Request("https://example.com/job/1")
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req,
                None,
                302,
                "Found",
                {},
                "http://169.254.169.254/latest/meta-data/",
            )

    def test_obscura_blocks_ssrf_and_uses_end_of_options_separator(self):
        with patch.object(description_crawler.subprocess, "run") as run:
            desc, kind, err = description_crawler.fetch_description_with_obscura(
                "http://169.254.169.254/latest/meta-data/",
                binary="obscura",
                timeout=15,
            )
        self.assertEqual(desc, "")
        self.assertEqual(kind, "")
        self.assertTrue(err)
        run.assert_not_called()

        completed = subprocess.CompletedProcess(
            args=["obscura"],
            returncode=0,
            stdout=json.dumps({"description": "Descrição válida " * 12, "kind": "selector"}),
            stderr="",
        )
        fake_public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch.object(description_crawler.socket, "getaddrinfo", return_value=fake_public), \
             patch.object(description_crawler.subprocess, "run", return_value=completed) as run:
            desc, kind, err = description_crawler.fetch_description_with_obscura(
                "https://example.com/jobs/123",
                binary="obscura",
                timeout=15,
            )
        self.assertEqual(err, "")
        cmd = run.call_args.args[0]
        self.assertIn("--", cmd)
        self.assertEqual(cmd[cmd.index("--") + 1], "https://example.com/jobs/123")


class LinkedInAPISSRFTests(unittest.TestCase):
    def test_load_image_bytes_blocks_non_https_and_private_ips(self):
        for bad in (
            "file:///etc/passwd",
            "http://example.com/card.jpg",
            "https://127.0.0.1/card.jpg",
            "https://169.254.169.254/latest/meta-data/",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(ValueError):
                    linkedin_api.load_image_bytes(bad)

    def test_load_image_bytes_rejects_non_image_and_oversized_response(self):
        fake_public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("185.199.108.133", 443))]

        html_resp = MagicMock()
        html_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
        html_resp.read.return_value = b"<html>nope</html>"
        html_resp.__enter__.return_value = html_resp

        with patch.object(linkedin_api.socket, "getaddrinfo", return_value=fake_public), \
             patch("urllib.request.urlopen", return_value=html_resp):
            with self.assertRaises(ValueError):
                linkedin_api.load_image_bytes("https://raw.githubusercontent.com/org/repo/main/img.jpg")

        big_resp = MagicMock()
        big_resp.headers = {"Content-Type": "image/jpeg"}
        big_resp.read.return_value = b"x" * (linkedin_api.MAX_IMAGE_BYTES + 1)
        big_resp.__enter__.return_value = big_resp

        with patch.object(linkedin_api.socket, "getaddrinfo", return_value=fake_public), \
             patch("urllib.request.urlopen", return_value=big_resp):
            with self.assertRaises(ValueError):
                linkedin_api.load_image_bytes("https://raw.githubusercontent.com/org/repo/main/img.jpg")

    def test_upload_image_binary_rejects_non_linkedin_host(self):
        with self.assertRaises(ValueError):
            linkedin_api.upload_image_binary(
                "https://evil.example.com/upload",
                b"jpeg",
                "token",
            )


class SystemdHardeningTests(unittest.TestCase):
    def test_all_systemd_services_enable_baseline_sandboxing(self):
        services = sorted((ROOT / "ops" / "systemd").glob("*.service"))
        self.assertEqual(len(services), 5)
        required = (
            "NoNewPrivileges=true",
            "PrivateTmp=true",
            "ProtectSystem=strict",
            "ProtectKernelTunables=true",
            "ProtectKernelModules=true",
            "ProtectControlGroups=true",
            "RestrictSUIDSGID=true",
            "LockPersonality=true",
        )
        for path in services:
            text = path.read_text(encoding="utf-8")
            for directive in required:
                with self.subTest(service=path.name, directive=directive):
                    self.assertIn(directive, text)

        desc = (ROOT / "ops" / "systemd" / "todas-as-vagas-descriptions.service").read_text(encoding="utf-8")
        self.assertIn("ReadWritePaths=/home/ubuntu/todas-as-vagas-private", desc)
        self.assertIn("MemoryMax=", desc)
        self.assertNotIn("MemoryDenyWriteExecute=true", desc)

        sched = (ROOT / "ops" / "systemd" / "todas-as-vagas-github-scheduler.service").read_text(encoding="utf-8")
        self.assertIn("ReadWritePaths=/home/ubuntu/.local/state/todas-as-vagas", sched)
        self.assertIn("MemoryMax=", sched)


class PIIDefenseTests(unittest.TestCase):
    def test_validate_fit_rejects_pii_in_metadata_but_allows_iso_dates(self):
        clean_entry = {
            "m": [0], "p": [], "c": [], "x": [], "q": 95,
            "t": "Engenheiro de Dados",
            "e": "Acme",
            "l": "São Paulo",
            "w": "remote",
            "d": "2026-12-08T10:30:00",
        }
        self.assertIsNone(validate_fit.validate_entry("https://example.com/job/1", clean_entry, 1))

        email_entry = {**clean_entry, "e": "Recrutamento rh@empresa.com.br"}
        self.assertIsNotNone(validate_fit.validate_entry("https://example.com/job/1", email_entry, 1))

        for bad_title in (
            "Vaga contato (11) 99876-5432",
            "Suporte +55 11 98765-4321",
            "Analista tel 11 99876-5432",
        ):
            phone_entry = {**clean_entry, "t": bad_title}
            self.assertIsNotNone(validate_fit.validate_entry("https://example.com/job/1", phone_entry, 1))

        for ok_title in (
            "Operador(a) de E-commerce CEP 12941-650(589499)",
            "579.7635092 - PESSOA ANALISTA DE QUALIDADE",
            "Técnico em Manutenção - RP024282026",
            "Atendente - Dom Pedro I, 1711 - 589219",
        ):
            code_entry = {**clean_entry, "t": ok_title}
            self.assertIsNone(validate_fit.validate_entry("https://example.com/job/1", code_entry, 1))

    def test_detail_cache_recursively_strips_private_keys_and_pii(self):
        raw = {
            "localization": {
                "city": "São Paulo",
                "country": "BR",
                "about": "Texto privado aninhado",
                "contact": "recrutador@acme.com",
            },
            "jobModel": ["REMOTE"],
            "requirements": "Requisitos privados",
            "phone": "+55 11 98765-4321",
            "description": "Descrição longa",
        }
        cleaned = _detail_cache._without_text(raw)
        self.assertEqual(cleaned["localization"], {"city": "São Paulo", "country": "BR"})
        self.assertEqual(cleaned["jobModel"], ["REMOTE"])
        self.assertNotIn("requirements", cleaned)
        self.assertNotIn("description", cleaned)
        self.assertNotIn("phone", cleaned)

    def test_pipeline_checkpoint_strips_description_without_mutating_memory(self):
        row = {
            "source": "demo",
            "native_id": "1",
            "title": "Dev",
            "company": "Acme",
            "url": "https://example.com/job/1",
            "description": "Texto longo privado da descrição que não pode ir ao cache",
        }
        result = {"rows": [row], "dropped": 0, "seconds": 0.1, "health": None}
        with tempfile.TemporaryDirectory() as tmp:
            pipeline._write_checkpoint(tmp, "demo", result)
            cp_file = pipeline._checkpoint_path(tmp, "demo")
            with gzip.open(cp_file, "rt", encoding="utf-8") as fh:
                saved = json.load(fh)
        self.assertEqual(saved["rows"][0].get("description", ""), "")
        self.assertEqual(
            row["description"],
            "Texto longo privado da descrição que não pode ir ao cache",
        )


if __name__ == "__main__":
    unittest.main()
