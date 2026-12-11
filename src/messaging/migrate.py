"""Applies messaging/migrations/*.sql that this database has not seen yet.

Usage: python -m messaging.migrate

Files run in name order, each in its own transaction together with its row in
messaging_schema_migrations: a file that fails is rolled back whole and stops
the run, and the files before it stay applied.
"""
import sys
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).with_name("migrations")


def migrate(conninfo: str, folder: Path = MIGRATIONS) -> list[str]:
    """Applies the pending files of `folder`; returns their names, without .sql."""
    applied: list[str] = []
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS messaging_schema_migrations ("
            " name text PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT name FROM messaging_schema_migrations")}
        for path in sorted(folder.glob("*.sql")):
            if path.stem in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO messaging_schema_migrations (name) VALUES (%s)", (path.stem,))
            applied.append(path.stem)
    return applied


if __name__ == "__main__":
    from messaging.db import conninfo

    names = migrate(conninfo())
    print(f"messaging: applied {', '.join(names)}" if names else "messaging: no migration to apply")
    sys.exit(0)
