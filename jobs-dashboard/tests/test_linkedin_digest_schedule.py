# -*- coding: utf-8 -*-
"""Travas de agenda do digest diário do LinkedIn (sem rede)."""
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS = REPO_ROOT / "tools"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
sys.path.insert(0, str(TOOLS))

import publish_linkedin_daily as daily  # noqa: E402


class _NetworkCalled(Exception):
    pass


def _fixed_now(year, month, day, hour, minute):
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(year, month, day, hour, minute, tzinfo=tz)

    return _FixedDateTime


class DailyDigestWeekdayGuardTests(unittest.TestCase):
    def _run(self, now_cls, **kwargs):
        with patch.object(daily, "datetime", now_cls), \
             patch.object(daily, "is_already_posted_today", return_value=False), \
             patch.object(daily.urllib.request, "urlopen", side_effect=_NetworkCalled):
            return daily.publish_daily(dry_run=True, **kwargs)

    def test_saturday_inside_window_exits_without_network(self):
        # 14/11/2026 é sábado; 19h00 BRT está dentro da janela de horário.
        self.assertEqual(self._run(_fixed_now(2026, 11, 14, 19, 0)), 0)

    def test_sunday_inside_window_exits_without_network(self):
        self.assertEqual(self._run(_fixed_now(2026, 11, 15, 19, 0)), 0)

    def test_weekday_inside_window_reaches_catalog(self):
        # 16/11/2026 é segunda-feira: segue para buscar o catálogo.
        with self.assertRaises(_NetworkCalled):
            self._run(_fixed_now(2026, 11, 16, 19, 0))

    def test_force_bypasses_weekend_guard(self):
        with self.assertRaises(_NetworkCalled):
            self._run(_fixed_now(2026, 11, 14, 19, 0), force=True)


class DigestTriggerFanOutTests(unittest.TestCase):
    """O recuperador encadeado não deve acionar os digests em duplicidade."""

    def test_digests_do_not_chain_on_catchup_workflow(self):
        for name in (
            "linkedin-daily-digest.yml",
            "linkedin-morning-desperta.yml",
            "linkedin-weekly-digest.yml",
        ):
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            triggers = text.split("workflow_run:", 1)[1].split("workflow_dispatch:", 1)[0]
            with self.subTest(workflow=name):
                self.assertIn('"Atualizar vagas multiportal e publicar GitHub Pages"', triggers)
                self.assertNotIn("recuperar agenda perdida", triggers)
                self.assertIn("group: linkedin-digest-state", text)


class WeeklyDigestWindowTests(unittest.TestCase):
    def _run_weekly(self, now_cls, **kwargs):
        import publish_linkedin_weekly as weekly

        with patch.object(weekly, "datetime", now_cls), \
             patch.object(weekly, "is_already_posted_this_week", return_value=False), \
             patch.object(weekly.urllib.request, "urlopen", side_effect=_NetworkCalled):
            return weekly.publish_weekly(dry_run=True, **kwargs)

    def test_friday_evening_reaches_catalog(self):
        # 04/12/2026 é sexta-feira às 19h16 BRT.
        with self.assertRaises(_NetworkCalled):
            self._run_weekly(_fixed_now(2026, 12, 4, 19, 16))

    def test_saturday_morning_fallback_reaches_catalog(self):
        # 05/12/2026 é sábado às 01h00 BRT (cron atrasado de sexta à noite).
        with self.assertRaises(_NetworkCalled):
            self._run_weekly(_fixed_now(2026, 12, 5, 1, 0))

    def test_saturday_afternoon_exits_without_network(self):
        self.assertEqual(self._run_weekly(_fixed_now(2026, 12, 5, 13, 0)), 0)


if __name__ == "__main__":
    unittest.main()
