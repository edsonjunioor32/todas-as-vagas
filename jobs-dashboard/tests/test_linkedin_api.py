# -*- coding: utf-8 -*-
"""Testes unitários para o módulo tools/linkedin_api.py e ferramentas correlatas."""
import io
import json
import os
import sys
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import linkedin_api  # noqa: E402
import publish_linkedin_daily as pld  # noqa: E402


def make_http_error(code: int, body: bytes = b"{}") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://api.linkedin.com/rest/posts",
        code,
        "error",
        Message(),
        io.BytesIO(body),
    )


class LinkedInAPITests(unittest.TestCase):
    def test_commentary_is_sent_as_plain_text_without_backslash_escapes(self):
        # Regressão 2026-12-30: escapes do Little Text Format apareceram
        # visíveis no post publicado ("\\(30/12/2026\\)"). O texto final
        # enviado à API deve ser exatamente o texto composto, sem barras.
        raw = (
            "Desperta Vagas — Edição de Hoje (30/12/2026)\n"
            "formatos (Remotas, Híbridas e Presenciais): [Vagas] {Senior} "
            "| Remote <Tag> @Corp *destaque* _sublinhado_ ~risco~ "
            "C# .NET - Pleno! https://exemplo.com/vaga?utm_source=linkedin "
            "#TodasAsVagas \\path"
        )
        mock_resp = MagicMock()
        mock_resp.headers = {"x-restli-id": "urn:li:share:999888777"}
        mock_resp.__enter__.return_value = mock_resp
        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            linkedin_api.create_post(commentary=raw, token="tok")
        req = mock_urlopen.call_args[0][0]
        payload = json.loads(req.data.decode("utf-8"))
        self.assertEqual(payload["commentary"], raw)
        self.assertNotIn("\\(", payload["commentary"])
        self.assertNotIn("\\[", payload["commentary"])

    def test_create_post_sends_plain_commentary_and_headers(self):
        token = "test_token_123"
        raw_commentary = "Vagas do Dia (17/11/2026)"

        mock_resp = MagicMock()
        mock_resp.headers = {"x-restli-id": "urn:li:share:999888777"}
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            urn = linkedin_api.create_post(
                commentary=raw_commentary,
                token=token,
            )
            self.assertEqual(urn, "urn:li:share:999888777")
            self.assertEqual(mock_urlopen.call_count, 1)

            req = mock_urlopen.call_args[0][0]
            self.assertEqual(req.headers.get("Authorization"), "Bearer test_token_123")
            self.assertEqual(req.headers.get("X-restli-protocol-version"), "2.0.0")
            self.assertEqual(req.headers.get("Linkedin-version"), "202611")

            payload = json.loads(req.data.decode("utf-8"))
            # Commentary vai como texto puro, sem barras de escape
            self.assertEqual(payload["commentary"], raw_commentary)

    def test_delete_post_encodes_urn_and_calls_delete_method(self):
        token = "test_token_123"
        post_urn = "urn:li:share:7528575670092800001"

        mock_resp = MagicMock()
        mock_resp.status = 204
        mock_resp.__enter__.return_value = mock_resp

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            result = linkedin_api.delete_post(post_urn, token)
            self.assertTrue(result)

            req = mock_urlopen.call_args[0][0]
            self.assertEqual(req.get_method(), "DELETE")
            self.assertIn("urn%3Ali%3Ashare%3A7528575670092800001", req.full_url)
            self.assertEqual(req.headers.get("Authorization"), "Bearer test_token_123")

    def test_delete_post_returns_true_on_404(self):
        token = "test_token_123"
        post_urn = "urn:li:share:already_deleted"

        with patch("urllib.request.urlopen", side_effect=make_http_error(404)):
            result = linkedin_api.delete_post(post_urn, token)
            self.assertTrue(result)

    def test_delete_post_raises_on_500(self):
        token = "test_token_123"
        post_urn = "urn:li:share:err"

        with patch("urllib.request.urlopen", side_effect=make_http_error(500, b'{"message":"Internal Error"}')):
            with self.assertRaises(linkedin_api.LinkedInAPIError):
                linkedin_api.delete_post(post_urn, token)


class PublishDailyIntegrationTests(unittest.TestCase):
    def test_publish_daily_delete_urn_integration(self):
        fake_jobs = [
            {"title": f"Dev {i}", "company": f"Corp {i}", "url": f"https://gupy.io/{i}", "cleaned_title": f"Dev {i}"}
            for i in range(12)
        ]
        with patch.dict(os.environ, {"LINKEDIN_ACCESS_TOKEN": "valid_token"}), \
             patch("linkedin_api.delete_post", return_value=True) as mock_delete, \
             patch("linkedin_api.publish_to_linkedin", autospec=True, return_value="urn:li:share:new_post"), \
             patch("publish_linkedin_daily.select_daily_vacancies", return_value=fake_jobs), \
             patch("urllib.request.urlopen") as mock_url:

            # Mock snapshot fetch
            mock_url.return_value.__enter__.return_value.read.return_value = b"{}"

            # Mock state saving
            with patch("publish_linkedin_daily.save_state"):
                code = pld.publish_daily(
                    force=True,
                    delete_urn="urn:li:share:7528575670092800001"
                )
                self.assertEqual(code, 0)
                mock_delete.assert_called_once_with("urn:li:share:7528575670092800001", "valid_token")

    def test_publish_to_linkedin_forwards_media_title(self):
        with patch("linkedin_api.upload_image", return_value="urn:li:image:123") as mock_upload, \
             patch("linkedin_api.create_post", return_value="urn:li:share:456") as mock_create:
            urn = linkedin_api.publish_to_linkedin(
                commentary="Texto",
                image_path_or_url="card.jpg",
                token="tok",
                media_title="Desperta Vagas - Todas as Vagas",
            )
        self.assertEqual(urn, "urn:li:share:456")
        mock_upload.assert_called_once_with("card.jpg", "tok", linkedin_api.DEFAULT_ORG_URN)
        mock_create.assert_called_once_with(
            commentary="Texto",
            image_urn="urn:li:image:123",
            token="tok",
            org_urn=linkedin_api.DEFAULT_ORG_URN,
            media_title="Desperta Vagas - Todas as Vagas",
        )

    def test_morning_and_weekly_native_publish_match_real_signature(self):
        import publish_linkedin_morning as plm
        import publish_linkedin_weekly as plw

        fake_jobs = [
            {
                "title": f"Gerente Engenharia {i}",
                "company": f"Corp {i}",
                "url": f"https://gupy.io/{i}",
                "cleaned_title": f"Gerente Engenharia {i}",
                "location_formatted": "100% Remoto",
                "is_remote": True,
            }
            for i in range(6)
        ]

        with patch.dict(os.environ, {"LINKEDIN_ACCESS_TOKEN": "valid_token"}, clear=False), \
             patch("linkedin_api.publish_to_linkedin", autospec=True, return_value="urn:li:share:morning") as mock_pub, \
             patch.object(plm, "select_morning_vacancies", return_value=fake_jobs), \
             patch.object(plm, "mark_posted_this_morning") as mock_mark, \
             patch("urllib.request.urlopen") as mock_url:
            os.environ.pop("MAKE_LINKEDIN_WEBHOOK_URL", None)
            mock_url.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertEqual(plm.publish_morning(force=True), 0)
            mock_pub.assert_called_once()
            mock_mark.assert_called_once()

        with patch.dict(os.environ, {"LINKEDIN_ACCESS_TOKEN": "valid_token"}, clear=False), \
             patch("linkedin_api.publish_to_linkedin", autospec=True, return_value="urn:li:share:weekly") as mock_pub, \
             patch.object(plw, "select_weekly_vacancies", return_value=fake_jobs), \
             patch.object(plw, "mark_posted_this_week") as mock_mark, \
             patch("urllib.request.urlopen") as mock_url:
            os.environ.pop("MAKE_LINKEDIN_WEBHOOK_URL", None)
            mock_url.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertEqual(plw.publish_weekly(force=True), 0)
            mock_pub.assert_called_once()
            mock_mark.assert_called_once()

    def test_compose_digests_handle_empty_vacancies_without_unbound_error(self):
        import publish_linkedin_morning as plm
        import publish_linkedin_weekly as plw
        from datetime import date

        today = date(2026, 12, 8)
        self.assertIsInstance(pld.compose_daily_digest([], today), str)
        self.assertIsInstance(plm.compose_morning_digest([], today), str)
        self.assertIsInstance(plw.compose_weekly_digest([], today), str)

    def test_weekly_idempotency_matches_same_iso_week_across_different_days(self):
        import publish_linkedin_weekly as plw
        from datetime import date

        with patch.object(plw, "load_state", return_value={"last_weekly_posted_date": "2026-12-04"}):
            # 2026-12-04 (sexta) e 2026-12-05 (sábado) pertencem à mesma semana ISO (2026, W49).
            self.assertTrue(plw.is_already_posted_this_week(date(2026, 12, 5)))
            # 2026-12-11 (sexta seguinte) é W50.
            self.assertFalse(plw.is_already_posted_this_week(date(2026, 12, 11)))

    def test_weekly_select_enforces_days_window_and_deduplicates_posted_jobs(self):
        import publish_linkedin_weekly as plw
        from datetime import date

        snapshot = {
            "dict": {
                "source": ["gupy"],
                "company": ["Empresa A", "Empresa B", "Empresa C"],
                "area": ["Tech"],
                "seniority": ["Senior"],
                "work_model": ["remote"],
                "market": ["BR"],
                "country": ["BR"],
            },
            "jobs": {
                "title": ["Head de Engenharia", "Diretor de Produto", "Gerente de Dados"],
                "url": [
                    "https://a.gupy.io/jobs/1",
                    "https://b.gupy.io/jobs/2",
                    "https://c.gupy.io/jobs/3",
                ],
                "city": ["Remoto", "Remoto", "Remoto"],
                "pub": ["2026-12-03", "2026-11-01", "2026-12-04"],
                "seen": ["2026-12-04", "2026-11-02", "2026-12-04"],
                "src": [0, 0, 0],
                "cmp": [0, 1, 2],
                "area": [0, 0, 0],
                "sen": [0, 0, 0],
                "wm": [0, 0, 0],
                "mk": [0, 0, 0],
                "co": [0, 0, 0],
            },
        }
        state = {
            "posted_job_urls": ["https://a.gupy.io/jobs/1"],
            "posted_job_signatures": [],
        }
        with patch.object(plw, "load_state", return_value=state):
            selected = plw.select_weekly_vacancies(
                snapshot, target_count=12, days_window=7, today=date(2026, 12, 4)
            )
        self.assertEqual([item["url"] for item in selected], ["https://c.gupy.io/jobs/3"])

    def test_daily_does_not_delete_urn_if_snapshot_fetch_fails(self):
        with patch.dict(os.environ, {"LINKEDIN_ACCESS_TOKEN": "valid_token"}), \
             patch("linkedin_api.delete_post", return_value=True) as mock_delete, \
             patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaises(urllib.error.URLError):
                pld.publish_daily(force=True, delete_urn="urn:li:share:old")
        mock_delete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
