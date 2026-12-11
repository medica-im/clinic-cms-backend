"""The messaging package's schema, applied without Django.

messaging is not a Django app: its tables come from numbered .sql files that
`python -m messaging.migrate` applies, each in its own transaction, recording
what it applied in messaging_schema_migrations. Run on every deploy, right after
`manage.py migrate`, it must apply only what is new, and a file that fails must
leave nothing half done.
"""

from pathlib import Path

import psycopg
import pytest

from messaging.migrate import MIGRATIONS, migrate


def _files(tmp_path: Path, **files: str) -> Path:
    for name, sql in files.items():
        (tmp_path / f"{name}.sql").write_text(sql)
    return tmp_path


def _tables(conninfo: str) -> set[str]:
    with psycopg.connect(conninfo) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        ).fetchall()
    return {r[0] for r in rows}


def _applied(conninfo: str) -> list[str]:
    with psycopg.connect(conninfo) as conn:
        return [r[0] for r in conn.execute("SELECT name FROM messaging_schema_migrations ORDER BY name")]


def test_applies_each_file_in_name_order_and_records_it(pg_schema, tmp_path):
    folder = _files(
        tmp_path,
        **{
            "0002_b": "ALTER TABLE a ADD COLUMN y int",
            "0001_a": "CREATE TABLE a (x int)",
        },
    )

    assert migrate(pg_schema, folder) == ["0001_a", "0002_b"]
    assert _applied(pg_schema) == ["0001_a", "0002_b"]


def test_a_second_run_applies_nothing(pg_schema, tmp_path):
    folder = _files(tmp_path, **{"0001_a": "CREATE TABLE a (x int)"})
    migrate(pg_schema, folder)

    assert migrate(pg_schema, folder) == []


def test_a_new_file_is_applied_alone(pg_schema, tmp_path):
    folder = _files(tmp_path, **{"0001_a": "CREATE TABLE a (x int)"})
    migrate(pg_schema, folder)
    _files(folder, **{"0002_b": "CREATE TABLE b (x int)"})

    assert migrate(pg_schema, folder) == ["0002_b"]


def test_a_failing_file_leaves_nothing_half_done(pg_schema, tmp_path):
    folder = _files(
        tmp_path,
        **{
            "0001_a": "CREATE TABLE a (x int)",
            "0002_b": "CREATE TABLE b (x int); SELECT no_such_function()",
        },
    )

    with pytest.raises(psycopg.Error):
        migrate(pg_schema, folder)

    assert _applied(pg_schema) == ["0001_a"]
    assert "b" not in _tables(pg_schema)


def test_the_package_migrations_apply_cleanly(pg_schema):
    applied = migrate(pg_schema, MIGRATIONS)

    assert applied and applied == sorted(applied)
    assert "messaging_messages" in _tables(pg_schema)
