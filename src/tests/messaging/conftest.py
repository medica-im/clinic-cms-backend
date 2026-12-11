import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from tests.api.conftest_neo4j import (  # noqa: F401
    scratch_database,
    neo4j_container,
    neo4j_bolt_url,
    neo4j_connection,
    neo4j_graph,
)


def database_conninfo() -> str:
    """The test database pytest-django created, reached without Django."""
    from django.db import connection

    s = connection.settings_dict
    return make_conninfo(host=s["HOST"], dbname=s["NAME"], user=s["USER"], password=s["PASSWORD"])


@pytest.fixture
def pg_schema(transactional_db):
    """A connection string to an empty schema of the test database, dropped afterwards.

    DDL outlives transactional_db's flush, so each test that creates tables gets a
    schema of its own instead of the shared public one."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    base = database_conninfo()
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{name}"')
    try:
        yield make_conninfo(base, options=f"-c search_path={name}")
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA "{name}" CASCADE')


@pytest.fixture
def messaging_db(pg_schema, monkeypatch):
    """The package's tables in a schema of their own, and messaging.db pointed at it."""
    from messaging import db
    from messaging.migrate import migrate

    migrate(pg_schema)
    monkeypatch.setattr(db, "conninfo", lambda: pg_schema)
    return pg_schema
