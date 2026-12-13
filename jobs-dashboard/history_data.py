"""Restore the authoritative history and reject publication based on stale history."""
import argparse
from contextlib import closing
import gzip
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path


REF = "refs/remotes/origin/history-data"
REFSPEC = "+refs/heads/history-data:" + REF


def git(*args, **kwargs):
    return subprocess.run(["git", *args], check=True, **kwargs)


def fetch_revision():
    git("fetch", "--depth=1", "--no-tags", "origin", REFSPEC)
    return git("rev-parse", "--verify", REF, capture_output=True, text=True).stdout.strip()


def restore(destination, marker):
    revision = fetch_revision()
    destination, marker = Path(destination), Path(marker)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        compressed = Path(directory) / "history.gz"
        restored = Path(directory) / "history.db"
        with compressed.open("wb") as output:
            git("show", f"{revision}:data/jobs.db.gz", stdout=output)
        with gzip.open(compressed, "rb") as source, restored.open("wb") as output:
            shutil.copyfileobj(source, output)
        with closing(sqlite3.connect(f"{restored.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            result = conn.execute("PRAGMA quick_check").fetchone()
            if result != ("ok",):
                raise RuntimeError(f"Banco histórico inválido: {result}")
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
                raise RuntimeError("Banco histórico não contém tabela jobs")
        os.replace(restored, destination)
    marker.write_text(revision + "\n", encoding="ascii")
    print(f"Banco histórico restaurado de {revision}")


def check(marker):
    expected = Path(marker).read_text(encoding="ascii").strip()
    actual = fetch_revision()
    if actual != expected:
        raise RuntimeError(f"history-data mudou durante a coleta: {expected} -> {actual}")
    print(f"history-data permanece em {actual}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("restore", "check"))
    parser.add_argument("--db", default="jobs-dashboard/data/jobs.db")
    parser.add_argument("--marker", default=".history-data-base-sha")
    args = parser.parse_args()
    if args.action == "restore":
        restore(args.db, args.marker)
    else:
        check(args.marker)


if __name__ == "__main__":
    main()
