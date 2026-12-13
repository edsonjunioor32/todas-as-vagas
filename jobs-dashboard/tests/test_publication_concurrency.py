import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class PublicationConcurrencyTests(unittest.TestCase):
    def test_history_restore_and_publication_use_the_same_authoritative_revision(self):
        for name in ("pages.yml", "merge-dynamic-portals.yml"):
            with self.subTest(workflow=name):
                workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                self.assertNotIn("jobs-db-v1-", workflow)
                self.assertIn("python3 jobs-dashboard/history_data.py restore", workflow)
                self.assertIn("python3 jobs-dashboard/history_data.py check", workflow)
                self.assertLess(workflow.index("history_data.py restore"), workflow.index("history_data.py check"))
                self.assertLess(workflow.index("history_data.py check"), workflow.index('publish_orphan_commit.sh "$data_worktree" history-data'))
    def test_every_catalog_writer_uses_the_same_queued_publication_lock(self):
        for name in (
            "pages.yml",
            "merge-dynamic-portals.yml",
            "telegram.yml",
        ):
            with self.subTest(workflow=name):
                workflow = (ROOT / ".github" / "workflows" / name).read_text(
                    encoding="utf-8"
                )
                self.assertIn("group: catalog-publication", workflow)
                self.assertIn("queue: max", workflow)
                self.assertNotIn("cancel-in-progress: true", workflow)


if __name__ == "__main__":
    unittest.main()
