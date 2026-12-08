# -*- coding: utf-8 -*-
"""Regressão de hardening de segurança dos workflows GitHub Actions e supply chain."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "jobs-dashboard"))

import glassdoor_common  # noqa: E402

UNTRUSTED_RUN_EXPR = re.compile(
    r"\$\{\{\s*(?:inputs\.|steps\.[^}]*\.outputs\.|github\.token\b)"
)
USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.MULTILINE)
SHA40_REF_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def _extract_run_blocks(text: str) -> list[tuple[int, str]]:
    """Return (start_line, block_text) for every `run:` scalar in a workflow."""
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        match = re.match(r"^(\s*)(?:-\s*)?run:\s*(.*)$", line)
        if not match:
            idx += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        if rest in {"|", "|-", "|+", ">", ">-", ">+"}:
            start_line = idx + 1
            idx += 1
            body: list[str] = []
            while idx < len(lines):
                current = lines[idx]
                if current.strip() == "":
                    body.append(current)
                    idx += 1
                    continue
                cur_indent = len(current) - len(current.lstrip(" "))
                if cur_indent <= indent:
                    break
                body.append(current)
                idx += 1
            blocks.append((start_line, "\n".join(body)))
        else:
            blocks.append((idx + 1, rest))
            idx += 1
    return blocks


class WorkflowSecurityHardeningTests(unittest.TestCase):
    def test_no_untrusted_expressions_interpolated_inside_run_blocks(self):
        offenders: list[str] = []
        for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            for start_line, block in _extract_run_blocks(text):
                for offset, line in enumerate(block.splitlines()):
                    if UNTRUSTED_RUN_EXPR.search(line):
                        offenders.append(f"{path.name}:{start_line + offset}: {line.strip()}")
        self.assertEqual(
            offenders,
            [],
            "Expressões de inputs/outputs/token interpoladas diretamente em run:",
        )

    def test_all_github_actions_are_pinned_to_full_commit_sha(self):
        unpinned: list[str] = []
        for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            for match in USES_RE.finditer(text):
                ref = match.group(1)
                if ref.startswith("./"):
                    continue
                if not SHA40_REF_RE.fullmatch(ref):
                    unpinned.append(f"{path.name}: {ref}")
        self.assertEqual(unpinned, [], "Actions não pinadas por SHA-40")

    def test_workflows_use_deterministic_npm_ci_and_lockfile_exists(self):
        lockfile = ROOT / "package-lock.json"
        self.assertTrue(lockfile.is_file(), "package-lock.json ausente")
        lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
        self.assertGreaterEqual(int(lock_data.get("lockfileVersion") or 0), 2)
        for path in sorted(WORKFLOWS_DIR.glob("*.yml")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(workflow=path.name):
                self.assertNotIn("--package-lock=false", text)

    def test_pages_interface_job_uses_read_only_contents_permission(self):
        pages = (WORKFLOWS_DIR / "pages.yml").read_text(encoding="utf-8")
        interface_job = pages.split("publicar-interface:", 1)[1].split("atualizar-e-publicar:", 1)[0]
        self.assertIn("permissions:", interface_job)
        self.assertIn("contents: read", interface_job)
        self.assertNotIn("contents: write", interface_job)

    def test_glassdoor_omkar_container_is_sandboxed(self):
        workflow = (WORKFLOWS_DIR / "glassdoor-daily.yml").read_text(encoding="utf-8")
        for flag in (
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory=1g",
            "--cpus=1",
        ):
            with self.subTest(flag=flag):
                self.assertIn(flag, workflow)

    def test_catalog_ci_covers_push_main_and_operational_directories(self):
        workflow = (WORKFLOWS_DIR / "catalog-ci.yml").read_text(encoding="utf-8")
        self.assertIn("push:", workflow)
        self.assertIn("branches: [main]", workflow)
        for path_glob in ('"tools/**"', '"ops/**"', '"busca_vagas/**"'):
            with self.subTest(path=path_glob):
                self.assertIn(path_glob, workflow)
        self.assertIn("tools/publish_orphan_commit.sh", workflow)

    def test_glassdoor_redacts_bearer_tokens_and_uses_safe_error_everywhere(self):
        redacted = glassdoor_common._safe_error(
            "HTTP 401 Authorization: Bearer secret-abc-123 https://host/?token=xyz"
        )
        self.assertNotIn("secret-abc-123", redacted)
        self.assertNotIn("xyz", redacted)
        self.assertIn("[url-redacted]", redacted)

        source = (ROOT / "jobs-dashboard" / "glassdoor.py").read_text(encoding="utf-8")
        self.assertNotIn('print(f"  [{profile_id}] aviso: {error}")', source)
        self.assertNotIn('print(f"  [HasData:{query_id}] aviso: {error}")', source)


if __name__ == "__main__":
    unittest.main()
