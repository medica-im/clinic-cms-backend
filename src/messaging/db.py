"""Postgres for the messaging package, through psycopg, not the Django ORM.

The connection settings are Django's (backend/settings.py DATABASES).
"""
from contextlib import asynccontextmanager
from typing import AsyncIterator

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from messaging.config import config


def conninfo() -> str:
    return make_conninfo(
        host=config("POSTGRES_HOST", default="database_development"),
        dbname=config("POSTGRES_DB", default="postgres"),
        user=config("POSTGRES_USER", default="postgres"),
        password=config("POSTGRES_PASSWORD", default=""),
    )


@asynccontextmanager
async def connection() -> AsyncIterator[psycopg.AsyncConnection]:
    """A connection for one unit of work: one transaction, committed when the block ends
    and rolled back if it raises. Rows come back as dicts."""
    async with await psycopg.AsyncConnection.connect(conninfo(), row_factory=dict_row) as conn:
        yield conn
