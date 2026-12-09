# -*- coding: utf-8 -*-
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import notify_telegram  # noqa: E402


def row(key, *, remote=False, ti=False, published="2026-08-25"):
    return {
        "key": key,
        "title": key,
        "company": "Empresa",
        "source": "teste",
        "url": f"https://example.com/{key}",
        "work_model": "remote" if remote else "on-site",
        "city": "Brasil",
        "published": published,
        "remote": remote,
        "ti": ti,
    }


def make_v4_snapshot():
    return {
        "schema_version": 4,
        "generated_at": "2026-12-08T12:00:00+00:00",
        "count": 3,
        "dict": {
            "source": ["gupy", "ey", "greenhouse"],
            "company": ["Acme & Co", "EY Brasil", "Beta"],
            "work_model": ["remote", "hybrid", "on-site"],
            "market": ["BR", "Global remote", "Global"],
            "country": ["BR", "BR", "US"],
            "area": ["TI e Desenvolvimento", "Financeiro e Contábil", "Marketing e Comunicação"],
            "seniority": ["Sênior/Especialista", "Pleno", "Não informado"],
        },
        "jobs": {
            "url": [
                "https://example.com/1",
                "https://example.com/2",
                "https://example.com/3",
            ],
            "title": [
                "Engenheiro de Software <Python>",
                "Auditor Interno",
                "Analista de Marketing",
            ],
            "cmp": [0, 1, 2],
            "src": [0, 1, 2],
            "wm": [0, 1, 2],
            "city": ["São Paulo", "", ""],
            "co": [0, 1, 2],
            "mk": [0, 1, 2],
            "area": [0, 1, 2],
            "sen": [0, 1, 2],
            "sk": ["Python · SQL", "IFRS", "SEO"],
            "ct": ["CLT · PJ", "", "Estágio"],
            "np": [2, "invalid", 1],
            "pub": ["2026-12-08", "2026-12-07", ""],
            "pcd": [1, 0, 0],
        },
    }


class _FakeHttpResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TelegramNotificationTests(unittest.TestCase):
    def test_ey_source_label_is_human_readable(self):
        self.assertEqual(notify_telegram._source_label("ey"), "EY")
        self.assertEqual(notify_telegram._source_label("desconhecido"), "desconhecido")
        self.assertEqual(notify_telegram._source_label(""), "Portal não informado")

    def test_formatting_helpers(self):
        self.assertEqual(notify_telegram._workplace_label("remote"), "Remoto")
        self.assertEqual(notify_telegram._workplace_label("híbrido"), "Híbrido")
        self.assertEqual(notify_telegram._workplace_label("on-site"), "Presencial")
        self.assertEqual(notify_telegram._workplace_label(""), "Não informada")
        self.assertEqual(notify_telegram._market_label("BR"), "Brasil")
        self.assertEqual(notify_telegram._market_label("Global remote"), "Global remoto")
        self.assertEqual(notify_telegram._contract_types("CLT · PJ"), "CLT · CNPJ")
        self.assertEqual(notify_telegram._contract_types(""), "Não informado")
        self.assertEqual(notify_telegram._date_label("2026-12-08T10:00:00Z"), "08/12/2026")
        self.assertEqual(notify_telegram._date_label("invalid"), "Não informada")

    def test_rows_decodes_v4_columnar_snapshot(self):
        decoded = notify_telegram._rows(make_v4_snapshot())
        self.assertEqual(len(decoded), 3)
        first = decoded[0]
        self.assertEqual(first["key"], "gupy:https://example.com/1")
        self.assertEqual(first["company"], "Acme & Co")
        self.assertEqual(first["source_label"], "Gupy")
        self.assertEqual(first["workplace_label"], "Remoto")
        self.assertEqual(first["market_label"], "Brasil")
        self.assertEqual(first["contract_types"], "CLT · CNPJ")
        self.assertEqual(first["published_label"], "08/12/2026")
        self.assertTrue(first["pcd"])
        self.assertTrue(first["remote"])
        self.assertTrue(first["ti"])
        self.assertEqual(first["portals"], 2)
        # Invalid np falls back cleanly to 1; missing city falls back to country
        self.assertEqual(decoded[1]["portals"], 1)
        self.assertEqual(decoded[1]["city"], "BR")

    def test_unnotified_rows_prioritize_all_four_tiers(self):
        rows = [
            row("other", remote=False, ti=False),
            row("remote-only", remote=True, ti=False),
            row("ti-onsite", remote=False, ti=True),
            row("remote-ti", remote=True, ti=True),
            row("already-sent", remote=True, ti=True),
        ]
        with patch.object(notify_telegram, "_rows", return_value=rows):
            ordered = notify_telegram._unnotified_rows(object(), {"already-sent"})
        self.assertEqual(
            [item["key"] for item in ordered],
            ["remote-ti", "ti-onsite", "remote-only", "other"],
        )

    def test_groups_respects_max_rows_and_max_chars(self):
        many = [row(f"vaga-{i}") for i in range(12)]
        batches = notify_telegram._groups(many, max_rows=10, max_chars=3700)
        self.assertEqual([len(batch) for batch in batches], [10, 2])

        long_rows = [
            {**row(f"long-{i}"), "title": "Cargo Muito Longo " * 30}
            for i in range(4)
        ]
        char_batches = notify_telegram._groups(long_rows, max_rows=10, max_chars=1200)
        self.assertGreater(len(char_batches), 1)
        for index, batch in enumerate(char_batches, start=1):
            self.assertLessEqual(len(notify_telegram._text(batch, index, len(char_batches))), 1200)

    def test_state_round_trip(self):
        snapshot = {"generated_at": "2026-08-25T12:00:00+00:00"}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state.json"
            notify_telegram._write_state(path, {"a", "b"}, snapshot)
            self.assertEqual(notify_telegram._load_state(path), {"a", "b"})
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["snapshot_generated_at"], snapshot["generated_at"])

    def test_retained_state_keys_drop_rows_outside_current_snapshot(self):
        current_rows = [row("active-a"), row("active-b")]
        retained = notify_telegram._retained_state_keys(current_rows, {"active-a", "old"})
        self.assertEqual(retained, {"active-a"})
        self.assertEqual(notify_telegram._current_keys(current_rows), {"active-a", "active-b"})

    def test_message_escapes_html_and_contains_portal_link(self):
        vacancy = row("vaga")
        vacancy["title"] = "Dev <Python> & Go"
        vacancy["company"] = "A & B <Tech>"
        message = notify_telegram._text([vacancy], 1, 1)
        self.assertIn("Dev &lt;Python&gt; &amp; Go", message)
        self.assertIn("A &amp; B &lt;Tech&gt;", message)
        self.assertIn(notify_telegram.PORTAL_URL, message)

    def test_message_uses_requested_fields_in_order(self):
        vacancy = row("vaga", ti=True)
        vacancy.update({
            "company": "Empresa & Filhos",
            "category": "TI e Desenvolvimento",
            "source_label": "Gupy",
            "pcd": True,
        })
        message = notify_telegram._text([vacancy], 1, 1)
        labels = ["Cargo:", "Portal:", "Empresa:", "PCD:", "Área de atuação:"]
        for label in labels:
            self.assertIn(label, message)
        positions = [message.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Portal:</b> Gupy", message)
        self.assertIn("PCD:</b> Sim", message)
        self.assertIn("Área de atuação:</b> TI e Desenvolvimento", message)

    def test_message_separates_vacancies_and_uses_requested_footer(self):
        message = notify_telegram._text([row("primeira"), row("segunda")], 1, 1)
        self.assertEqual(message.count("━━━━━━━━━━━━━━━━━━━━"), 1)
        self.assertIn(
            f'Não encontrou o que queria? <a href="{notify_telegram.PORTAL_URL}">Acesse o portal Todas as Vagas</a>',
            message,
        )
        self.assertNotIn("Modalidade:", message)
        self.assertNotIn("Mercado:", message)

    def test_send_retries_on_429_and_caps_retry_after(self):
        err_body = io.BytesIO(
            json.dumps({"ok": False, "error_code": 429, "parameters": {"retry_after": 999}}).encode("utf-8")
        )
        http_429 = urllib.error.HTTPError(
            "https://api.telegram.org/bot12345:SECRET_TOKEN/sendMessage",
            429,
            "Too Many Requests",
            {},
            err_body,
        )
        responses = [http_429, _FakeHttpResponse({"ok": True})]
        sleeps = []

        def fake_urlopen(_req, timeout=30):
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        with patch.object(notify_telegram.urllib.request, "urlopen", side_effect=fake_urlopen):
            with patch.object(notify_telegram.time, "sleep", side_effect=sleeps.append):
                notify_telegram._send("12345:SECRET_TOKEN", "-1001", "hello")
        self.assertEqual(sleeps, [notify_telegram.MAX_RETRY_AFTER_SECONDS])

    def test_send_redacts_bot_token_in_transport_errors(self):
        token = "123456789:AAFakeSecretTokenValue"
        url_error = urllib.error.URLError(
            f"connection refused for https://api.telegram.org/bot{token}/sendMessage"
        )
        with patch.object(notify_telegram.urllib.request, "urlopen", side_effect=url_error):
            with self.assertRaises(RuntimeError) as ctx:
                notify_telegram._send(token, "-1001", "hello")
        self.assertNotIn(token, str(ctx.exception))
        self.assertIn("bot[redacted]", str(ctx.exception))

    def test_main_incremental_checkpoint_and_test_url(self):
        snap = make_v4_snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            snap_path = tmp_dir / "vagas.json"
            state_path = tmp_dir / "state.json"
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            # Pre-mark first vacancy as already notified
            notify_telegram._write_state(state_path, {"gupy:https://example.com/1"}, snap)

            sent_messages = []
            stdout = io.StringIO()
            with (
                patch.object(notify_telegram, "SNAPSHOT", snap_path),
                patch.object(notify_telegram, "_send", side_effect=lambda _t, _c, m: sent_messages.append(m)),
                patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:tok", "TELEGRAM_CHAT_ID": "-100"}),
                patch.object(sys, "argv", ["notify_telegram.py", "--state-file", str(state_path)]),
                redirect_stdout(stdout),
            ):
                notify_telegram.main()

            self.assertEqual(len(sent_messages), 1)
            self.assertNotIn("Engenheiro de Software", sent_messages[0])
            self.assertIn("Auditor Interno", sent_messages[0])
            self.assertEqual(
                notify_telegram._load_state(state_path),
                {
                    "gupy:https://example.com/1",
                    "ey:https://example.com/2",
                    "greenhouse:https://example.com/3",
                },
            )

            # --test-url --dry-run does not alter state and prints formatted vacancy
            stdout_test = io.StringIO()
            with (
                patch.object(notify_telegram, "SNAPSHOT", snap_path),
                patch.object(
                    sys,
                    "argv",
                    ["notify_telegram.py", "--dry-run", "--test-url", "https://example.com/1"],
                ),
                redirect_stdout(stdout_test),
            ):
                notify_telegram.main()
            self.assertIn("Engenheiro de Software &lt;Python&gt;", stdout_test.getvalue())


if __name__ == "__main__":
    unittest.main()
