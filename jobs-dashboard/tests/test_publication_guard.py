# -*- coding: utf-8 -*-
"""Guarda de publicação do catálogo e robustez do deploy no pages.yml."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1]
ROOT = DASHBOARD.parent
sys.path.insert(0, str(DASHBOARD))

import publication_guard as guard  # noqa: E402

PAGES = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
LINKEDIN = (ROOT / ".github" / "workflows" / "linkedin-jobs.yml").read_text(encoding="utf-8")


class BlockingPathsTests(unittest.TestCase):
    def test_automatic_data_and_documentation_do_not_block(self):
        changed = [
            "docs/data/linkedin_digest_state.json",
            "ops/OPERATIONS_CHANGELOG.md",
            "README.md",
            "",
        ]
        self.assertEqual(guard.blocking_paths(changed), [])

    def test_code_and_other_files_block(self):
        changed = [
            "jobs-dashboard/sources/gupy.py",
            "docs/data/linkedin_vagas.json",
            ".github/workflows/pages.yml",
            "docs/data/fit-taxonomy.json",
        ]
        self.assertEqual(
            guard.blocking_paths(changed),
            [".github/workflows/pages.yml", "docs/data/fit-taxonomy.json",
             "docs/data/linkedin_vagas.json", "jobs-dashboard/sources/gupy.py"],
        )

    def test_collection_seeds_and_snapshots_are_inputs_not_exemptions(self):
        changed = [
            "jobs-dashboard/data/greenhouse_br_companies.json",
            "jobs-dashboard/data/smartrecruiters_br_companies.json",
            "jobs-dashboard/data/greenhouse_watchlist.json",
            "busca_vagas/inhire_tenants_seed.json",
            "docs/data/greenhouse-watchlist.json",
        ]
        self.assertEqual(guard.blocking_paths(changed), sorted(changed))

    def test_forbidden_data_file_blocks(self):
        changed = ["docs/data/linkedin_digest_state.json"]
        self.assertEqual(
            guard.blocking_paths(changed, forbid=changed), changed
        )


class GuardCommandTests(unittest.TestCase):
    """Um único repositório temporário: base -> só dados -> código."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = Path(cls.tmp.name)
        cls._git("init", "-q")
        cls._git("config", "user.email", "teste@example.com")
        cls._git("config", "user.name", "Teste")
        # Repositório descartável: sem assinatura nem hooks herdados da máquina,
        # senão um commit.gpgsign global espera a senha da chave e trava o teste.
        cls._git("config", "commit.gpgsign", "false")
        cls._git("config", "tag.gpgsign", "false")
        cls._git("config", "core.hooksPath", os.devnull)
        cls._write("jobs-dashboard/pipeline.py", "print('v1')\n")
        cls._write("docs/data/linkedin_digest_state.json", "{}\n")
        cls.base = cls._commit("base")
        cls._write("docs/data/linkedin_digest_state.json", "{\"last\":1}\n")
        cls._write("README.md", "doc\n")
        cls.data_only = cls._commit("dados")
        cls._write("jobs-dashboard/pipeline.py", "print('v2')\n")
        cls.code = cls._commit("codigo")
        cls.cwd = os.getcwd()
        os.chdir(cls.repo)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.cwd)
        cls.tmp.cleanup()

    @classmethod
    def _git(cls, *args):
        return subprocess.run(["git", *args], cwd=cls.repo, check=True,
                              capture_output=True, text=True).stdout.strip()

    @classmethod
    def _write(cls, path, text):
        target = cls.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    @classmethod
    def _commit(cls, message):
        cls._git("add", "-A")
        cls._git("commit", "-q", "-m", message)
        return cls._git("rev-parse", "HEAD")

    def test_same_commit_is_safe(self):
        self.assertEqual(guard.main(["--base", self.base, "--head", self.base]), 0)

    def test_data_only_advance_is_safe(self):
        self.assertEqual(guard.main(["--base", self.base, "--head", self.data_only]), 0)

    def test_code_advance_blocks(self):
        self.assertEqual(guard.main(["--base", self.base, "--head", self.code]), 1)

    def test_forbid_blocks_when_that_data_file_changed(self):
        self.assertEqual(
            guard.main(["--base", self.base, "--head", self.data_only,
                        "--forbid", "docs/data/linkedin_digest_state.json"]), 1)

    def test_unknown_reference_is_an_error(self):
        self.assertEqual(guard.main(["--base", self.base, "--head", "nao-existe"]), 2)


class PagesWorkflowTests(unittest.TestCase):
    def test_pre_publication_check_uses_the_guard(self):
        start = PAGES.index("- name: Confirmar que o código da coleta ainda é o commit disparador")
        step = PAGES[start:PAGES.index("- name: Publicar snapshots no ramo dedicado")]
        self.assertIn('publication_guard.py --base "$GITHUB_SHA" --head origin/main', step)
        self.assertNotIn('!= "$GITHUB_SHA"', step)

    def test_index_commit_is_non_blocking_and_never_overwrites_newer_indexes(self):
        start = PAGES.index("- name: Preservar histórico e fotografia pública")
        step = PAGES[start:PAGES.index("- name: Preparar analisador para o site")]
        self.assertIn("continue-on-error: true", step)
        self.assertIn('--forbid "${index_files[@]}"', step)
        self.assertIn("git worktree add --detach \"$index_worktree\" origin/main", step)
        self.assertNotIn("não faremos rebase silencioso", step)

    def test_inhire_failed_builder_discards_restored_staging_before_catalog_pipeline(self):
        restore_start = PAGES.index("- name: Restaurar cache de detalhes InHire")
        start = PAGES.index("- name: Coletar a InHire", restore_start)
        end = PAGES.index("- name: Restaurar cache de páginas Sólides", start)
        inhire_steps = PAGES[restore_start:end]
        self.assertIn("uses: actions/cache/restore@", inhire_steps)
        self.assertNotIn("uses: actions/cache@", inhire_steps)
        self.assertIn("id: inhire-build", inhire_steps)
        self.assertIn("steps.inhire-build.outcome", inhire_steps)
        self.assertIn('"$INHIRE_BUILD_OUTCOME" != "success"', inhire_steps)
        cleanup_command = "rm -f -- jobs-dashboard/data/inhire/vagas.json jobs-dashboard/data/inhire/meta.json"
        self.assertIn(cleanup_command, inhire_steps)
        self.assertIn("id: inhire-validation", inhire_steps)
        self.assertIn("always() && steps.inhire-validation.outcome == 'failure'", inhire_steps)
        self.assertEqual(inhire_steps.count(cleanup_command), 2)
        save_start = inhire_steps.index("- name: Salvar cache de detalhes InHire")
        save_step = inhire_steps[save_start:]
        self.assertIn("uses: actions/cache/save@", save_step)
        self.assertIn("steps.inhire-build.outcome == 'success'", save_step)
        self.assertIn("steps.inhire-validation.outcome == 'success'", save_step)
        self.assertIn("hashFiles('jobs-dashboard/data/inhire/vagas.json') != ''", save_step)
        self.assertIn("${{ github.run_attempt }}", save_step)
        self.assertLess(end, PAGES.index("- name: Coletar, normalizar e consolidar todos os portais"))

    def test_both_deploys_wait_for_the_artifact_and_retry_once(self):
        self.assertEqual(PAGES.count("- name: Aguardar o artefato do Pages na API"), 2)
        self.assertEqual(PAGES.count("id: deployment-retry"), 2)
        self.assertEqual(PAGES.count("if: steps.deployment.outcome == 'failure'"), 4)
        self.assertEqual(
            PAGES.count("url: ${{ steps.deployment.outputs.page_url || "
                        "steps.deployment-retry.outputs.page_url }}"),
            2,
        )

    def test_pages_protects_fit_on_linkedin_only_and_does_not_publish_glassdoor_cache(self):
        interface_job = PAGES.split("publicar-interface:", 1)[1].split("atualizar:", 1)[0]
        self.assertIn("git archive origin/public-data data/vagas.json data/fit.json | tar -x -C docs", interface_job)
        self.assertNotIn("git archive origin/public-data data | tar -x -C docs", interface_job)

        collect_step = PAGES.split("- name: Coletar, normalizar e consolidar todos os portais", 1)[1].split(
            "- name: Salvar checkpoints da coleta", 1
        )[0]
        self.assertIn("cp .previous-fit.json docs/data/fit.json", collect_step)
        self.assertIn("python jobs-dashboard/pipeline.py --sources linkedin --max-age-months 2", collect_step)
        self.assertNotIn("pipeline_fit.py --sources linkedin", collect_step)

        fit_step = PAGES.split("- name: Validar índice de aderência", 1)[1].split(
            "- name: Preservar último índice de aderência válido", 1
        )[0]
        self.assertIn('FIT_MIN_ENTRIES: "1"', fit_step)
        self.assertIn('PREVIOUS_FIT_PATH: ".previous-fit.json"', fit_step)

    def test_guard_runs_before_history_data_publication(self):
        guard_pos = PAGES.index("- name: Confirmar que o código da coleta ainda é o commit disparador")
        history_pos = PAGES.index("- name: Publicar banco histórico no ramo dedicado")
        self.assertLess(guard_pos, history_pos)

    def test_data_branches_use_orphan_commits_and_shallow_fetches(self):
        self.assertIn(
            'bash tools/publish_orphan_commit.sh "$data_worktree" history-data',
            PAGES,
        )
        self.assertIn(
            'bash tools/publish_orphan_commit.sh "$data_worktree" public-data',
            PAGES,
        )

        glassdoor = (ROOT / ".github" / "workflows" / "glassdoor-daily.yml").read_text(encoding="utf-8")
        self.assertIn(
            'bash tools/publish_orphan_commit.sh "$data_worktree" public-data',
            glassdoor,
        )

        merge_wf = (ROOT / ".github" / "workflows" / "merge-dynamic-portals.yml").read_text(encoding="utf-8")
        self.assertIn("fetch-depth: 1", merge_wf)
        self.assertNotIn("fetch-depth: 0", merge_wf)
        self.assertNotIn("git fetch --no-tags origin history-data", merge_wf)
        self.assertNotIn("git fetch --no-tags origin public-data", merge_wf)
        self.assertNotIn("git archive origin/public-data data | tar -x -C docs", merge_wf)
        self.assertIn(
            'bash tools/publish_orphan_commit.sh "$data_worktree" history-data',
            merge_wf,
        )
        self.assertIn(
            'bash tools/publish_orphan_commit.sh "$data_worktree" public-data',
            merge_wf,
        )

        for wf_name in ("fit-ci.yml", "ux-preview.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            with self.subTest(workflow=wf_name):
                self.assertIn("--depth=1", text)
                self.assertIn("git archive origin/public-data data/vagas.json data/fit.json | tar -x -C docs", text)


class LinkedInPublicationConcurrencyTests(unittest.TestCase):
    def test_collection_can_overlap_catalog_but_snapshot_publish_waits(self):
        normalized = LINKEDIN.replace("\r\n", "\n")
        jobs_start = normalized.index("\njobs:\n")
        collect_start = normalized.index("  collect-linkedin:", jobs_start)
        publish_start = normalized.index("  publish-linkedin:", collect_start)
        collect_job = normalized[collect_start:publish_start]
        publish_job = normalized[publish_start:]
        workflow_header = normalized[:jobs_start]
        pages_header = PAGES.split("\njobs:", 1)[0]

        self.assertIn("group: linkedin-collection", workflow_header)
        self.assertIn("queue: max", workflow_header)
        self.assertIn("group: catalog-publication", pages_header)
        self.assertNotIn("catalog-publication", collect_job)
        self.assertNotIn("git push origin HEAD:main", collect_job)
        self.assertIn("actions/upload-artifact@", collect_job)
        self.assertIn("needs: collect-linkedin", publish_job)
        self.assertIn("group: catalog-publication", publish_job)
        self.assertIn("queue: max", publish_job)
        self.assertIn("actions/download-artifact@", publish_job)
        self.assertIn("git push origin HEAD:main", publish_job)
        self.assertIn('"event_type":"linkedin_refresh"', publish_job)
        baseline_marker = "- name: Sincronizar snapshot-base da main"
        self.assertIn(baseline_marker, collect_job)
        baseline_start = collect_job.index(baseline_marker)
        collection_start = collect_job.index("- name: Executar coleta pública do LinkedIn")
        baseline_step = collect_job[baseline_start:collection_start]
        self.assertIn("git fetch --depth=1 --no-tags origin main", baseline_step)
        self.assertIn(
            "git show origin/main:docs/data/linkedin_vagas.json > docs/data/linkedin_vagas.json",
            baseline_step,
        )
        self.assertLess(baseline_start, collection_start)
        self.assertIn(baseline_step, collect_job)
        self.assertLess(
            collect_job.index(baseline_step),
            collect_job.index("- name: Executar coleta pública do LinkedIn"),
        )

class OrphanPublishScriptTests(unittest.TestCase):
    """Garante que tools/publish_orphan_commit.sh mantém 1 commit órfão e valida lease."""

    def _run_git(self, cwd, *args):
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def test_orphan_publish_keeps_single_commit_and_rejects_stale_lease(self):
        script = ROOT / "tools" / "publish_orphan_commit.sh"
        self.assertTrue(script.is_file(), "tools/publish_orphan_commit.sh ausente")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            work = base / "work"
            self._run_git(base, "init", "--bare", "-q", str(remote))
            self._run_git(base, "clone", "-q", str(remote), str(work))
            self._run_git(work, "config", "commit.gpgsign", "false")
            self._run_git(work, "config", "core.hooksPath", os.devnull)

            data_file = work / "data" / "vagas.json"
            data_file.parent.mkdir(parents=True, exist_ok=True)
            for idx in range(1, 4):
                self._run_git(
                    work,
                    "fetch",
                    "--depth=1",
                    "--no-tags",
                    "origin",
                    "+refs/heads/public-data:refs/remotes/origin/public-data",
                ) if idx > 1 else None
                data_file.write_text(f'{{"version": {idx}}}\n', encoding="utf-8")
                self._run_git(work, "add", "data/vagas.json")
                result = subprocess.run(
                    ["bash", str(script), str(work), "public-data", f"Snapshot {idx}"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

            count = int(self._run_git(remote, "rev-list", "--count", "refs/heads/public-data"))
            self.assertEqual(count, 1)
            latest = self._run_git(remote, "show", "refs/heads/public-data:data/vagas.json")
            self.assertEqual(latest, '{"version": 3}')

            # Um segundo escritor publica no remoto sem que `work` faça fetch:
            # a lease de `work` fica desatualizada e deve rejeitar a sobrescrita.
            work2 = base / "work2"
            self._run_git(base, "clone", "-q", str(remote), str(work2))
            self._run_git(work2, "config", "commit.gpgsign", "false")
            self._run_git(work2, "config", "core.hooksPath", os.devnull)
            self._run_git(
                work2,
                "fetch",
                "--depth=1",
                "--no-tags",
                "origin",
                "+refs/heads/public-data:refs/remotes/origin/public-data",
            )
            data_file2 = work2 / "data" / "vagas.json"
            data_file2.parent.mkdir(parents=True, exist_ok=True)
            data_file2.write_text('{"version": 4}\n', encoding="utf-8")
            self._run_git(work2, "add", "data/vagas.json")
            concurrent = subprocess.run(
                ["bash", str(script), str(work2), "public-data", "Concurrent write"],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(concurrent.returncode, 0, concurrent.stderr)

            data_file.write_text('{"version": 99}\n', encoding="utf-8")
            self._run_git(work, "add", "data/vagas.json")
            stale = subprocess.run(
                ["bash", str(script), str(work), "public-data", "Stale write"],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(stale.returncode, 0)
            after = self._run_git(remote, "show", "refs/heads/public-data:data/vagas.json")
            self.assertEqual(after, '{"version": 4}')


if __name__ == "__main__":
    unittest.main()
