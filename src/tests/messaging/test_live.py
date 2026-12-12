"""Telling a reader that their inbox changed, so the page need not be reloaded.

What is published is only that an inbox changed, never what a message says. The stream
passes an event to a user only if they read that inbox at that moment, so a reader added
or removed while connected is served rightly. Publishing never breaks what it reports on:
a message must not fail because nobody could be told.
"""
import json

import pytest

from messaging import inboxes, live
from messaging.inboxes import Reader

pytestmark = [pytest.mark.asyncio, pytest.mark.no_db]


class FakeRedis:
    sent = []
    fail = False

    def __init__(self, *args, **kwargs):
        pass

    async def publish(self, channel, payload):
        if FakeRedis.fail:
            raise ConnectionError("redis is down")
        FakeRedis.sent.append((channel, json.loads(payload)))

    async def aclose(self):
        pass


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    import redis.asyncio as aioredis

    FakeRedis.sent, FakeRedis.fail = [], False
    monkeypatch.setattr(aioredis, "Redis", FakeRedis)
    return FakeRedis


def _reader(uid):
    return Reader(uid=uid, email=None, name=None, with_body=False)


async def test_an_inbox_change_is_published_without_any_content(redis):
    await live.publish("i1", "new")

    assert redis.sent == [(live.CHANNEL, {"inbox_uid": "i1", "change": "new"})]


async def test_publishing_never_raises_when_redis_is_down(redis):
    redis.fail = True

    await live.publish("i1", "new")


@pytest.fixture
def readers(monkeypatch):
    state = {"i1": [_reader("u1")]}

    async def fake(inbox_uid):
        return state.get(inbox_uid, [])

    monkeypatch.setattr(inboxes, "readers", fake)
    return state


async def test_an_event_goes_to_a_user_who_reads_that_inbox(readers):
    raw = json.dumps({"inbox_uid": "i1", "change": "new"})

    assert await live.for_reader(raw, "u1") == {"inbox_uid": "i1", "change": "new"}


async def test_it_does_not_go_to_a_user_who_reads_another_inbox(readers):
    assert await live.for_reader(json.dumps({"inbox_uid": "i1", "change": "new"}), "u2") is None


async def test_a_reader_removed_while_connected_stops_receiving(readers):
    raw = json.dumps({"inbox_uid": "i1", "change": "new"})
    assert await live.for_reader(raw, "u1")

    readers["i1"] = []

    assert await live.for_reader(raw, "u1") is None


@pytest.mark.parametrize("raw", [None, "", "not json", "[]", '{"inbox_uid": 3}', '{"change": "new"}'])
async def test_a_message_that_is_not_ours_is_left_out(readers, raw):
    assert await live.for_reader(raw, "u1") is None


async def test_an_event_naming_a_sender_also_goes_to_that_sender(readers):
    raw = json.dumps({"inbox_uid": "i1", "change": "changed", "sender_uid": "u9"})

    assert await live.for_reader(raw, "u9") == {"inbox_uid": "i1", "change": "changed"}
    assert await live.for_reader(raw, "u1") == {"inbox_uid": "i1", "change": "changed"}
    assert await live.for_reader(raw, "u2") is None


async def test_the_sender_uid_is_published_with_the_change(redis):
    await live.publish("i1", "changed", sender_uid="u9")

    assert redis.sent == [(live.CHANNEL, {"inbox_uid": "i1", "change": "changed", "sender_uid": "u9"})]
