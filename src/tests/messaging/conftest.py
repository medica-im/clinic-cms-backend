from asgiref.sync import sync_to_async
from django.db import connections
import pytest

from tests.api.conftest_neo4j import (  # noqa: F401
    scratch_database,
    neo4j_container,
    neo4j_bolt_url,
    neo4j_connection,
    neo4j_graph,
)


@pytest.fixture(autouse=True)
async def _close_the_async_orm_connection():
    """The async ORM opens its connection on the executor thread, and nothing closes it.

    The API's CloseOldConnectionsMiddleware later runs on that same thread, finds it
    and health-checks it, which the database blocker of a test that asked for no
    database refuses: every API test after these would fail."""
    yield
    await sync_to_async(connections.close_all)()
