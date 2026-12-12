"""Telling the readers of an inbox that it changed, so an open page need not be reloaded.

Only that it changed is published ({inbox_uid, change}), never what a message says: the
page asks again through the endpoints that decide who reads what. Redis, not an
in-process queue: the message is created in one process and the reader's stream lives in
another. GET /api/v2/me/messages/events (api.routers.messages) relays it through
api.sse.relay. Publishing never raises: a message must not fail because nobody could be
told.
"""
import json
import logging
from typing import Literal

from django.conf import settings

from messaging import inboxes

logger = logging.getLogger(__name__)

CHANNEL = "messaging:inbox-changes"
Change = Literal["new", "changed", "removed"]


async def publish(inbox_uid: str, change: Change, sender_uid: str | None = None) -> None:
    try:
        import redis.asyncio as aioredis

        client = aioredis.Redis(host=settings.REDIS_HOST, port=int(settings.REDIS_PORT), socket_timeout=2)
        try:
            event = {"inbox_uid": inbox_uid, "change": change}
            if sender_uid:
                event["sender_uid"] = sender_uid
            await client.publish(CHANNEL, json.dumps(event))
        finally:
            await client.aclose()
    except Exception as error:  # noqa: BLE001 -- telling must never break what it reports on
        logger.warning("Could not publish the change of inbox %s: %s", inbox_uid, error)


async def for_reader(raw, user_uid: str) -> dict | None:
    """The event, if this user reads that inbox right now, or wrote the message it is about, so the
    marks on their sent box turn as it is read. Anything else is left out."""
    try:
        message = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(message, dict) or not isinstance(message.get("inbox_uid"), str) or not message.get("change"):
        return None
    if message.get("sender_uid") != user_uid and not any(
        reader.uid == user_uid for reader in await inboxes.readers(message["inbox_uid"])
    ):
        return None
    return {"inbox_uid": message["inbox_uid"], "change": message["change"]}
