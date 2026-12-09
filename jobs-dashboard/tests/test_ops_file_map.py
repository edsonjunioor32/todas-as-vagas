# -*- coding: utf-8 -*-
"""Guarda de CI para a regra do AGENTS.md: mapa arquivo a arquivo 100% sincronizado."""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG_PATH = ROOT / "ops" / "OPERATIONS_CHANGELOG.md"
MAP_HEADING = "## Mapa dos arquivos rastreados"
BULLET_RE = re.compile(r"^- `([^`]+)`\s+—\s+\S")
SCOPE_COUNT_RE = re.compile(r"Escopo:\s*(\d+)\s+arquivos\s+rastreados")


def _extract_file_map_section(text: str) -> str:
    start = text.find(MAP_HEADING)
    if start < 0:
        raise AssertionError(f"Cabeçalho {MAP_HEADING!r} não encontrado em {CHANGELOG_PATH}")
    body = text[start + len(MAP_HEADING):]
    next_h2 = re.search(r"^##\s+", body, re.MULTILINE)
    return body[:next_h2.start()] if next_h2 else body


class OpsFileMapParityTests(unittest.TestCase):
    def test_operations_changelog_file_map_matches_git_ls_files_exactly(self):
        tracked = subprocess.check_output(
            ["git", "ls-files"],
            cwd=ROOT,
            text=True,
        ).splitlines()
        tracked_set = set(tracked)

        text = CHANGELOG_PATH.read_text(encoding="utf-8")
        section = _extract_file_map_section(text)
        entries = [
            match.group(1)
            for line in section.splitlines()
            if (match := BULLET_RE.match(line))
        ]
        self.assertGreater(len(entries), 100, "Mapa de arquivos vazio ou truncado")

        duplicates = sorted(path for path in set(entries) if entries.count(path) > 1)
        self.assertEqual(duplicates, [], f"Entradas duplicadas no mapa: {duplicates}")

        mapped_set = set(entries)
        missing = sorted(tracked_set - mapped_set)
        stale = sorted(mapped_set - tracked_set)
        self.assertEqual(
            missing,
            [],
            f"Arquivos rastreados ausentes em ops/OPERATIONS_CHANGELOG.md: {missing}",
        )
        self.assertEqual(
            stale,
            [],
            f"Entradas obsoletas em ops/OPERATIONS_CHANGELOG.md: {stale}",
        )

        count_match = SCOPE_COUNT_RE.search(section)
        self.assertIsNotNone(count_match, "Contagem 'Escopo: N arquivos rastreados' ausente")
        self.assertEqual(
            int(count_match.group(1)),
            len(tracked_set),
            "Contagem no cabeçalho do mapa diverge de git ls-files",
        )


if __name__ == "__main__":
    unittest.main()
