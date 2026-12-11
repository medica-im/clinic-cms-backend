"""Submissions counted in Redis, per key, in fixed windows."""

import asyncio
import uuid

import pytest

from messaging.ratelimit import allow

pytestmark = [pytest.mark.no_db, pytest.mark.asyncio]


@pytest.fixture
def key():
    return f"test:{uuid.uuid4().hex}"


async def test_allows_up_to_the_limit_then_refuses(key):
    assert [await allow(key, limit=3, window_seconds=60) for _ in range(4)] == [True, True, True, False]


async def test_each_key_counts_alone(key):
    await allow(key, limit=1, window_seconds=60)

    assert await allow(f"{key}:other", limit=1, window_seconds=60)


async def test_a_new_window_starts_over(key):
    await allow(key, limit=1, window_seconds=1)
    assert not await allow(key, limit=1, window_seconds=1)

    await asyncio.sleep(1.2)

    assert await allow(key, limit=1, window_seconds=1)
