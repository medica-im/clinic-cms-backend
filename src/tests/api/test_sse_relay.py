"""The loop every live stream shares: Redis messages in, Server-Sent Events out.

A stream starts with how long the browser should wait before reconnecting, passes on
the messages its `pick` keeps (and only those), keeps an idle connection alive for the
proxies, and ends as soon as the client leaves or the server stops: an endless stream
would hold the server and hang a restart.
"""
import asyncio
from unittest.mock import AsyncMock

import pytest

from api import sse
from tests.api.test_delivery_push import FakePubSub, frames

pytestmark = [pytest.mark.asyncio, pytest.mark.no_db]


def stays(*answers):
    """A client that leaves after len(answers) checks."""
    return AsyncMock(side_effect=list(answers) + [True] * 100)


async def test_it_starts_with_the_reconnection_delay_and_ends_when_the_server_stops():
    stopping = asyncio.Event()
    stopping.set()

    got = await frames(sse.relay(FakePubSub(), lambda raw: raw, "x", AsyncMock(return_value=False), stopping))

    assert got == ["retry: 5000\n\n"]


async def test_it_passes_on_only_what_pick_keeps_under_the_event_name():
    got = await frames(
        sse.relay(FakePubSub("keep", "drop"), lambda raw: {"v": raw} if raw == "keep" else None, "inbox", stays(False, False), asyncio.Event())
    )

    assert got == ["retry: 5000\n\n", 'event: inbox\ndata: {"v": "keep"}\n\n']


async def test_pick_may_be_asynchronous():
    async def pick(raw):
        return {"v": raw}

    got = await frames(sse.relay(FakePubSub("a"), pick, "inbox", stays(False), asyncio.Event()))

    assert got[1] == 'event: inbox\ndata: {"v": "a"}\n\n'


async def test_an_idle_stream_sends_a_heartbeat(monkeypatch):
    monkeypatch.setattr(sse, "CHECK_EVERY", 0)
    monkeypatch.setattr(sse, "HEARTBEAT", 0)

    got = await frames(sse.relay(FakePubSub(), lambda raw: raw, "x", stays(False), asyncio.Event()))

    assert ": ping\n\n" in got
